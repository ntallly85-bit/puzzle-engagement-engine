from __future__ import annotations

import pytest

from engagement_engine.config import EngagementConfig
from engagement_engine.engine import EngagementEngine, build_local_engine
from engagement_engine.errors import UnverifiedPuzzleError
from engagement_engine.integrations.defaults import (
    BasicConsistencyEngine,
    ManifestVideoEngine,
    StaticPuzzleCatalog,
    TemplateHookIntelligence,
)
from engagement_engine.learning import PerformanceLearning
from engagement_engine.memory import InMemoryChannelMemory
from engagement_engine.models import (
    ChannelIdentity,
    ProductionStatus,
    RenderResult,
)
from engagement_engine.samples import SAMPLE_PUZZLE


class FailingVideoEngine:
    def render(self, plan):
        return RenderResult(rendered=False, message="encoder unavailable")


class RecordingStoryEngine:
    def beats(self, puzzle):
        return ["تحدٍ مباشر", "تفصيلة خادعة", "كشف الحل"]


class RecordingMotionEngine:
    def motion_cues(self, puzzle):
        return ["zoom_in", "countdown_ring", "answer_pop"]


class BadPlanner:
    def __init__(self, plan):
        self._plan = plan

    def plan(self, puzzle, options=None):
        bad = self._plan.model_copy(deep=True)
        bad.thinking_time.seconds = 1.5
        bad.share_trigger.at_s = 0.0
        return bad


def test_local_engine_produces_approved_video(tmp_path):
    engine = build_local_engine(
        tmp_path / "data",
        [SAMPLE_PUZZLE],
        output_dir=tmp_path / "renders",
    )
    result = engine.produce("odd-001")
    assert result.status == ProductionStatus.APPROVED
    assert result.gate.passed
    assert result.render is not None and result.render.rendered
    assert result.render.output_path is not None
    assert (tmp_path / "renders").exists()
    assert result.metadata is not None and result.metadata.title
    assert engine.memory.recent_share_phrases("demo-channel")


def test_local_engine_rotates_copy_between_videos(tmp_path):
    engine = build_local_engine(tmp_path / "data", [SAMPLE_PUZZLE])
    first = engine.produce("odd-001")
    second = engine.produce("odd-001")
    assert first.plan.share_trigger.text != second.plan.share_trigger.text


def test_engine_rejects_unverified_puzzle(tmp_path):
    puzzle = SAMPLE_PUZZLE.model_copy(update={"solution_verified": False})
    engine = build_local_engine(tmp_path / "data", [puzzle])
    with pytest.raises(UnverifiedPuzzleError):
        engine.produce("odd-001")


def test_engine_blocks_unrepairable_plan(tmp_path):
    puzzle = SAMPLE_PUZZLE.model_copy(
        update={
            "puzzle_id": "long-1",
            "explanation": " ".join(["كلمة"] * 45),
        }
    )
    engine = build_local_engine(tmp_path / "data", [puzzle])
    result = engine.produce("long-1")
    assert result.status == ProductionStatus.BLOCKED
    assert result.gate.passed is False
    assert "solution_correctness" in result.gate.blocking_failures
    assert result.render is None


def test_engine_repairs_bad_planner_output(tmp_path):
    good_engine = build_local_engine(tmp_path / "data", [SAMPLE_PUZZLE])
    good_plan = good_engine.planner.plan(SAMPLE_PUZZLE)
    engine = EngagementEngine(
        puzzle_engine=StaticPuzzleCatalog([SAMPLE_PUZZLE]),
        video_engine=ManifestVideoEngine(tmp_path / "renders"),
        config=EngagementConfig(),
        hook_engine=TemplateHookIntelligence(),
        memory=InMemoryChannelMemory(),
        learning=PerformanceLearning(tmp_path / "data"),
        planner=BadPlanner(good_plan),
    )
    result = engine.produce("odd-001")
    assert result.status == ProductionStatus.APPROVED
    assert result.repairs
    assert result.gate.passed
    assert result.plan.thinking_time.seconds >= 3.0


def test_engine_blocks_on_channel_identity_mismatch(tmp_path):
    identity = ChannelIdentity(
        channel_id="other-channel",
        name="قناة أخرى",
        tone="جدي",
    )
    engine = build_local_engine(tmp_path / "data", [SAMPLE_PUZZLE], identity=identity)
    result = engine.produce("odd-001")
    assert result.status == ProductionStatus.BLOCKED
    assert "channel_consistency" in result.gate.blocking_failures


def test_engine_blocks_when_renderer_fails(tmp_path):
    engine = EngagementEngine(
        puzzle_engine=StaticPuzzleCatalog([SAMPLE_PUZZLE]),
        video_engine=FailingVideoEngine(),
        config=EngagementConfig(),
        hook_engine=TemplateHookIntelligence(),
        consistency_engine=BasicConsistencyEngine(),
        memory=InMemoryChannelMemory(),
        learning=PerformanceLearning(tmp_path / "data"),
    )
    result = engine.produce("odd-001")
    assert result.status == ProductionStatus.BLOCKED
    assert result.gate.passed
    assert result.render is not None and result.render.rendered is False


def test_engine_records_story_and_motion_metadata(tmp_path):
    engine = EngagementEngine(
        puzzle_engine=StaticPuzzleCatalog([SAMPLE_PUZZLE]),
        video_engine=ManifestVideoEngine(tmp_path / "renders"),
        config=EngagementConfig(),
        hook_engine=TemplateHookIntelligence(),
        memory=InMemoryChannelMemory(),
        learning=PerformanceLearning(tmp_path / "data"),
        story_engine=RecordingStoryEngine(),
        motion_engine=RecordingMotionEngine(),
    )
    result = engine.produce("odd-001")
    assert result.plan.metadata["story_beats"] == [
        "تحدٍ مباشر",
        "تفصيلة خادعة",
        "كشف الحل",
    ]
    assert result.plan.metadata["motion_cues"] == [
        "zoom_in",
        "countdown_ring",
        "answer_pop",
    ]


def test_engine_check_and_repair_helpers(tmp_path):
    engine = build_local_engine(tmp_path / "data", [SAMPLE_PUZZLE])
    plan = engine.planner.plan(SAMPLE_PUZZLE)
    assert engine.check(plan).passed
    plan.share_trigger.at_s = 0.0
    repaired, actions, report = engine.repair(plan)
    assert actions
    assert report.passed
    assert repaired.share_trigger.at_s > 0
