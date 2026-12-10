from __future__ import annotations

import math
import os
import subprocess
import wave
from array import array
from pathlib import Path

import imageio_ffmpeg
import pytest

from engagement_engine.errors import MediaValidationError
from engagement_engine.memory import InMemoryChannelMemory
from engagement_engine.models import (
    EngagementPlan,
    PacingPlan,
    PlannerOptions,
    Scene,
    ScenePurpose,
)
from engagement_engine.planner import EngagementPlanner
from engagement_engine.samples import SAMPLE_PUZZLE
from engagement_engine.video import (
    FfmpegVideoEngine,
    probe_media,
    validate_media,
)


def _short_plan() -> EngagementPlan:
    planner = EngagementPlanner(
        memory=InMemoryChannelMemory(),
        id_factory=lambda: "failure-plan",
    )
    return planner.plan(
        SAMPLE_PUZZLE,
        PlannerOptions(
            include_extra_puzzle=False,
            include_debate=False,
            thinking_time_override=3.0,
        ),
    )


def _plan_with_extra() -> EngagementPlan:
    planner = EngagementPlanner(
        memory=InMemoryChannelMemory(),
        id_factory=lambda: "failure-extra-plan",
    )
    return planner.plan(
        SAMPLE_PUZZLE,
        PlannerOptions(
            include_extra_puzzle=True,
            include_debate=False,
            thinking_time_override=3.0,
        ),
    )


def _engine(tmp_path: Path, **kwargs) -> FfmpegVideoEngine:
    return FfmpegVideoEngine(
        tmp_path / "renders",
        width=360,
        height=640,
        fps=4,
        **kwargs,
    )


def _write_wav(path: Path, duration: float, sample_rate: int = 44100) -> None:
    samples = array(
        "h",
        (
            int(12000 * math.sin(2 * math.pi * 440 * index / sample_rate))
            for index in range(int(duration * sample_rate))
        ),
    )
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(samples.tobytes())


def test_probe_accepts_audio_only_but_validate_rejects_it(tmp_path: Path) -> None:
    audio = tmp_path / "audio-only.wav"
    _write_wav(audio, 0.5)
    info = probe_media(audio)
    assert info.has_audio
    assert not info.has_video
    assert info.audio_sample_rate == 44100
    with pytest.raises(MediaValidationError, match="missing video stream"):
        validate_media(audio)


def test_missing_ffmpeg_returns_clear_error(tmp_path: Path) -> None:
    engine = _engine(tmp_path, ffmpeg_exe=tmp_path / "missing-ffmpeg")
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "ffmpeg executable not found" in result.message


def test_ffmpeg_failure_cleans_partial_files(tmp_path: Path) -> None:
    engine = _engine(tmp_path, ffmpeg_exe="/bin/false")
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "ffmpeg" in result.message.lower()
    renders = tmp_path / "renders"
    assert not list(renders.glob("*.mp4"))
    assert not list(renders.glob(".*.part.mp4"))


def test_export_timeout_is_reported_and_cleaned(tmp_path: Path) -> None:
    script = tmp_path / "slow-ffmpeg.sh"
    script.write_text("#!/bin/sh\ncat >/dev/null\nsleep 5\n", encoding="utf-8")
    script.chmod(0o755)
    engine = _engine(tmp_path, ffmpeg_exe=script, render_timeout_s=0.2)
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "timed out" in result.message
    renders = tmp_path / "renders"
    assert not list(renders.glob("*.mp4"))
    assert not list(renders.glob(".*.part.mp4"))


def test_export_timeout_without_stdin_reader(tmp_path: Path) -> None:
    script = tmp_path / "sleep-ffmpeg.sh"
    script.write_text("#!/bin/sh\nsleep 5\n", encoding="utf-8")
    script.chmod(0o755)
    engine = _engine(tmp_path, ffmpeg_exe=script, render_timeout_s=0.2)
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "timed out" in result.message
    assert not list((tmp_path / "renders").glob("*.mp4"))


def test_missing_audio_file_is_rejected(tmp_path: Path) -> None:
    engine = _engine(tmp_path, audio_path=tmp_path / "missing.wav")
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "audio file not found" in result.message


def test_empty_audio_file_is_rejected(tmp_path: Path) -> None:
    audio = tmp_path / "empty.wav"
    audio.write_bytes(b"")
    engine = _engine(tmp_path, audio_path=audio)
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "audio file is empty" in result.message


def test_invalid_audio_file_is_rejected(tmp_path: Path) -> None:
    audio = tmp_path / "bad.wav"
    audio.write_text("not a wave file", encoding="utf-8")
    engine = _engine(tmp_path, audio_path=audio)
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "invalid audio file" in result.message


