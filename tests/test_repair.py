from __future__ import annotations

from engagement_engine.gates import EngagementQualityGate
from engagement_engine.models import GateStatus
from engagement_engine.repair import repair_plan


def _check(repaired, config, check_id):
    report = EngagementQualityGate(config).evaluate(repaired)
    check = report.check(check_id)
    assert check is not None
    return check


def test_repair_clamps_thinking_time(plan, config):
    plan.thinking_time.seconds = 2.0
    repaired, actions = repair_plan(plan, config)
    assert repaired.thinking_time.seconds == config.thinking_min_s
    assert any(action.code == "thinking_time" for action in actions)
    assert _check(repaired, config, "thinking_time").status == GateStatus.PASS


def test_repair_does_not_mutate_the_input(plan, config):
    plan.thinking_time.seconds = 2.0
    repair_plan(plan, config)
    assert plan.thinking_time.seconds == 2.0


def test_repair_raises_small_fonts(plan, config):
    question = next(
        element
        for element in plan.silent_viewing.elements
        if element.role.value == "question"
    )
    question.font_px = 12
    repaired, _ = repair_plan(plan, config)
    repaired_question = next(
        element
        for element in repaired.silent_viewing.elements
        if element.role.value == "question"
    )
    assert repaired_question.font_px >= config.question_min_font_px
    assert (
        _check(repaired, config, "text_legibility_safe_zone").status == GateStatus.PASS
    )


def test_repair_clamps_unsafe_position(plan, config):
    question = next(
        element
        for element in plan.silent_viewing.elements
        if element.role.value == "question"
    )
    question.y = 0.01
    repaired, _ = repair_plan(plan, config)
    repaired_question = next(
        element
        for element in repaired.silent_viewing.elements
        if element.role.value == "question"
    )
    assert repaired_question.y >= config.safe_top_pct
    assert (
        _check(repaired, config, "text_legibility_safe_zone").status == GateStatus.PASS
    )


def test_repair_moves_share_after_reveal(plan, config):
    plan.share_trigger.at_s = 0.0
    repaired, actions = repair_plan(plan, config)
    assert repaired.share_trigger.at_s >= (
        repaired.reveal.at_s + config.share_min_gap_after_reveal_s
    )
    assert any(action.code == "share_position" for action in actions)
    assert _check(repaired, config, "share_invitation").status == GateStatus.PASS


def test_repair_hides_extra_solution(plan, config):
    plan.extra_puzzle.solution_revealed = True
    repaired, actions = repair_plan(plan, config)
    assert repaired.extra_puzzle is not None
    assert repaired.extra_puzzle.solution_revealed is False
    assert any(action.code == "loop_solution" for action in actions)
    assert _check(repaired, config, "smart_loop").status == GateStatus.PASS


def test_repair_drops_unfair_debate(plan, config):
    plan.debate.fair = False
    repaired, actions = repair_plan(plan, config)
    assert repaired.debate is None
    assert any(action.code == "debate_dropped" for action in actions)


def test_repair_replaces_fabricated_comment(plan, config):
    plan.comment_prompt.fabricated_claim = True
    plan.comment_prompt.text = "٩٩٪ فشلوا في هذا اللغز"
    repaired, _ = repair_plan(plan, config)
    assert repaired.comment_prompt.fabricated_claim is False
    assert "٩٩" not in repaired.comment_prompt.text
    assert _check(repaired, config, "comment_opportunity").status in {
        GateStatus.PASS,
        GateStatus.WARN,
    }


def test_repair_adds_missing_captions(plan, config):
    plan.silent_viewing.has_voiceover = True
    plan.silent_viewing.captions_text = None
    plan.silent_viewing.elements = [
        element
        for element in plan.silent_viewing.elements
        if element.role.value != "caption"
    ]
    repaired, actions = repair_plan(plan, config)
    assert repaired.silent_viewing.captions_text
    assert any(
        element.role.value == "caption" for element in repaired.silent_viewing.elements
    )
    assert any(action.code == "captions_added" for action in actions)
    assert _check(repaired, config, "silent_viewing").status == GateStatus.PASS


def test_repair_closes_pacing_gaps(plan, config):
    delta = 2.0
    for index in range(1, len(plan.pacing.scenes)):
        plan.pacing.scenes[index] = _shift(plan.pacing.scenes[index], delta)
    plan.pacing.duration_s = round(plan.pacing.duration_s + delta, 2)
    repaired, actions = repair_plan(plan, config)
    for previous, current in zip(repaired.pacing.scenes, repaired.pacing.scenes[1:]):
        assert abs(current.start_s - previous.end_s) < 1e-6
    assert any(action.code == "pacing_gaps" for action in actions)
    assert _check(repaired, config, "pacing").status == GateStatus.PASS


def test_repair_replaces_greeting_hook(plan, config):
    plan.hook.text = "مرحباً بكم في قناتنا"
    repaired, actions = repair_plan(plan, config)
    assert "مرحب" not in repaired.hook.text
    assert any(action.code == "hook_replaced" for action in actions)
    assert _check(repaired, config, "hook_attention").status == GateStatus.PASS


def test_repair_fixes_multiple_issues_and_passes(plan, config):
    plan.thinking_time.seconds = 1.0
    plan.hook.text = "أهلاً بكم"
    plan.share_trigger.at_s = 0.0
    plan.extra_puzzle.solution_revealed = True
    plan.debate.fair = False
    question = next(
        element
        for element in plan.silent_viewing.elements
        if element.role.value == "question"
    )
    question.font_px = 10
    question.y = 0.01

    repaired, actions = repair_plan(plan, config)
    report = EngagementQualityGate(config).evaluate(repaired)
    assert actions
    assert report.passed, report.blocking_failures


def _shift(scene, delta):
    duration = scene.end_s - scene.start_s
    start = round(scene.start_s + delta, 2)
    return scene.model_copy(
        update={"start_s": start, "end_s": round(start + duration, 2)}
    )
