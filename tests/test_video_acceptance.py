from __future__ import annotations

import subprocess
from pathlib import Path

import imageio_ffmpeg
import pytest
from PIL import Image, ImageStat

from engagement_engine.gates import EngagementQualityGate
from engagement_engine.memory import InMemoryChannelMemory
from engagement_engine.models import (
    DebateBrief,
    ExtraPuzzleBrief,
    PlannerOptions,
    PuzzleBrief,
)
from engagement_engine.planner import EngagementPlanner
from engagement_engine.video import FfmpegVideoEngine, validate_media

ACCEPTANCE_PUZZLE = PuzzleBrief(
    puzzle_id="acceptance-ar-001",
    channel_id="acceptance-channel",
    question="أي رقم لا ينتمي إلى المجموعة: ٢، ٤، ٦، ٩، ١٠؟",
    answer="٩",
    accepted_answers=["٩", "9"],
    difficulty=3,
    puzzle_type="odd_one_out",
    options=["٢", "٤", "٩", "١٠"],
    explanation="كل الأرقام زوجية ما عدا ٩ فهو الرقم الفردي الوحيد.",
    visual_clues=["هل كل الأرقام زوجية؟", "ابحث عن الرقم الفردي"],
    solution_verified=True,
    has_multiple_valid_answers=False,
    voiceover_text="أي رقم لا ينتمي؟ كل الأرقام زوجية ما عدا واحداً.",
    extra_puzzle=ExtraPuzzleBrief(
        text="قبل أن تغادر… أي رقم مختلف: ٣، ٥، ٧، ١٠؟",
        options=["٣", "٥", "٧", "١٠"],
        answer="١٠",
        accepted_answers=["١٠", "10"],
        verified=True,
    ),
    debate=DebateBrief(
        description="الرقم ٩ يبدو زوجياً عند قراءته بسرعة لكنه فردي.",
        fair=True,
        solvable=True,
        answer_verified=True,
    ),
)


def _acceptance_plan():
    planner = EngagementPlanner(
        memory=InMemoryChannelMemory(),
        id_factory=lambda: "acceptance-plan",
    )
    return planner.plan(
        ACCEPTANCE_PUZZLE,
        PlannerOptions(include_extra_puzzle=True, include_debate=True),
    )


def _bright_pixel_count(image: Image.Image, threshold: int = 150) -> int:
    histogram = image.convert("L").histogram()
    return sum(count for value, count in enumerate(histogram) if value >= threshold)


def test_end_to_end_arabic_puzzle_video(tmp_path: Path) -> None:
    plan = _acceptance_plan()
    gate = EngagementQualityGate().evaluate(plan)
    assert gate.passed, gate.blocking_failures

    engine = FfmpegVideoEngine(tmp_path / "renders")
    result = engine.render(plan)

    assert result.rendered, result.message
    assert result.output_path is not None
    output = Path(result.output_path)
    assert output.exists()
    assert output.stat().st_size > 50_000
    assert result.artifacts["video"] == str(output)
    assert result.artifacts["width"] == "1080"
    assert result.artifacts["height"] == "1920"
    assert result.artifacts["fps"] == "30"
    assert result.artifacts["video_codec"] == "h264"
    assert result.artifacts["audio_codec"] == "aac"

    info = validate_media(
        output,
        expected_width=1080,
        expected_height=1920,
        expected_fps=30,
        expected_duration_s=plan.pacing.duration_s,
        expect_audio=True,
        expected_video_codec="h264",
        expected_audio_codec="aac",
    )
    assert info.has_video
    assert info.has_audio
    assert info.duration_s is not None
    assert abs(info.duration_s - plan.pacing.duration_s) <= 0.5
    assert info.audio_sample_rate == 44100

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    decode = subprocess.run(
        [ffmpeg, "-v", "error", "-xerror", "-i", str(output), "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert decode.returncode == 0, decode.stderr

    silence = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            str(output),
            "-af",
            "silencedetect=noise=-50dB:d=0.5",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert "silence_start" not in silence.stderr, silence.stderr

    volume = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            str(output),
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert "mean_volume:" in volume.stderr
    mean_volume = float(
        volume.stderr.split("mean_volume:", 1)[1].split("dB", 1)[0].strip()
    )
    assert mean_volume > -45.0

    frame_times = [0.10, 2.0, 6.0, 9.7, 11.5, 16.2, 20.0, 22.0]
    for moment in frame_times:
        frame_path = tmp_path / f"frame-{moment:g}.jpg"
        extract = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                str(moment),
                "-i",
                str(output),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(frame_path),
                "-y",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert extract.returncode == 0, extract.stderr
        image = Image.open(frame_path).convert("RGB")
        assert image.size == (1080, 1920)
        assert ImageStat.Stat(image).var[0] > 10
        assert _bright_pixel_count(image) > 500


def test_acceptance_plan_does_not_reveal_answer_in_hook() -> None:
    plan = _acceptance_plan()
    assert plan.reveal.at_s > plan.pacing.scenes[0].end_s
    assert plan.reveal.answer not in plan.hook.text


def test_video_module_exports_public_contract() -> None:
    from engagement_engine import MediaValidationError
    from engagement_engine.video import (
        FfmpegVideoEngine,
        MediaInfo,
        VideoRenderConfig,
        probe_media,
        shape_arabic,
        validate_media,
    )

    assert MediaValidationError.__name__ == "MediaValidationError"
    assert FfmpegVideoEngine is not None
    assert MediaInfo is not None
    assert VideoRenderConfig is not None
    assert callable(probe_media)
    assert callable(shape_arabic)
    assert callable(validate_media)


def test_arabic_text_is_shaped_for_rtl() -> None:
    from engagement_engine.video import shape_arabic

    raw = "أي رقم لا ينتمي إلى المجموعة؟"
    shaped = shape_arabic(raw)
    assert shaped
    assert shaped != raw
    assert "?" not in shaped


def test_missing_font_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="Arabic font not found"):
        FfmpegVideoEngine(tmp_path / "renders", font_path=tmp_path / "missing.ttf")