def test_audio_directory_is_rejected(tmp_path: Path) -> None:
    engine = _engine(tmp_path, audio_path=tmp_path)
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "audio path is not a file" in result.message


def test_external_valid_audio_is_used(tmp_path: Path) -> None:
    plan = _short_plan()
    audio = tmp_path / "voice.wav"
    _write_wav(audio, plan.pacing.duration_s)
    engine = _engine(tmp_path, audio_path=audio)
    result = engine.render(plan)
    assert result.rendered, result.message
    assert result.output_path is not None
    info = validate_media(Path(result.output_path), expect_audio=True)
    assert info.has_audio
    assert info.audio_sample_rate == 44100


def test_no_video_stream_is_rejected(tmp_path: Path) -> None:
    audio_only = tmp_path / "audio-only.m4a"
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run(
        [
            ffmpeg,
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:a",
            "aac",
            "-y",
            str(audio_only),
        ],
        capture_output=True,
        check=True,
    )
    with pytest.raises(MediaValidationError, match="missing video stream"):
        validate_media(audio_only, expect_audio=True)


def test_empty_and_corrupt_media_are_rejected(tmp_path: Path) -> None:
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    with pytest.raises(MediaValidationError, match="empty"):
        probe_media(empty)

    corrupt = tmp_path / "corrupt.mp4"
    corrupt.write_bytes(b"this is not an mp4")
    with pytest.raises(MediaValidationError, match="corrupt"):
        probe_media(corrupt)


def test_missing_media_file_and_directory_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(MediaValidationError, match="not found"):
        probe_media(tmp_path / "missing.mp4")
    with pytest.raises(MediaValidationError, match="not a file"):
        probe_media(tmp_path)


def test_wrong_resolution_is_rejected(tmp_path: Path) -> None:
    result = _engine(tmp_path).render(_short_plan())
    assert result.rendered, result.message
    assert result.output_path is not None
    with pytest.raises(MediaValidationError, match="width 360"):
        validate_media(
            result.output_path,
            expected_width=1080,
            expected_height=1920,
        )


def test_missing_audio_stream_is_rejected(tmp_path: Path) -> None:
    result = _engine(tmp_path, include_audio=False).render(_short_plan())
    assert result.rendered, result.message
    assert result.output_path is not None
    with pytest.raises(MediaValidationError, match="missing audio stream"):
        validate_media(result.output_path, expect_audio=True)


def test_fps_and_codec_mismatch_are_rejected(tmp_path: Path) -> None:
    result = _engine(tmp_path).render(_short_plan())
    assert result.rendered, result.message
    assert result.output_path is not None
    with pytest.raises(MediaValidationError, match="fps 4"):
        validate_media(result.output_path, expected_fps=30)
    with pytest.raises(MediaValidationError, match="video codec"):
        validate_media(result.output_path, expected_video_codec="hevc")
    with pytest.raises(MediaValidationError, match="audio codec"):
        validate_media(result.output_path, expected_audio_codec="mp3")


def test_missing_output_directory_is_created(tmp_path: Path) -> None:
    output_dir = tmp_path / "nested" / "renders"
    engine = FfmpegVideoEngine(output_dir, width=360, height=640, fps=4)
    result = engine.render(_short_plan())
    assert result.rendered, result.message
    assert output_dir.exists()


