from __future__ import annotations

import pytest

from engagement_engine.errors import UnverifiedPuzzleError
from engagement_engine.gates import EngagementQualityGate
from engagement_engine.integrations.defaults import TemplateHookIntelligence
from engagement_engine.models import (
    EngagementPlan,
    PlannerOptions,
    ScenePurpose,
)
from engagement_engine.planner import EngagementPlanner


def test_hook_is_immediate_and_inside_window(plan):
    assert plan.hook.starts_at_ms == 0
    assert plan.hook.challenge_visible_by_ms <= 2000
    assert plan.hook.visual_action
    assert plan.hook.sound_effect


def test_thinking_time_tracks_difficulty(planner, puzzle):
    for difficulty in range(1, 6):
        variant = puzzle.model_copy(update={"difficulty": difficulty})
        plan = planner.plan(variant)
        assert 3.0 <= plan.thinking_time.seconds <= 5.0


def test_share_comes_after_reveal(plan, config):
    assert (
        plan.share_trigger.at_s
        >= plan.reveal.at_s + config.share_min_gap_after_reveal_s
    )


def test_extra_puzzle_is_an_open_loop(plan):
    assert plan.extra_puzzle is not None
    assert plan.extra_puzzle.solution_revealed is False
    assert plan.extra_puzzle.hides_main_solution is False
    explanation = next(
        scene
        for scene in plan.pacing.scenes
        if scene.purpose == ScenePurpose.EXPLANATION
    )
    assert plan.extra_puzzle.starts_at_s >= explanation.end_s


def test_extra_puzzle_can_be_disabled(planner, puzzle):
    plan = planner.plan(puzzle, PlannerOptions(include_extra_puzzle=False))
    assert plan.extra_puzzle is None
    assert plan.comment_prompt.kind.value != "extra_puzzle_answer"


def test_unverified_puzzle_is_rejected(planner, puzzle):
    puzzle = puzzle.model_copy(update={"solution_verified": False})
    with pytest.raises(UnverifiedPuzzleError):
        planner.plan(puzzle)


def test_unverified_extra_puzzle_is_skipped(planner, puzzle):
    puzzle.extra_puzzle.verified = False
    plan = planner.plan(puzzle, PlannerOptions(include_extra_puzzle=True))
    assert plan.extra_puzzle is None
    assert "extra_puzzle_skipped_unverified" in plan.metadata["warnings"]


def test_unfair_debate_is_dropped(planner, puzzle):
    puzzle.debate.fair = False
    plan = planner.plan(puzzle, PlannerOptions(include_debate=True))
    assert plan.debate is None
    assert any(
        "debate_dropped_unfair" in warning for warning in plan.metadata["warnings"]
    )


def test_suggested_greeting_is_rejected(planner, puzzle):
    puzzle = puzzle.model_copy(update={"suggested_hook": "مرحباً بكم في لغز جديد"})
    plan = planner.plan(puzzle)
    assert "مرحب" not in plan.hook.text
    assert any(
        "suggested_hook_rejected_greeting" in w for w in plan.metadata["warnings"]
    )


def test_share_copy_rotates_between_videos(planner, puzzle, memory):
    first = planner.plan(puzzle)
    memory.record_plan(first)
    second = planner.plan(puzzle)
    assert first.share_trigger.text != second.share_trigger.text


def test_hook_engine_is_used(config, memory, puzzle):
    engine = EngagementPlanner(
        config=config,
        memory=memory,
        hook_engine=TemplateHookIntelligence(),
        id_factory=lambda: "hook-plan",
    )
    plan = engine.plan(puzzle)
    proposed = {
        proposal.text
        for proposal in TemplateHookIntelligence().propose_hooks(puzzle, limit=5)
    }
    assert plan.hook.text in proposed


def test_voiceover_adds_captions(planner, puzzle):
    puzzle = puzzle.model_copy(update={"voiceover_text": None})
    plan = planner.plan(puzzle, PlannerOptions(voiceover=True))
    assert plan.silent_viewing.has_voiceover is True
    assert plan.silent_viewing.captions_text
    assert any(
        element.role.value == "caption" for element in plan.silent_viewing.elements
    )


def test_plan_round_trips_through_json(plan):
    payload = plan.model_dump(mode="json")
    restored = EngagementPlan.model_validate(payload)
    assert restored.plan_id == plan.plan_id
    assert restored.hook.text == plan.hook.text
    assert len(restored.pacing.scenes) == len(plan.pacing.scenes)


def test_planned_video_passes_the_gate(plan, config):
    report = EngagementQualityGate(config).evaluate(plan)
    assert report.passed, report.blocking_failures
    assert report.score == 1.0


def test_comment_kind_matches_extra_puzzle(plan):
    assert plan.extra_puzzle is not None
    assert plan.comment_prompt.kind.value == "extra_puzzle_answer"


def test_plan_contains_arabic_safe_zone_elements(plan):
    roles = {element.role.value for element in plan.silent_viewing.elements}
    assert {"hook", "question", "timer", "answer", "explanation", "cta"} <= roles
