from __future__ import annotations

from engagement_engine.config import EngagementConfig
from engagement_engine.gates import EngagementQualityGate
from engagement_engine.models import (
    ConsistencyIssue,
    ConsistencyReport,
    GateStatus,
    ScenePurpose,
)


def _report(plan, config):
    return EngagementQualityGate(config).evaluate(plan)


def _status(report, check_id):
    check = report.check(check_id)
    assert check is not None
    return check.status


def test_good_plan_passes_every_check(plan, config):
    report = _report(plan, config)
    assert report.passed
    assert all(check.status == GateStatus.PASS for check in report.checks)


def test_hook_greeting_fails(plan, config):
    plan.hook.text = "مرحباً بكم في لغز جديد"
    assert _status(_report(plan, config), "hook_attention") == GateStatus.FAIL


def test_hook_late_challenge_fails(plan, config):
    plan.hook.challenge_visible_by_ms = 2500
    assert _status(_report(plan, config), "hook_attention") == GateStatus.FAIL


def test_hook_late_start_fails(plan, config):
    plan.hook.starts_at_ms = 500
    assert _status(_report(plan, config), "hook_attention") == GateStatus.FAIL


def test_hook_too_long_fails(plan, config):
    plan.hook.text = " ".join(["كلمة"] * 12)
    assert _status(_report(plan, config), "hook_attention") == GateStatus.FAIL


def test_hook_off_screen_fails(plan, config):
    plan.hook.on_screen = False
    assert _status(_report(plan, config), "hook_attention") == GateStatus.FAIL


def test_missing_question_element_fails_silent_viewing(plan, config):
    plan.silent_viewing.elements = [
        element
        for element in plan.silent_viewing.elements
        if element.role.value != "question"
    ]
    assert _status(_report(plan, config), "silent_viewing") == GateStatus.FAIL


def test_voiceover_without_captions_fails(plan, config):
    plan.silent_viewing.has_voiceover = True
    plan.silent_viewing.captions_text = None
    assert _status(_report(plan, config), "silent_viewing") == GateStatus.FAIL


def test_options_without_option_text_fails(plan, config):
    plan.silent_viewing.options = ["أ", "ب", "ج"]
    plan.silent_viewing.elements = [
        element
        for element in plan.silent_viewing.elements
        if element.role.value != "option"
    ]
    assert _status(_report(plan, config), "silent_viewing") == GateStatus.FAIL


def test_timer_must_be_visual(plan, config):
    plan.silent_viewing.timer_visual = False
    assert _status(_report(plan, config), "silent_viewing") == GateStatus.FAIL


def test_small_font_fails_legibility(plan, config):
    question = next(
        element
        for element in plan.silent_viewing.elements
        if element.role.value == "question"
    )
    question.font_px = 20
    assert (
        _status(_report(plan, config), "text_legibility_safe_zone") == GateStatus.FAIL
    )


def test_low_contrast_fails_legibility(plan, config):
    question = next(
        element
        for element in plan.silent_viewing.elements
        if element.role.value == "question"
    )
    question.background_hex = "#FFFFFF"
    question.foreground_hex = "#FFFFFF"
    assert (
        _status(_report(plan, config), "text_legibility_safe_zone") == GateStatus.FAIL
    )


def test_unsafe_position_fails_legibility(plan, config):
    question = next(
        element
        for element in plan.silent_viewing.elements
        if element.role.value == "question"
    )
    question.y = 0.01
    assert (
        _status(_report(plan, config), "text_legibility_safe_zone") == GateStatus.FAIL
    )


def test_long_line_fails_legibility(plan, config):
    question = next(
        element
        for element in plan.silent_viewing.elements
        if element.role.value == "question"
    )
    question.text = "ا" * (config.max_chars_per_line + 5)
    assert (
        _status(_report(plan, config), "text_legibility_safe_zone") == GateStatus.FAIL
    )


def test_too_many_lines_fails_legibility(plan, config):
    explanation = next(
        element
        for element in plan.silent_viewing.elements
        if element.role.value == "explanation"
    )
    explanation.text = "\n".join(["سطر"] * (config.max_text_lines + 1))
    assert (
        _status(_report(plan, config), "text_legibility_safe_zone") == GateStatus.FAIL
    )