def test_output_directory_that_is_a_file_fails_cleanly(tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    engine = FfmpegVideoEngine(blocked / "renders", width=360, height=640, fps=4)
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "filesystem error" in result.message or "cannot write" in result.message


def test_arabic_plan_id_with_spaces_is_safe(tmp_path: Path) -> None:
    plan = _short_plan()
    plan.plan_id = "لغز ١ تجريبي"
    result = _engine(tmp_path).render(plan)
    assert result.rendered, result.message
    assert result.output_path is not None
    assert Path(result.output_path).name == "لغز ١ تجريبي.mp4"


def test_plan_id_path_traversal_is_sanitized(tmp_path: Path) -> None:
    plan = _short_plan()
    plan.plan_id = "../evil"
    result = _engine(tmp_path).render(plan)
    assert result.rendered, result.message
    assert result.output_path is not None
    output = Path(result.output_path)
    assert output.parent == tmp_path / "renders"
    assert ".." not in output.name


def test_existing_output_is_not_overwritten_by_default(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    first = engine.render(_short_plan())
    assert first.rendered, first.message
    assert first.output_path is not None
    first_path = Path(first.output_path)
    first_path.write_bytes(b"old-content")

    second = engine.render(_short_plan())
    assert second.rendered, second.message
    assert second.output_path is not None
    assert Path(second.output_path) != first_path
    assert first_path.read_bytes() == b"old-content"


def test_explicit_overwrite_replaces_existing_output(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    first = engine.render(_short_plan())
    assert first.rendered, first.message
    assert first.output_path is not None
    first_path = Path(first.output_path)
    first_path.write_bytes(b"old-content")

    second = _engine(tmp_path, overwrite=True).render(_short_plan())
    assert second.rendered, second.message
    assert second.output_path is not None
    assert Path(second.output_path) == first_path
    assert first_path.stat().st_size > 1000


def test_long_arabic_text_fits_within_safe_area(tmp_path: Path) -> None:
    plan = _short_plan()
    plan.main_question = (
        "أي رقم لا ينتمي إلى المجموعة التالية: ٢، ٤، ٦، ٩، ١٠، ١٢، ١٤، ١٦؟"
    )
    result = _engine(tmp_path).render(plan)
    assert result.rendered, result.message


def test_too_long_arabic_text_fails_clearly(tmp_path: Path) -> None:
    plan = _short_plan()
    plan.main_question = " ".join(["كلمة"] * 80)
    result = _engine(tmp_path).render(plan)
    assert not result.rendered
    assert "does not fit safely" in result.message


def test_too_few_scenes_is_rejected(tmp_path: Path) -> None:
    plan = _short_plan()
    plan.pacing = PacingPlan(
        duration_s=1.8,
        scenes=[
            Scene(
                purpose=ScenePurpose.HOOK,
                start_s=0.0,
                end_s=1.8,
                description="hook only",
            )
        ],
    )
    result = _engine(tmp_path).render(plan)
    assert not result.rendered
    assert "too few scenes" in result.message


def test_overlapping_timeline_is_rejected(tmp_path: Path) -> None:
    plan = _short_plan()
    scenes = [scene.model_copy(deep=True) for scene in plan.pacing.scenes]
    scenes[1].start_s = scenes[0].end_s - 0.5
    plan.pacing = PacingPlan(duration_s=plan.pacing.duration_s, scenes=scenes)
    result = _engine(tmp_path).render(plan)
    assert not result.rendered
    assert "overlap" in result.message


def test_too_many_options_are_rejected(tmp_path: Path) -> None:
    plan = _short_plan()
    plan.silent_viewing.options = ["١", "٢", "٣", "٤", "٥"]
    result = _engine(tmp_path).render(plan)
    assert not result.rendered
    assert "more than 4" in result.message


def test_extra_puzzle_outside_timeline_is_rejected(tmp_path: Path) -> None:
    plan = _plan_with_extra()
    extra = plan.extra_puzzle
    assert extra is not None
    extra.starts_at_s = plan.pacing.duration_s + 1
    result = _engine(tmp_path).render(plan)
    assert not result.rendered
    assert "extra puzzle" in result.message


def test_max_duration_truncates_output(tmp_path: Path) -> None:
    engine = _engine(tmp_path, max_duration_s=1.0)
    result = engine.render(_short_plan())
    assert result.rendered, result.message
    assert result.output_path is not None
    info = validate_media(
        result.output_path,
        expected_width=360,
        expected_height=640,
        expected_fps=4,
        expected_duration_s=1.0,
        expect_audio=True,
    )
    assert info.duration_s is not None
    assert abs(info.duration_s - 1.0) <= 0.5


def test_validate_output_can_be_disabled(tmp_path: Path) -> None:
    engine = _engine(tmp_path, validate_output=False)
    result = engine.render(_short_plan())
    assert result.rendered, result.message
    assert result.output_path is not None
    info = probe_media(result.output_path)
    assert info.has_video and info.has_audio


def test_partial_export_is_not_adopted(tmp_path: Path) -> None:
    engine = _engine(tmp_path, ffmpeg_exe="/bin/false")
    result = engine.render(_short_plan())
    assert not result.rendered
    assert result.output_path is None
    assert not list((tmp_path / "renders").glob("*.mp4"))


def test_render_is_reproducible_with_new_output_name(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    first = engine.render(_short_plan())
    second = engine.render(_short_plan())
    assert first.rendered and second.rendered
    assert first.output_path != second.output_path
    assert Path(first.output_path).exists()
    assert Path(second.output_path).exists()


def test_overwrite_true_reuses_output_name(tmp_path: Path) -> None:
    engine = _engine(tmp_path, overwrite=True)
    first = engine.render(_short_plan())
    second = engine.render(_short_plan())
    assert first.rendered and second.rendered
    assert first.output_path == second.output_path
    assert Path(second.output_path).exists()


def test_ffmpeg_permission_error_is_reported(tmp_path: Path) -> None:
    script = tmp_path / "not-executable.sh"
    script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    os.chmod(script, 0o644)
    engine = _engine(tmp_path, ffmpeg_exe=script)
    result = engine.render(_short_plan())
    assert not result.rendered
    assert "not executable" in result.message or "ffmpeg" in result.message.lower()
