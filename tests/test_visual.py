from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from engagement_engine.integrations.ffmpeg import FfmpegVideoEngine
from engagement_engine.visual import (
    VisualAuditConfig,
    VisualAuditError,
    VisualAuditor,
    VisualAuditReport,
)


def _render_short(tmp_path, plan):
    engine = FfmpegVideoEngine(
        tmp_path / "renders", width=360, height=640, fps=15, max_duration_s=1.2
    )
    result = engine.render(plan)
    assert result.rendered, result.message
    return Path(result.output_path)


def test_visual_auditor_measures_real_frames(tmp_path, plan):
    video = _render_short(tmp_path, plan)
    report = VisualAuditor().audit(video, plan, timestamps=[0.1, 0.7, 1.1])
    assert isinstance(report, VisualAuditReport)
    assert len(report.frames) == 3
    assert report.frames[0].mean_luma > 0
    assert report.frames[0].ink_ratio > 0
    assert report.passed, [check.model_dump() for check in report.checks]


def test_visual_auditor_detects_blank_and_frozen_frames(tmp_path, plan):
    video = _render_short(tmp_path, plan)
    blank = Image.new("RGB", (360, 640), "black")
    report = VisualAuditor().audit(
        video, plan, timestamps=[0.1, 0.7, 1.1], images=[blank, blank, blank]
    )
    assert not report.passed
    assert any(
        check.code == "non_blank_frames" and not check.passed for check in report.checks
    )
    assert any(
        check.code == "temporal_motion" and not check.passed for check in report.checks
    )


def test_visual_auditor_detects_unsafe_content(tmp_path, plan):
    video = _render_short(tmp_path, plan)
    image = Image.new("RGB", (360, 640), "#0B1020")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 360, 80), fill="white")
    report = VisualAuditor().audit(
        video, plan, timestamps=[0.1, 0.7], images=[image, image]
    )
    assert not report.passed
    assert any(
        check.code == "safe_zone_clear" and not check.passed for check in report.checks
    )


def test_visual_auditor_errors(tmp_path, plan):
    with pytest.raises(VisualAuditError, match="not found"):
        VisualAuditor().audit(tmp_path / "missing.mp4", plan)
    video = _render_short(tmp_path, plan)
    with pytest.raises(VisualAuditError, match="equal length"):
        VisualAuditor().audit(
            video, plan, timestamps=[0.1, 0.2], images=[Image.new("RGB", (10, 10))]
        )
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(Exception):
        VisualAuditor().audit(bad, plan)


def test_visual_audit_config_thresholds(tmp_path, plan):
    video = _render_short(tmp_path, plan)
    strict = VisualAuditor(
        VisualAuditConfig(min_ink_ratio=0.9, max_safe_zone_ink_ratio=0.0)
    )
    report = strict.audit(video, plan, timestamps=[0.1, 0.7])
    assert not report.passed
    assert report.score < 1.0


def test_engine_blocks_on_visual_audit_failure(tmp_path, plan):
    from engagement_engine.config import EngagementConfig
    from engagement_engine.engine import EngagementEngine
    from engagement_engine.integrations.defaults import (
        BasicConsistencyEngine,
        DefaultMetadataEngine,
        StaticPuzzleCatalog,
        TemplateHookIntelligence,
    )
    from engagement_engine.models import ProductionStatus
    from engagement_engine.samples import SAMPLE_PUZZLE

    class BlockingAuditor:
        def audit(self, video_path, plan):
            return VisualAuditReport(
                video_path=str(video_path),
                passed=False,
                score=0.0,
                checks=[],
                frames=[],
            )

    renderer = FfmpegVideoEngine(
        tmp_path / "renders", width=360, height=640, fps=15, max_duration_s=1.2
    )
    engine = EngagementEngine(
        puzzle_engine=StaticPuzzleCatalog([SAMPLE_PUZZLE]),
        video_engine=renderer,
        config=EngagementConfig(),
        hook_engine=TemplateHookIntelligence(),
        consistency_engine=BasicConsistencyEngine(),
        metadata_engine=DefaultMetadataEngine(),
        visual_auditor=BlockingAuditor(),
    )
    result = engine.produce(SAMPLE_PUZZLE.puzzle_id)
    assert result.status is ProductionStatus.BLOCKED
    assert result.visual_audit is not None
    assert result.visual_audit["passed"] is False
    assert result.verification is not None


def test_engine_reports_visual_audit_exception(tmp_path):
    from engagement_engine.config import EngagementConfig
    from engagement_engine.engine import EngagementEngine
    from engagement_engine.integrations.defaults import (
        BasicConsistencyEngine,
        DefaultMetadataEngine,
        StaticPuzzleCatalog,
        TemplateHookIntelligence,
    )
    from engagement_engine.models import ProductionStatus
    from engagement_engine.samples import SAMPLE_PUZZLE

    class BrokenAuditor:
        def audit(self, video_path, plan):
            raise RuntimeError("frame extractor unavailable")

    renderer = FfmpegVideoEngine(
        tmp_path / "renders", width=360, height=640, fps=15, max_duration_s=0.5
    )
    engine = EngagementEngine(
        puzzle_engine=StaticPuzzleCatalog([SAMPLE_PUZZLE]),
        video_engine=renderer,
        config=EngagementConfig(),
        hook_engine=TemplateHookIntelligence(),
        consistency_engine=BasicConsistencyEngine(),
        metadata_engine=DefaultMetadataEngine(),
        visual_auditor=BrokenAuditor(),
    )
    result = engine.produce(SAMPLE_PUZZLE.puzzle_id)
    assert result.status is ProductionStatus.BLOCKED
    assert "frame extractor unavailable" in result.visual_audit["error"]


def test_platform_safe_profiles_and_motion_artifacts(tmp_path, plan):
    for platform, expected in (
        ("shorts", ("0.140", "0.250", "0.060")),
        ("tiktok", ("0.160", "0.300", "0.080")),
        ("reels", ("0.160", "0.280", "0.080")),
    ):
        renderer = FfmpegVideoEngine(
            tmp_path / platform,
            width=360,
            height=640,
            fps=15,
            max_duration_s=0.5,
            platform=platform,
        )
        result = renderer.render(plan)
        assert result.rendered, result.message
        assert result.artifacts["platform"] == platform
        assert result.artifacts["safe_top_pct"] == expected[0]
        assert result.artifacts["safe_bottom_pct"] == expected[1]
        assert result.artifacts["safe_side_pct"] == expected[2]
        assert result.artifacts["motion_graphics"] == "true"
    with pytest.raises(ValueError, match="unknown platform"):
        FfmpegVideoEngine(tmp_path / "bad", platform="unknown")


def test_tiktok_visual_profile_audits_real_frames(tmp_path, plan):
    from engagement_engine.visual import visual_config_for_platform

    renderer = FfmpegVideoEngine(
        tmp_path / "renders",
        width=360,
        height=640,
        fps=15,
        max_duration_s=1.2,
        platform="tiktok",
    )
    result = renderer.render(plan)
    assert result.rendered
    report = VisualAuditor(visual_config_for_platform("tiktok")).audit(
        result.output_path, plan, timestamps=[0.1, 0.7, 1.1]
    )
    assert report.passed, [check.model_dump() for check in report.checks]


def test_visual_config_rejects_unknown_platform():
    from engagement_engine.visual import visual_config_for_platform

    with pytest.raises(ValueError, match="unknown platform"):
        visual_config_for_platform("unknown")