def test_short_thinking_time_fails(plan, config):
    plan.thinking_time.seconds = 2.0
    assert _status(_report(plan, config), "thinking_time") == GateStatus.FAIL


def test_long_thinking_time_fails(plan, config):
    plan.thinking_time.seconds = 6.0
    assert _status(_report(plan, config), "thinking_time") == GateStatus.FAIL


def test_hard_puzzle_without_pause_prompt_warns(plan, config):
    plan.difficulty = 4
    plan.thinking_time.prompt_text = None
    assert _status(_report(plan, config), "thinking_time") == GateStatus.WARN


def test_static_scene_fails_pacing(plan, config):
    scene = next(
        scene for scene in plan.pacing.scenes if scene.purpose == ScenePurpose.THINK
    )
    scene.visual_change = False
    scene.end_s = scene.start_s + 4.0
    check = _report(plan, config).check("pacing")
    assert check is not None and check.status == GateStatus.FAIL
    assert "ثابت" in check.detail


def test_gap_between_scenes_fails_pacing(plan, config):
    delta = 2.0
    for index in range(1, len(plan.pacing.scenes)):
        plan.pacing.scenes[index] = _shift(plan.pacing.scenes[index], delta)
    plan.pacing.duration_s = round(plan.pacing.duration_s + delta, 2)
    check = _report(plan, config).check("pacing")
    assert check is not None and check.status == GateStatus.FAIL
    assert "انتظار" in check.detail


def test_missing_share_scene_fails_pacing(plan, config):
    plan.pacing.scenes = [
        scene for scene in plan.pacing.scenes if scene.purpose != ScenePurpose.SHARE
    ]
    assert _status(_report(plan, config), "pacing") == GateStatus.FAIL


def test_long_video_fails_pacing(plan, config):
    plan.pacing.duration_s = config.max_duration_s + 10
    assert _status(_report(plan, config), "pacing") == GateStatus.FAIL


def test_reveal_outside_reveal_scene_fails_pacing(plan, config):
    plan.reveal.at_s = 100.0
    assert _status(_report(plan, config), "pacing") == GateStatus.FAIL


def test_low_visual_change_rate_fails_pacing(plan):
    strict = EngagementConfig(min_visual_changes_per_10s=100)
    assert _status(_report(plan, strict), "pacing") == GateStatus.FAIL


def test_unverified_solution_fails(plan, config):
    plan.solution_verified = False
    assert _status(_report(plan, config), "solution_correctness") == GateStatus.FAIL


def test_answer_outside_accepted_fails(plan, config):
    plan.reveal.answer = "٧"
    assert _status(_report(plan, config), "solution_correctness") == GateStatus.FAIL


def test_multiple_answers_must_be_acknowledged(plan, config):
    plan.multiple_valid_answers = True
    plan.reveal.acknowledges_multiple_answers = False
    assert _status(_report(plan, config), "solution_correctness") == GateStatus.FAIL


def test_unclear_reveal_fails(plan, config):
    plan.reveal.clear = False
    assert _status(_report(plan, config), "solution_correctness") == GateStatus.FAIL


def test_long_explanation_fails(plan, config):
    plan.explanation.text = " ".join(["كلمة"] * (config.max_explanation_words + 5))
    assert _status(_report(plan, config), "solution_correctness") == GateStatus.FAIL


def test_fabricated_comment_fails(plan, config):
    plan.comment_prompt.fabricated_claim = True
    assert _status(_report(plan, config), "comment_opportunity") == GateStatus.FAIL


def test_disrespectful_comment_fails(plan, config):
    plan.comment_prompt.respectful = False
    assert _status(_report(plan, config), "comment_opportunity") == GateStatus.FAIL


def test_long_comment_fails(plan, config):
    plan.comment_prompt.text = " ".join(["كلمة"] * (config.comment_max_words + 2))
    assert _status(_report(plan, config), "comment_opportunity") == GateStatus.FAIL


def test_extra_puzzle_without_extra_comment_fails(plan, config):
    plan.comment_prompt.kind = "answer"
    assert _status(_report(plan, config), "comment_opportunity") == GateStatus.WARN


