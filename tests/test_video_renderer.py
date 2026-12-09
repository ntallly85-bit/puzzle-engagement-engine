from __future__ import annotations

import subprocess
from pathlib import Path

import imageio_ffmpeg

from engagement_engine.integrations.ffmpeg import FfmpegVideoEngine, shape_arabic
from engagement_engine.memory import InMemoryChannelMemory
from engagement_engine.models import EngagementPlan, PlannerOptions
from engagement_engine.planner import EngagementPlanner
from engagement_engine.samples import SAMPLE_PUZZLE


def _plan() -> EngagementPlan:
    planner = EngagementPlanner(memory=InMemoryChannelMemory())
    return planner.plan(SAMPLE_PUZZLE, PlannerOptions(include_extra_puzzle=True))


def test_shapes_arabic_text() -> None:
    raw = "أي رقم لا ينتمي إلى المجموعة؟"
    shaped = shape_arabic(raw)
    assert shaped
    assert shaped != raw


def test_renders_playable_mp4(tmp_path: Path) -> None:
    plan = _plan()
    engine = FfmpegVideoEngine(
        tmp_path / "renders",
        width=360,
        height=640,
        fps=4,
    )

    result = engine.render(plan)

    assert result.rendered, result.message
    assert result.output_path is not None
    output = Path(result.output_path)
    assert output.exists()
    assert output.stat().st_size > 1000
    assert result.artifacts["video"] == str(output)

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    probe = subprocess.run(
        [ffmpeg, "-i", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert "Video:" in probe.stderr
    assert "Audio:" in probe.stderr
    assert "aac" in probe.stderr
    assert "Duration:" in probe.stderr
    assert result.message == "mp4 rendered with audio"

    decode = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(output), "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert decode.returncode == 0

    audio_decode = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(output),
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert audio_decode.returncode == 0


def test_can_render_video_without_audio(tmp_path: Path) -> None:
    plan = _plan()
    engine = FfmpegVideoEngine(
        tmp_path / "silent",
        width=360,
        height=640,
        fps=4,
        include_audio=False,
    )

    result = engine.render(plan)

    assert result.rendered, result.message
    assert result.output_path is not None
    output = Path(result.output_path)
    assert output.exists()
    assert result.message == "mp4 rendered"

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    probe = subprocess.run(
        [ffmpeg, "-i", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert "Video:" in probe.stderr
    assert "Audio:" not in probe.stderr