def test_extra_comment_without_extra_puzzle_fails(plan, config):
    plan.extra_puzzle = None
    assert _status(_report(plan, config), "comment_opportunity") == GateStatus.FAIL


def test_share_before_reveal_fails(plan, config):
    plan.share_trigger.at_s = plan.reveal.at_s - 1
    assert _status(_report(plan, config), "share_invitation") == GateStatus.FAIL


def test_long_share_fails(plan, config):
    plan.share_trigger.text = " ".join(["كلمة"] * (config.share_max_words + 2))
    assert _status(_report(plan, config), "share_invitation") == GateStatus.FAIL


def test_share_outside_video_fails(plan, config):
    plan.share_trigger.at_s = plan.pacing.duration_s + 5
    assert _status(_report(plan, config), "share_invitation") == GateStatus.FAIL


def test_revealed_extra_solution_fails(plan, config):
    plan.extra_puzzle.solution_revealed = True
    assert _status(_report(plan, config), "smart_loop") == GateStatus.FAIL


def test_extra_puzzle_hiding_main_solution_fails(plan, config):
    plan.extra_puzzle.hides_main_solution = True
    assert _status(_report(plan, config), "smart_loop") == GateStatus.FAIL


def test_extra_puzzle_before_explanation_fails(plan, config):
    explanation = next(
        scene
        for scene in plan.pacing.scenes
        if scene.purpose == ScenePurpose.EXPLANATION
    )
    plan.extra_puzzle.starts_at_s = explanation.start_s - 1
    assert _status(_report(plan, config), "smart_loop") == GateStatus.FAIL


def test_extra_puzzle_without_comment_prompt_fails(plan, config):
    plan.extra_puzzle.prompt = "انظر إلى اللغز"
    assert _status(_report(plan, config), "smart_loop") == GateStatus.FAIL


def test_extra_puzzle_repeating_main_fails(plan, config):
    plan.extra_puzzle.text = plan.main_question
    assert _status(_report(plan, config), "smart_loop") == GateStatus.FAIL


def test_no_extra_puzzle_is_not_blocking(plan, config):
    plan.extra_puzzle = None
    report = _report(plan, config)
    check = report.check("smart_loop")
    assert check is not None
    assert check.status == GateStatus.PASS
    assert check.blocking is False


def test_unfair_debate_fails(plan, config):
    plan.debate.fair = False
    assert _status(_report(plan, config), "debate_fairness") == GateStatus.FAIL


def test_undocumented_multiple_debate_answers_fail(plan, config):
    plan.debate.multiple_valid_answers = True
    plan.debate.accepted_answers = ["واحد"]
    assert _status(_report(plan, config), "debate_fairness") == GateStatus.FAIL


def test_no_debate_is_not_blocking(plan, config):
    plan.debate = None
    report = _report(plan, config)
    check = report.check("debate_fairness")
    assert check is not None
    assert check.status == GateStatus.PASS
    assert check.blocking is False


def test_channel_consistency_failure_blocks(plan, config):
    consistency = ConsistencyReport(
        passed=False,
        issues=[ConsistencyIssue(code="palette", message="لوحة ألوان مختلفة")],
    )
    report = EngagementQualityGate(config).evaluate(plan, consistency)
    check = report.check("channel_consistency")
    assert check is not None and check.status == GateStatus.FAIL
    assert report.passed is False
    assert "channel_consistency" in report.blocking_failures


def test_report_score_counts_warnings_as_half(plan, config):
    plan.difficulty = 4
    plan.thinking_time.prompt_text = None
    report = _report(plan, config)
    assert report.passed
    assert 0.9 <= report.score < 1.0


def test_blocking_failure_prevents_pass(plan, config):
    plan.hook.text = "مرحباً"
    report = _report(plan, config)
    assert report.passed is False
    assert "hook_attention" in report.blocking_failures


def _shift(scene, delta):
    duration = scene.end_s - scene.start_s
    start = round(scene.start_s + delta, 2)
    return scene.model_copy(
        update={"start_s": start, "end_s": round(start + duration, 2)}
    )
