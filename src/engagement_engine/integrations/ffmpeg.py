"""Reference MP4 renderer for engagement plans.

This renderer is deliberately small and deterministic: it turns a validated
plan into a playable vertical video with shaped Arabic text, scene labels,
a visual countdown and a progress bar. Production motion graphics belong to
the Video Engine integration; this adapter exists so the plan -> MP4 hand-off
is executable and testable end to end.
"""

from __future__ import annotations

import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageFont, features

from ..errors import MediaValidationError
from ..models import EngagementPlan, RenderResult, Scene, ScenePurpose

try:
    import imageio_ffmpeg
except ImportError:  # optional when the system ffmpeg is supplied explicitly
    imageio_ffmpeg = None

_ASSET_DIR = Path(__file__).resolve().parent.parent / "assets"
_DEFAULT_FONT = _ASSET_DIR / "Amiri-Regular.ttf"

_BG_TOP = (9, 15, 28)
_BG_BOTTOM = (18, 36, 66)
_TEXT = "#F8FAFC"
_MUTED = "#94A3B8"
_PANEL = "#12213A"

_ACCENTS = {
    ScenePurpose.HOOK: "#F59E0B",
    ScenePurpose.QUESTION: "#38BDF8",
    ScenePurpose.THINK: "#A78BFA",
    ScenePurpose.HINT: "#FBBF24",
    ScenePurpose.REVEAL: "#22C55E",
    ScenePurpose.EXPLANATION: "#34D399",
    ScenePurpose.EXTRA_PUZZLE: "#F472B6",
    ScenePurpose.COMMENT: "#60A5FA",
    ScenePurpose.SHARE: "#FB7185",
}

_LABELS = {
    ScenePurpose.HOOK: "التحدي",
    ScenePurpose.QUESTION: "السؤال",
    ScenePurpose.THINK: "فكّر",
    ScenePurpose.HINT: "تلميح",
    ScenePurpose.REVEAL: "الحل",
    ScenePurpose.EXPLANATION: "الشرح",
    ScenePurpose.EXTRA_PUZZLE: "لغز إضافي",
    ScenePurpose.COMMENT: "شاركنا",
    ScenePurpose.SHARE: "شارك التحدي",
}

_ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_HAS_RAQM = features.check("raqm")


def shape_arabic(text: str) -> str:
    """Shape Arabic glyphs and apply the bidi algorithm for Pillow."""
    if not text:
        return ""
    return get_display(arabic_reshaper.reshape(text))


def _arabic_number(value: int) -> str:
    return "".join(_ARABIC_DIGITS[int(digit)] for digit in str(value))


def _dim(hex_color: str, factor: float) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    red, green, blue = (int(value[index : index + 2], 16) for index in (0, 2, 4))
    factor = min(1.0, max(0.0, factor))
    return (int(red * factor), int(green * factor), int(blue * factor))


def _safe_stem(plan_id: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", plan_id).strip().strip(".")
    return cleaned[:120] or "plan"


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_VIDEO_RE = re.compile(
    r"Video:\s*([^,\s]+).*?,\s*(\d{2,5})x(\d{2,5})(?:,|\s).*?([\d.]+)\s*fps"
)
_AUDIO_RE = re.compile(r"Audio:\s*([^,\s]+).*?(\d+)\s*Hz")


@dataclass(frozen=True)
class MediaInfo:
    """Measured stream properties of a media file."""

    path: Path
    size_bytes: int
    duration_s: float | None
    width: int | None
    height: int | None
    fps: float | None
    video_codec: str | None
    audio_codec: str | None
    audio_sample_rate: int | None
    has_video: bool
    has_audio: bool


def _ffmpeg_executable(ffmpeg_exe: str | Path | None = None) -> str:
    if ffmpeg_exe is not None:
        candidate = Path(ffmpeg_exe)
        if not candidate.exists():
            raise MediaValidationError(f"ffmpeg executable not found: {candidate}")
        return str(candidate)
    if imageio_ffmpeg is not None:
        try:
            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:  # pragma: no cover - depends on optional install
            pass
    discovered = shutil.which("ffmpeg")
    if discovered:
        return discovered
    raise MediaValidationError(
        "ffmpeg is not available; install ffmpeg or pass ffmpeg_exe"
    )


def _run_ffmpeg_capture(
    command: list[str], *, timeout: float
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise MediaValidationError(
            f"ffmpeg executable not found: {command[0]}"
        ) from exc
    except PermissionError as exc:
        raise MediaValidationError(f"ffmpeg is not executable: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaValidationError(f"ffmpeg timed out after {timeout:g}s") from exc
    except OSError as exc:
        raise MediaValidationError(f"cannot run ffmpeg {command[0]}: {exc}") from exc


def _parse_duration(stderr: str) -> float | None:
    match = _DURATION_RE.search(stderr)
    if match is None:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def probe_media(
    path: str | Path,
    *,
    ffmpeg_exe: str | Path | None = None,
    timeout: float = 60.0,
) -> MediaInfo:
    """Read stream metadata from a media file without decoding it."""
    media_path = Path(path)
    if not media_path.exists():
        raise MediaValidationError(f"media file not found: {media_path}")
    if not media_path.is_file():
        raise MediaValidationError(f"media path is not a file: {media_path}")
    size = media_path.stat().st_size
    if size == 0:
        raise MediaValidationError(f"media file is empty: {media_path}")

    ffmpeg = _ffmpeg_executable(ffmpeg_exe)
    result = _run_ffmpeg_capture(
        [ffmpeg, "-hide_banner", "-i", str(media_path)], timeout=timeout
    )
    stderr = result.stderr or ""
    video = _VIDEO_RE.search(stderr)
    audio = _AUDIO_RE.search(stderr)
    duration = _parse_duration(stderr)
    if duration is None and video is None and audio is None:
        detail = stderr.strip().splitlines()[-1] if stderr.strip() else "no streams"
        raise MediaValidationError(
            f"unrecognized or corrupt media file {media_path}: {detail[-300:]}"
        )
    return MediaInfo(
        path=media_path,
        size_bytes=size,
        duration_s=duration,
        width=int(video.group(2)) if video else None,
        height=int(video.group(3)) if video else None,
        fps=float(video.group(4)) if video else None,
        video_codec=video.group(1).lower() if video else None,
        audio_codec=audio.group(1).lower() if audio else None,
        audio_sample_rate=int(audio.group(2)) if audio else None,
        has_video=video is not None,
        has_audio=audio is not None,
    )


def validate_media(
    path: str | Path,
    *,
    expected_width: int | None = None,
    expected_height: int | None = None,
    expected_fps: float | None = None,
    expected_duration_s: float | None = None,
    expect_audio: bool = True,
    expected_video_codec: str | None = None,
    expected_audio_codec: str | None = None,
    ffmpeg_exe: str | Path | None = None,
    decode: bool = True,
    timeout: float = 120.0,
) -> MediaInfo:
    """Validate stream presence, dimensions, timing and decodability."""
    info = probe_media(path, ffmpeg_exe=ffmpeg_exe, timeout=timeout)
    errors: list[str] = []

    if not info.has_video:
        errors.append("missing video stream")
    if expect_audio and not info.has_audio:
        errors.append("missing audio stream")
    if expected_width is not None and info.width != expected_width:
        errors.append(f"width {info.width} != {expected_width}")
    if expected_height is not None and info.height != expected_height:
        errors.append(f"height {info.height} != {expected_height}")
    if expected_fps is not None:
        if info.fps is None:
            errors.append("missing frame rate")
        elif abs(info.fps - expected_fps) > max(0.1, 1.0 / expected_fps):
            errors.append(f"fps {info.fps:g} != {expected_fps:g}")
    if expected_duration_s is not None:
        if info.duration_s is None:
            errors.append("missing duration")
        else:
            tolerance = max(0.5, 3.0 / (expected_fps or 30.0))
            if abs(info.duration_s - expected_duration_s) > tolerance:
                errors.append(
                    f"duration {info.duration_s:.3f}s != {expected_duration_s:.3f}s"
                )
    if expected_video_codec is not None:
        codec = info.video_codec or ""
        if expected_video_codec.lower() not in codec:
            errors.append(f"video codec {codec or 'none'} != {expected_video_codec}")
    if expect_audio and expected_audio_codec is not None:
        codec = info.audio_codec or ""
        if expected_audio_codec.lower() not in codec:
            errors.append(f"audio codec {codec or 'none'} != {expected_audio_codec}")

    ffmpeg = _ffmpeg_executable(ffmpeg_exe)
    if decode:
        full_decode = _run_ffmpeg_capture(
            [
                ffmpeg,
                "-v",
                "error",
                "-xerror",
                "-i",
                str(info.path),
                "-f",
                "null",
                "-",
            ],
            timeout=timeout,
        )
        if full_decode.returncode != 0:
            errors.append(
                "video decode failed: " + (full_decode.stderr or "").strip()[-300:]
            )
        if expect_audio and info.has_audio:
            audio_decode = _run_ffmpeg_capture(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-xerror",
                    "-i",
                    str(info.path),
                    "-map",
                    "0:a:0",
                    "-f",
                    "null",
                    "-",
                ],
                timeout=timeout,
            )
            if audio_decode.returncode != 0:
                errors.append(
                    "audio decode failed: " + (audio_decode.stderr or "").strip()[-300:]
                )

    if errors:
        raise MediaValidationError("; ".join(errors))
    return info


@dataclass(frozen=True)
class VideoRenderConfig:
    width: int = 1080
    height: int = 1920
    fps: int = 30
    font_path: Path = _DEFAULT_FONT
    max_duration_s: float | None = None
    crf: int = 23
    preset: str = "veryfast"
    include_audio: bool = True
    audio_sample_rate: int = 44100
    audio_bitrate: str = "128k"
    overwrite: bool = False
    audio_path: Path | None = None
    ffmpeg_exe: str | None = None
    render_timeout_s: float = 300.0
    validate_output: bool = True
    platform: str = "shorts"
    safe_top_pct: float = 0.14
    safe_bottom_pct: float = 0.25
    safe_side_pct: float = 0.06
    scene_transition_s: float = 0.16
    motion_graphics: bool = True


_PLATFORM_SAFE_MARGINS = {
    "shorts": (0.14, 0.25, 0.06),
    "tiktok": (0.16, 0.30, 0.08),
    "reels": (0.16, 0.28, 0.08),
}


class FfmpegVideoEngine:
    """Renders an :class:`EngagementPlan` into an H.264 MP4 with audio cues."""

    def __init__(
        self,
        output_dir: str | Path,
        *,
        width: int = 1080,
        height: int = 1920,
        fps: int = 30,
        font_path: str | Path | None = None,
        max_duration_s: float | None = None,
        crf: int = 23,
        include_audio: bool = True,
        audio_sample_rate: int = 44100,
        audio_bitrate: str = "128k",
        overwrite: bool = False,
        audio_path: str | Path | None = None,
        ffmpeg_exe: str | Path | None = None,
        render_timeout_s: float = 300.0,
        validate_output: bool = True,
        platform: str = "shorts",
        safe_top_pct: float | None = None,
        safe_bottom_pct: float | None = None,
        safe_side_pct: float | None = None,
        scene_transition_s: float = 0.16,
        motion_graphics: bool = True,
    ) -> None:
        if platform not in _PLATFORM_SAFE_MARGINS:
            raise ValueError(f"unknown platform: {platform}")
        default_top, default_bottom, default_side = _PLATFORM_SAFE_MARGINS[platform]
        self.config = VideoRenderConfig(
            width=width,
            height=height,
            fps=fps,
            font_path=Path(font_path) if font_path else _DEFAULT_FONT,
            max_duration_s=max_duration_s,
            crf=crf,
            include_audio=include_audio,
            audio_sample_rate=audio_sample_rate,
            audio_bitrate=audio_bitrate,
            overwrite=overwrite,
            audio_path=Path(audio_path) if audio_path is not None else None,
            ffmpeg_exe=str(ffmpeg_exe) if ffmpeg_exe is not None else None,
            render_timeout_s=render_timeout_s,
            validate_output=validate_output,
            platform=platform,
            safe_top_pct=default_top if safe_top_pct is None else safe_top_pct,
            safe_bottom_pct=(
                default_bottom if safe_bottom_pct is None else safe_bottom_pct
            ),
            safe_side_pct=default_side if safe_side_pct is None else safe_side_pct,
            scene_transition_s=scene_transition_s,
            motion_graphics=motion_graphics,
        )
        if not self.config.font_path.exists():
            raise FileNotFoundError(f"Arabic font not found: {self.config.font_path}")
        self.output_dir = Path(output_dir)
        self._scale = min(width / 1080, height / 1920)
        self._fonts: dict[int, ImageFont.FreeTypeFont] = {}
        self._background = self._make_background()

    @property
    def width(self) -> int:
        return self.config.width

    @property
    def height(self) -> int:
        return self.config.height

    def render(self, plan: EngagementPlan) -> RenderResult:
        audio_dir: tempfile.TemporaryDirectory[str] | None = None
        partial_path: Path | None = None
        try:
            self._validate_plan(plan)
            self.output_dir.mkdir(parents=True, exist_ok=True)
            output_path = self._output_path(plan.plan_id)
            ffmpeg = _ffmpeg_executable(self.config.ffmpeg_exe)

            duration = plan.pacing.duration_s
            if self.config.max_duration_s is not None:
                duration = min(duration, self.config.max_duration_s)
            duration = max(1 / self.config.fps, duration)

            audio_path: Path | None = None
            if self.config.include_audio:
                if self.config.audio_path is not None:
                    audio_path = self.config.audio_path
                    self._validate_audio_source(audio_path, ffmpeg)
                else:
                    audio_dir = tempfile.TemporaryDirectory(prefix="engagement-audio-")
                    audio_path = Path(audio_dir.name) / "audio.wav"
                    self._write_audio(plan, duration, audio_path)

            partial_path = self._temp_output_path(output_path)
            command = self._render_command(ffmpeg, audio_path, partial_path)
            failure = self._run_ffmpeg(command, plan, duration, partial_path)
            if failure is not None:
                return failure

            if self.config.validate_output:
                info = validate_media(
                    partial_path,
                    expected_width=self.width,
                    expected_height=self.height,
                    expected_fps=self.config.fps,
                    expected_duration_s=duration,
                    expect_audio=self.config.include_audio,
                    expected_video_codec="h264",
                    expected_audio_codec="aac" if self.config.include_audio else None,
                    ffmpeg_exe=ffmpeg,
                    timeout=self.config.render_timeout_s,
                )
            else:  # pragma: no cover - explicit opt-out
                info = probe_media(
                    partial_path,
                    ffmpeg_exe=ffmpeg,
                    timeout=self.config.render_timeout_s,
                )

            os.replace(partial_path, output_path)
            partial_path = None
            artifacts = {
                "video": str(output_path),
                "duration_s": f"{info.duration_s:.3f}" if info.duration_s else "",
                "width": str(info.width or ""),
                "height": str(info.height or ""),
                "fps": f"{info.fps:g}" if info.fps else "",
                "video_codec": info.video_codec or "",
                "audio_codec": info.audio_codec or "",
                "audio_sample_rate": str(info.audio_sample_rate or ""),
                "has_audio": str(info.has_audio).lower(),
                "size_bytes": str(info.size_bytes),
                "platform": self.config.platform,
                "safe_top_pct": f"{self.config.safe_top_pct:.3f}",
                "safe_bottom_pct": f"{self.config.safe_bottom_pct:.3f}",
                "safe_side_pct": f"{self.config.safe_side_pct:.3f}",
                "motion_graphics": str(self.config.motion_graphics).lower(),
            }
            message = "mp4 rendered with audio" if info.has_audio else "mp4 rendered"
            return RenderResult(
                rendered=True,
                output_path=str(output_path),
                artifacts=artifacts,
                message=message,
            )
        except MediaValidationError as exc:
            return RenderResult(rendered=False, message=str(exc))
        except FileNotFoundError as exc:
            return RenderResult(
                rendered=False, message=f"required executable or asset missing: {exc}"
            )
        except PermissionError as exc:
            return RenderResult(rendered=False, message=f"cannot write output: {exc}")
        except OSError as exc:
            return RenderResult(rendered=False, message=f"filesystem error: {exc}")
        except Exception as exc:  # pragma: no cover - defensive boundary
            return RenderResult(rendered=False, message=f"{type(exc).__name__}: {exc}")
        finally:
            if partial_path is not None:
                partial_path.unlink(missing_ok=True)
            if audio_dir is not None:
                audio_dir.cleanup()

    def write_cue_audio(
        self, plan: EngagementPlan, duration: float, path: str | Path
    ) -> Path:
        """Write the synthesized cue track for voiceover mixing."""
        target = Path(path)
        self._write_audio(plan, duration, target)
        return target

    def _validate_plan(self, plan: EngagementPlan) -> None:
        scenes = plan.pacing.scenes
        if len(scenes) < 4:
            raise MediaValidationError(
                "plan has too few scenes for a puzzle video; at least 4 are required"
            )
        purposes = {scene.purpose for scene in scenes}
        missing = {
            ScenePurpose.HOOK,
            ScenePurpose.QUESTION,
            ScenePurpose.REVEAL,
        } - purposes
        if missing:
            names = ", ".join(sorted(item.value for item in missing))
            raise MediaValidationError(f"plan is missing required scenes: {names}")
        starts = [scene.start_s for scene in scenes]
        if starts != sorted(starts):
            raise MediaValidationError("plan scenes must be ordered by start time")
        if abs(scenes[0].start_s) > 0.01:
            raise MediaValidationError("plan timeline must start at 0s")
        for previous, current in zip(scenes, scenes[1:], strict=False):
            if current.start_s < previous.end_s - 0.01:
                raise MediaValidationError("plan scenes overlap")
            if current.start_s - previous.end_s > 0.36:
                raise MediaValidationError("plan timeline contains a gap")
        if abs(scenes[-1].end_s - plan.pacing.duration_s) > 0.36:
            raise MediaValidationError(
                "plan duration does not match the final scene end time"
            )
        if plan.pacing.duration_s > 120:
            raise MediaValidationError("plan duration exceeds the 120s renderer limit")
        if len(plan.silent_viewing.options) > 4:
            raise MediaValidationError("plan has more than 4 answer options")
        if plan.extra_puzzle is not None and not (
            0 <= plan.extra_puzzle.starts_at_s <= plan.pacing.duration_s
        ):
            raise MediaValidationError("extra puzzle starts outside the timeline")

    def _safe_stem(self, plan_id: str) -> str:
        return _safe_stem(plan_id)

    def _output_path(self, plan_id: str) -> Path:
        stem = self._safe_stem(plan_id)
        candidate = self.output_dir / f"{stem}.mp4"
        if self.config.overwrite or not candidate.exists():
            return candidate
        for index in range(2, 1000):
            candidate = self.output_dir / f"{stem}-{index}.mp4"
            if not candidate.exists():
                return candidate
        raise MediaValidationError("too many existing output files for this plan")

    def _temp_output_path(self, output_path: Path) -> Path:
        descriptor, name = tempfile.mkstemp(
            prefix=f".{output_path.stem}.",
            suffix=".part.mp4",
            dir=self.output_dir,
        )
        os.close(descriptor)
        return Path(name)

    def _validate_audio_source(self, audio_path: Path, ffmpeg: str) -> None:
        if not audio_path.exists():
            raise MediaValidationError(f"audio file not found: {audio_path}")
        if not audio_path.is_file():
            raise MediaValidationError(f"audio path is not a file: {audio_path}")
        if audio_path.stat().st_size == 0:
            raise MediaValidationError(f"audio file is empty: {audio_path}")
        result = _run_ffmpeg_capture(
            [
                ffmpeg,
                "-v",
                "error",
                "-xerror",
                "-i",
                str(audio_path),
                "-f",
                "null",
                "-",
            ],
            timeout=self.config.render_timeout_s,
        )
        if result.returncode != 0:
            detail = (result.stderr or "").strip()[-300:]
            raise MediaValidationError(f"invalid audio file {audio_path}: {detail}")

    def _render_command(
        self, ffmpeg: str, audio_path: Path | None, output_path: Path
    ) -> list[str]:
        command = [
            ffmpeg,
            "-y",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{self.width}x{self.height}",
            "-r",
            str(self.config.fps),
            "-i",
            "-",
        ]
        if audio_path is not None:
            command += ["-i", str(audio_path)]
        command += [
            "-c:v",
            "libx264",
            "-preset",
            self.config.preset,
            "-crf",
            str(self.config.crf),
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(self.config.fps),
        ]
        if audio_path is not None:
            command += [
                "-c:a",
                "aac",
                "-b:a",
                self.config.audio_bitrate,
                "-ar",
                str(self.config.audio_sample_rate),
                "-ac",
                "1",
                "-shortest",
            ]
        command += ["-movflags", "+faststart", str(output_path)]
        return command

    def _run_ffmpeg(
        self,
        command: list[str],
        plan: EngagementPlan,
        duration: float,
        partial_path: Path,
    ) -> RenderResult | None:
        frame_count = max(1, math.ceil(duration * self.config.fps))
        with tempfile.TemporaryFile() as stderr_file:
            try:
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=stderr_file,
                )
            except FileNotFoundError as exc:
                raise MediaValidationError(
                    f"ffmpeg executable not found: {command[0]}"
                ) from exc
            except PermissionError as exc:
                raise MediaValidationError(
                    f"ffmpeg is not executable: {command[0]}"
                ) from exc

            assert process.stdin is not None
            interrupted = False
            writer_error: list[BaseException] = []

            def write_frames() -> None:
                nonlocal interrupted
                try:
                    for index in range(frame_count):
                        timestamp = min(duration, index / self.config.fps)
                        frame = self._frame(plan, timestamp, duration)
                        try:
                            process.stdin.write(frame.tobytes())
                        except (BrokenPipeError, ValueError):
                            interrupted = True
                            return
                    try:
                        process.stdin.close()
                    except (BrokenPipeError, ValueError):
                        interrupted = True
                except BaseException as exc:  # pragma: no cover - defensive
                    writer_error.append(exc)
                    try:
                        process.kill()
                    except OSError:
                        pass

            writer = threading.Thread(target=write_frames, daemon=True)
            writer.start()
            try:
                return_code = process.wait(timeout=self.config.render_timeout_s)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                writer.join(timeout=2.0)
                stderr_file.seek(0)
                detail = stderr_file.read().decode("utf-8", errors="replace").strip()
                return RenderResult(
                    rendered=False,
                    message=(
                        f"ffmpeg timed out after {self.config.render_timeout_s:g}s"
                        + (f": {detail[-500:]}" if detail else "")
                    ),
                )
            writer.join(timeout=2.0)
            if writer.is_alive():
                process.kill()
                process.wait()
                return RenderResult(
                    rendered=False,
                    message="ffmpeg did not consume all frames before the timeout",
                )
            if writer_error:
                raise writer_error[0]

            stderr_file.seek(0)
            error = stderr_file.read().decode("utf-8", errors="replace").strip()
            if interrupted:
                return RenderResult(
                    rendered=False,
                    message=(
                        "ffmpeg input was interrupted before all frames were written"
                        + (f": {error[-500:]}" if error else "")
                    ),
                )
            if return_code != 0:
                return RenderResult(
                    rendered=False,
                    message=f"ffmpeg failed ({return_code}): {error[-800:]}",
                )
            if not partial_path.exists() or partial_path.stat().st_size == 0:
                return RenderResult(
                    rendered=False, message="ffmpeg produced an empty file"
                )
        return None

    def _font(self, size: int) -> ImageFont.FreeTypeFont:
        key = max(8, round(size * self._scale))
        if key not in self._fonts:
            self._fonts[key] = ImageFont.truetype(str(self.config.font_path), key)
        return self._fonts[key]

    def _draw_text(
        self,
        draw: ImageDraw.ImageDraw,
        xy: tuple[float, float],
        text: str,
        font: ImageFont.FreeTypeFont,
        fill: str,
        anchor: str = "mm",
    ) -> None:
        # libraqm shapes Arabic and applies bidi in one pass. Without it, fall
        # back to pre-shaped presentation forms.
        if _HAS_RAQM:
            draw.text(
                xy,
                text,
                font=font,
                fill=fill,
                anchor=anchor,
                direction="rtl",
                language="ar",
            )
        else:
            draw.text(
                xy,
                shape_arabic(text),
                font=font,
                fill=fill,
                anchor=anchor,
            )

    def _text_bbox(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont,
    ) -> tuple[int, int, int, int]:
        if _HAS_RAQM:
            return draw.textbbox(
                (0, 0), text, font=font, direction="rtl", language="ar"
            )
        return draw.textbbox((0, 0), shape_arabic(text), font=font)

    def _text_width(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont,
    ) -> float:
        if _HAS_RAQM:
            return draw.textlength(text, font=font, direction="rtl", language="ar")
        return draw.textlength(shape_arabic(text), font=font)

    def _split_long_word(
        self,
        draw: ImageDraw.ImageDraw,
        word: str,
        font: ImageFont.FreeTypeFont,
        max_width: float,
    ) -> list[str]:
        if self._text_width(draw, word, font) <= max_width:
            return [word]
        chunks: list[str] = []
        current = ""
        for character in word:
            candidate = current + character
            if current and self._text_width(draw, candidate, font) > max_width:
                chunks.append(current)
                current = character
            else:
                current = candidate
        if current:
            chunks.append(current)
        return chunks

    def _wrap_to_width(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont,
        max_width: float,
        *,
        balanced: bool = True,
    ) -> list[str]:
        words = text.split()
        if not words:
            return []
        lines: list[str] = []
        current = ""
        for word in words:
            for part in self._split_long_word(draw, word, font, max_width):
                candidate = f"{current} {part}".strip()
                if not current or self._text_width(draw, candidate, font) <= max_width:
                    current = candidate
                else:
                    lines.append(current)
                    current = part
        if current:
            lines.append(current)
        if balanced and len(lines) == 2 and len(words) > 2:
            best = lines
            best_difference = abs(
                self._text_width(draw, lines[0], font)
                - self._text_width(draw, lines[1], font)
            )
            for index in range(1, len(words)):
                left = " ".join(words[:index])
                right = " ".join(words[index:])
                if (
                    self._text_width(draw, left, font) <= max_width
                    and self._text_width(draw, right, font) <= max_width
                ):
                    difference = abs(
                        self._text_width(draw, left, font)
                        - self._text_width(draw, right, font)
                    )
                    if difference < best_difference:
                        best = [left, right]
                        best_difference = difference
            lines = best
        return lines

    def _write_audio(self, plan: EngagementPlan, duration: float, path: Path) -> None:
        sample_rate = self.config.audio_sample_rate
        samples = [0.0] * max(1, int(duration * sample_rate))
        starts: dict[ScenePurpose, float] = {}
        ends: dict[ScenePurpose, float] = {}
        for scene in plan.pacing.scenes:
            starts.setdefault(scene.purpose, scene.start_s)
            ends[scene.purpose] = max(ends.get(scene.purpose, scene.end_s), scene.end_s)

        self._mix_ambient(samples)
        self._mix_whoosh(samples, 0.0, 1.1, 0.42)
        self._mix_tone(samples, 0.02, 0.28, 82, 0.55, decay=8.0)
        self._mix_tone(samples, 0.02, 0.09, 1600, 0.18, decay=45.0)

        question_start = starts.get(ScenePurpose.QUESTION)
        if question_start is not None:
            self._mix_tone(samples, question_start, 0.06, 1200, 0.16, decay=55.0)

        think_start = starts.get(ScenePurpose.THINK)
        think_end = ends.get(ScenePurpose.THINK)
        if think_start is not None and think_end is not None:
            tick = think_start
            while tick < think_end - 0.05:
                self._mix_tone(samples, tick, 0.045, 1700, 0.14, decay=70.0)
                tick += 1.0

        reveal_start = starts.get(ScenePurpose.REVEAL)
        if reveal_start is not None:
            self._mix_tone(samples, reveal_start, 0.7, 880, 0.22, decay=5.0)
            self._mix_tone(samples, reveal_start + 0.08, 0.7, 1320, 0.16, decay=6.0)

        extra_start = starts.get(ScenePurpose.EXTRA_PUZZLE)
        if extra_start is not None:
            self._mix_whoosh(samples, extra_start, 0.75, 0.22)
            self._mix_tone(samples, extra_start, 0.08, 1000, 0.1, decay=45.0)

        for purpose, amplitude in (
            (ScenePurpose.COMMENT, 0.12),
            (ScenePurpose.SHARE, 0.12),
        ):
            start = starts.get(purpose)
            if start is not None:
                self._mix_tone(samples, start, 0.06, 1400, amplitude, decay=50.0)

        self._fade_edges(samples)
        peak = max((abs(value) for value in samples), default=0.0)
        gain = min(1.0, 0.95 / peak) if peak > 0 else 1.0
        pcm = array(
            "h",
            (int(max(-1.0, min(1.0, value * gain)) * 32767) for value in samples),
        )
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(sample_rate)
            handle.writeframes(pcm.tobytes())

    def _mix_ambient(self, samples: list[float]) -> None:
        sample_rate = self.config.audio_sample_rate
        for index in range(len(samples)):
            moment = index / sample_rate
            tremolo = 0.82 + 0.18 * math.sin(2 * math.pi * 0.11 * moment)
            bed = 0.014 * math.sin(2 * math.pi * 110 * moment)
            bed += 0.010 * math.sin(2 * math.pi * 164.81 * moment + 0.7)
            bed += 0.006 * math.sin(2 * math.pi * 220 * moment + 1.4)
            samples[index] += bed * tremolo
        duration = len(samples) / sample_rate
        beat = 0.0
        while beat < duration:
            self._mix_tone(samples, beat, 0.18, 220, 0.018, decay=18.0)
            beat += 2.0

    def _fade_edges(self, samples: list[float]) -> None:
        sample_rate = self.config.audio_sample_rate
        fade_in = min(len(samples), max(1, int(0.03 * sample_rate)))
        for index in range(fade_in):
            samples[index] *= index / fade_in
        fade_out = min(len(samples), max(1, int(0.06 * sample_rate)))
        for index in range(fade_out):
            samples[-1 - index] *= index / fade_out

    def _mix_tone(
        self,
        samples: list[float],
        start: float,
        duration: float,
        frequency: float,
        amplitude: float,
        *,
        decay: float = 0.0,
    ) -> None:
        sample_rate = self.config.audio_sample_rate
        for index in range(int(duration * sample_rate)):
            moment = index / sample_rate
            envelope = math.exp(-decay * moment) if decay else 1.0
            position = int((start + moment) * sample_rate)
            if 0 <= position < len(samples):
                samples[position] += (
                    amplitude * envelope * math.sin(2 * math.pi * frequency * moment)
                )

    def _mix_whoosh(
        self,
        samples: list[float],
        start: float,
        duration: float,
        amplitude: float,
    ) -> None:
        sample_rate = self.config.audio_sample_rate
        noise = random.Random(7)
        filtered = 0.0
        for index in range(int(duration * sample_rate)):
            moment = index / sample_rate
            envelope = math.sin(math.pi * min(1.0, moment / duration)) ** 2
            filtered = 0.86 * filtered + 0.14 * noise.uniform(-1.0, 1.0)
            position = int((start + moment) * sample_rate)
            if 0 <= position < len(samples):
                samples[position] += amplitude * envelope * filtered

    def _make_background(self) -> Image.Image:
        image = Image.new("RGB", (self.width, self.height), _BG_TOP)
        draw = ImageDraw.Draw(image)
        for y in range(self.height):
            ratio = y / max(1, self.height - 1)
            color = tuple(
                round(top + (bottom - top) * ratio)
                for top, bottom in zip(_BG_TOP, _BG_BOTTOM, strict=True)
            )
            draw.line((0, y, self.width, y), fill=color)
        for x in range(0, self.width, 90):
            draw.line((x, 0, x, self.height), fill="#12203A", width=1)
        return image

    def _frame(
        self, plan: EngagementPlan, timestamp: float, duration: float
    ) -> Image.Image:
        image = self._background.copy()
        draw = ImageDraw.Draw(image)
        scene = self._active_scene(plan, timestamp)
        accent = _ACCENTS[scene.purpose]
        self._draw_motion_layer(draw, plan, scene, accent, timestamp)
        self._draw_header(draw, scene.purpose, accent, timestamp, duration)

        if scene.purpose is ScenePurpose.HOOK:
            self._draw_centered(
                draw,
                plan.hook.text,
                84,
                self.height * 0.40,
                _TEXT,
                max_height=self.height * 0.20,
                max_lines=3,
                min_font_size=48,
            )
            self._draw_centered(
                draw,
                "هل يمكنك حلها؟",
                38,
                self.height * 0.58,
                _MUTED,
                max_height=self.height * 0.06,
                max_lines=1,
                min_font_size=30,
            )
        elif scene.purpose is ScenePurpose.QUESTION:
            self._draw_centered(
                draw,
                plan.main_question,
                62,
                self.height * 0.25,
                _TEXT,
                max_height=self.height * 0.14,
                max_lines=3,
                min_font_size=48,
            )
            self._draw_options(draw, plan.silent_viewing.options, 0.39, accent)
            self._draw_centered(
                draw,
                "اختر الإجابة الصحيحة",
                36,
                self.height * 0.69,
                accent,
                max_height=self.height * 0.04,
                max_lines=1,
                min_font_size=30,
            )
        elif scene.purpose is ScenePurpose.THINK:
            think_scenes = [
                item
                for item in plan.pacing.scenes
                if item.purpose is ScenePurpose.THINK
            ]
            think_start = min(
                (item.start_s for item in think_scenes), default=scene.start_s
            )
            think_end = max((item.end_s for item in think_scenes), default=scene.end_s)
            remaining = max(0.0, think_end - timestamp)
            total = max(0.001, think_end - think_start)
            self._draw_centered(
                draw,
                plan.main_question,
                54,
                self.height * 0.23,
                _TEXT,
                max_height=self.height * 0.10,
                max_lines=3,
                min_font_size=40,
            )
            self._draw_timer(draw, remaining, total, accent)
            if plan.thinking_time.prompt_text:
                self._draw_centered(
                    draw,
                    plan.thinking_time.prompt_text,
                    32,
                    self.height * 0.70,
                    _MUTED,
                    max_height=self.height * 0.03,
                    max_lines=1,
                    min_font_size=28,
                )
        elif scene.purpose is ScenePurpose.HINT and plan.hint is not None:
            self._draw_centered(
                draw,
                "تلميح",
                42,
                self.height * 0.22,
                accent,
                max_height=self.height * 0.05,
                max_lines=1,
                min_font_size=34,
            )
            self._draw_centered(
                draw,
                plan.hint.text,
                58,
                self.height * 0.40,
                _TEXT,
                max_height=self.height * 0.18,
                max_lines=4,
                min_font_size=40,
            )
        elif scene.purpose is ScenePurpose.REVEAL:
            self._draw_centered(
                draw,
                "الإجابة الصحيحة",
                42,
                self.height * 0.23,
                accent,
                max_height=self.height * 0.05,
                max_lines=1,
                min_font_size=34,
            )
            self._draw_centered(
                draw,
                plan.reveal.answer,
                150,
                self.height * 0.42,
                _TEXT,
                max_width=self.width * 0.80,
                max_height=self.height * 0.16,
                max_lines=2,
                min_font_size=72,
            )
            self._draw_centered(
                draw,
                plan.reveal.text,
                38,
                self.height * 0.62,
                _MUTED,
                max_height=self.height * 0.10,
                max_lines=2,
                min_font_size=32,
            )
        elif scene.purpose is ScenePurpose.EXPLANATION:
            self._draw_centered(
                draw,
                "لماذا؟",
                44,
                self.height * 0.20,
                accent,
                max_height=self.height * 0.05,
                max_lines=1,
                min_font_size=34,
            )
            self._draw_centered(
                draw,
                plan.explanation.text,
                50,
                self.height * 0.40,
                _TEXT,
                max_height=self.height * 0.22,
                max_lines=4,
                min_font_size=34,
            )
        elif (
            scene.purpose is ScenePurpose.EXTRA_PUZZLE and plan.extra_puzzle is not None
        ):
            extra = plan.extra_puzzle
            self._draw_centered(
                draw,
                "قبل أن تغادر…",
                44,
                self.height * 0.24,
                accent,
                max_height=self.height * 0.05,
                max_lines=1,
                min_font_size=34,
            )
            self._draw_centered(
                draw,
                extra.text,
                52,
                self.height * 0.33,
                _TEXT,
                max_height=self.height * 0.14,
                max_lines=4,
                min_font_size=40,
            )
            self._draw_options(draw, extra.options, 0.43, accent, spacing=0.075)
            self._draw_centered(
                draw,
                extra.prompt,
                36,
                self.height * 0.70,
                _MUTED,
                max_height=self.height * 0.04,
                max_lines=1,
                min_font_size=30,
            )
        elif scene.purpose is ScenePurpose.COMMENT:
            self._draw_centered(
                draw,
                plan.comment_prompt.text,
                56,
                self.height * 0.40,
                _TEXT,
                max_height=self.height * 0.14,
                max_lines=3,
                min_font_size=36,
            )
            self._draw_centered(
                draw,
                "ناقش طريقتك في الحل",
                36,
                self.height * 0.55,
                accent,
                max_height=self.height * 0.04,
                max_lines=1,
                min_font_size=30,
            )
        elif scene.purpose is ScenePurpose.SHARE:
            self._draw_centered(
                draw,
                plan.share_trigger.text,
                52,
                self.height * 0.40,
                _TEXT,
                max_height=self.height * 0.14,
                max_lines=3,
                min_font_size=36,
            )
            self._draw_centered(
                draw,
                "من أول شخص ستختبره؟",
                36,
                self.height * 0.55,
                accent,
                max_height=self.height * 0.04,
                max_lines=1,
                min_font_size=30,
            )

        self._draw_caption(draw, plan, accent)
        elapsed = timestamp - scene.start_s
        if (
            self.config.scene_transition_s > 0
            and 0 <= elapsed < self.config.scene_transition_s
        ):
            self._draw_transition(draw, elapsed, accent)
        if 0 < elapsed < 0.12:
            image = Image.blend(self._background, image, min(1.0, elapsed / 0.12))
        return image

    def _draw_motion_layer(
        self,
        draw: ImageDraw.ImageDraw,
        plan: EngagementPlan,
        scene: Scene,
        accent: str,
        timestamp: float,
    ) -> None:
        if not self.config.motion_graphics:
            return
        dim = _dim(accent, 0.28)
        for index in range(14):
            x = (0.08 + (index * 0.071) % 0.84) * self.width
            phase = (timestamp * 0.045 + index * 0.137) % 1.0
            y = (0.82 - phase * 0.58) * self.height
            radius = max(1.5, (2 + index % 3) * self._scale)
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=dim)
        if scene.purpose in {ScenePurpose.HOOK, ScenePurpose.REVEAL}:
            progress = min(1.0, max(0.0, (timestamp - scene.start_s) / 0.8))
            radius = (0.12 + progress * 0.22) * self.width
            draw.ellipse(
                (
                    self.width / 2 - radius,
                    self.height * 0.42 - radius,
                    self.width / 2 + radius,
                    self.height * 0.42 + radius,
                ),
                outline=_dim(accent, 0.45),
                width=max(2, int(3 * self._scale)),
            )
        cues = plan.metadata.get("motion_cues") or plan.presentation.focus_changes
        if cues:
            for index, cue in enumerate(list(cues)[:4]):
                cx = self.width * (0.10 + index * 0.055)
                cy = self.height * (0.205 + (0.012 if index % 2 else 0))
                self._draw_shape(draw, cx, cy, accent, index, timestamp)

    def _draw_shape(
        self,
        draw: ImageDraw.ImageDraw,
        cx: float,
        cy: float,
        accent: str,
        index: int,
        timestamp: float,
    ) -> None:
        size = max(5.0, 9 * self._scale)
        pulse = 0.75 + 0.25 * math.sin(timestamp * 4 + index)
        color = _dim(accent, 0.62 * pulse)
        if index % 3 == 0:
            draw.regular_polygon((cx, cy, size), n_sides=4, rotation=45, fill=color)
        elif index % 3 == 1:
            draw.ellipse(
                (cx - size, cy - size, cx + size, cy + size), outline=color, width=2
            )
        else:
            draw.polygon(
                [(cx, cy - size), (cx + size, cy + size), (cx - size, cy + size)],
                fill=color,
            )

    def _draw_caption(
        self, draw: ImageDraw.ImageDraw, plan: EngagementPlan, accent: str
    ) -> None:
        captions = plan.silent_viewing.captions_text
        if not plan.silent_viewing.has_voiceover or not captions:
            return
        first_line = next(
            (line.strip() for line in captions.splitlines() if line.strip()), ""
        )
        if not first_line:
            return
        if len(first_line) > 82:
            first_line = first_line[:79].rstrip() + "…"
        try:
            self._draw_centered(
                draw,
                first_line,
                28,
                self.height * 0.66,
                _TEXT,
                max_width=self.width * (1 - 2 * self.config.safe_side_pct),
                max_height=self.height * 0.035,
                max_lines=1,
                min_font_size=22,
            )
        except MediaValidationError:
            return
        draw.line(
            (
                self.width * 0.30,
                self.height * 0.69,
                self.width * 0.70,
                self.height * 0.69,
            ),
            fill=_dim(accent, 0.35),
            width=max(1, int(2 * self._scale)),
        )

    def _draw_transition(
        self, draw: ImageDraw.ImageDraw, elapsed: float, accent: str
    ) -> None:
        progress = min(
            1.0, max(0.0, elapsed / max(0.001, self.config.scene_transition_s))
        )
        x = self.width * (1.0 - progress)
        width = max(2, int(8 * self._scale))
        draw.rectangle(
            (x - width, 0, x + width, self.height),
            fill=_dim(accent, 0.20),
        )

    def _active_scene(self, plan: EngagementPlan, timestamp: float) -> Scene:
        for scene in plan.pacing.scenes:
            if scene.start_s <= timestamp < scene.end_s:
                return scene
        return plan.pacing.scenes[-1]

    def _draw_header(
        self,
        draw: ImageDraw.ImageDraw,
        purpose: ScenePurpose,
        accent: str,
        timestamp: float,
        duration: float,
    ) -> None:
        label = _LABELS[purpose]
        font = self._font(30)
        bbox = self._text_bbox(draw, label, font)
        pill_height = max(20, int(58 * self._scale))
        pill_width = bbox[2] - bbox[0] + max(20, int(56 * self._scale))
        pill_left = (self.width - pill_width) / 2
        pill_top = self.height * max(0.145, self.config.safe_top_pct + 0.005)
        draw.rounded_rectangle(
            (pill_left, pill_top, pill_left + pill_width, pill_top + pill_height),
            radius=pill_height // 2,
            fill="#0F1B30",
            outline=accent,
            width=max(1, int(2 * self._scale)),
        )
        self._draw_text(
            draw,
            (self.width / 2, pill_top + pill_height / 2),
            label,
            font,
            accent,
        )
        bar_left = self.width * max(0.10, self.config.safe_side_pct + 0.02)
        bar_width = self.width * (1 - 2 * max(0.10, self.config.safe_side_pct + 0.02))
        bar_top = self.height * min(0.73, 1 - self.config.safe_bottom_pct - 0.02)
        bar_height = max(4, int(10 * self._scale))
        progress = min(1.0, max(0.0, timestamp / max(0.001, duration)))
        draw.rounded_rectangle(
            (bar_left, bar_top, bar_left + bar_width, bar_top + bar_height),
            radius=bar_height // 2,
            fill="#1E293B",
        )
        if progress > 0:
            draw.rounded_rectangle(
                (
                    bar_left,
                    bar_top,
                    bar_left + bar_width * progress,
                    bar_top + bar_height,
                ),
                radius=bar_height // 2,
                fill=accent,
            )

    def _fit_text(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        preferred_size: int,
        min_size: int,
        max_width: float,
        max_height: float,
        max_lines: int,
        line_spacing: float = 1.5,
    ) -> tuple[ImageFont.FreeTypeFont, list[str], int]:
        size = max(min_size, preferred_size)
        while size >= min_size:
            font = self._font(size)
            lines = self._wrap_to_width(draw, text, font, max_width)
            line_height = max(1, int(round(font.size * line_spacing)))
            if (
                lines
                and len(lines) <= max_lines
                and len(lines) * line_height <= max_height
            ):
                return font, lines, line_height
            size -= 2
        font = self._font(min_size)
        lines = self._wrap_to_width(draw, text, font, max_width)
        line_height = max(1, int(round(font.size * line_spacing)))
        if not lines or len(lines) > max_lines or len(lines) * line_height > max_height:
            raise MediaValidationError(
                f"text does not fit safely inside the video safe area: {text[:60]!r}"
            )
        return font, lines, line_height

    def _draw_centered(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        font_size: int,
        center_y: float,
        fill: str,
        *,
        max_width: float | None = None,
        max_height: float | None = None,
        max_lines: int = 4,
        min_font_size: int = 24,
        line_spacing: float = 1.5,
    ) -> None:
        if not text:
            return
        font, lines, line_height = self._fit_text(
            draw,
            text,
            font_size,
            min_font_size,
            max_width if max_width is not None else self.width * 0.86,
            max_height if max_height is not None else self.height * 0.30,
            max_lines,
            line_spacing,
        )
        start = center_y - (len(lines) * line_height) / 2 + line_height / 2
        for index, line in enumerate(lines):
            self._draw_text(
                draw,
                (self.width / 2, start + index * line_height),
                line,
                font,
                fill,
            )

    def _draw_options(
        self,
        draw: ImageDraw.ImageDraw,
        options: list[str],
        start_y: float,
        accent: str,
        *,
        spacing: float = 0.08,
    ) -> None:
        if not options:
            return
        max_text_width = self.width * 0.78
        for index, option in enumerate(options[:4]):
            center_y = self.height * start_y + index * self.height * spacing
            font, lines, line_height = self._fit_text(
                draw,
                option,
                46,
                32,
                max_text_width,
                self.height * 0.06,
                2,
                1.2,
            )
            max_line_width = max(self._text_width(draw, line, font) for line in lines)
            box_height = max(
                max(28, int(78 * self._scale)),
                len(lines) * line_height + max(16, int(24 * self._scale)),
            )
            box_width = min(
                self.width * 0.88,
                max(
                    self.width * 0.42,
                    max_line_width + max(24, int(90 * self._scale)),
                ),
            )
            left = (self.width - box_width) / 2
            draw.rounded_rectangle(
                (
                    left,
                    center_y - box_height / 2,
                    left + box_width,
                    center_y + box_height / 2,
                ),
                radius=max(8, int(26 * self._scale)),
                fill=_PANEL,
                outline=accent,
                width=max(1, int(2 * self._scale)),
            )
            text_y = center_y - (len(lines) - 1) * line_height / 2
            for line_index, line in enumerate(lines):
                self._draw_text(
                    draw,
                    (self.width / 2, text_y + line_index * line_height),
                    line,
                    font,
                    _TEXT,
                )

    def _draw_timer(
        self,
        draw: ImageDraw.ImageDraw,
        remaining: float,
        total: float,
        accent: str,
    ) -> None:
        seconds = max(0, math.ceil(remaining))
        center = (self.width / 2, self.height * 0.45)
        radius = min(self.width, self.height) * 0.155
        ring_width = max(4, int(12 * self._scale))
        ring_box = (
            center[0] - radius,
            center[1] - radius,
            center[0] + radius,
            center[1] + radius,
        )
        draw.ellipse(ring_box, outline="#1E293B", width=ring_width)
        progress = min(1.0, max(0.0, 1 - remaining / total))
        if progress > 0:
            draw.arc(
                ring_box,
                start=-90,
                end=-90 + 360 * progress,
                fill=accent,
                width=ring_width,
            )
        self._draw_text(
            draw,
            center,
            _arabic_number(seconds),
            self._font(170),
            accent,
        )
        self._draw_text(
            draw,
            (center[0], center[1] + radius + self.height * 0.025),
            "ثانية",
            self._font(38),
            _MUTED,
        )
        bar_width = self.width * 0.60
        left = (self.width - bar_width) / 2
        top = self.height * 0.66
        bar_height = max(4, int(16 * self._scale))
        draw.rounded_rectangle(
            (left, top, left + bar_width, top + bar_height),
            radius=bar_height // 2,
            fill="#1E293B",
        )
        if progress > 0:
            draw.rounded_rectangle(
                (left, top, left + bar_width * progress, top + bar_height),
                radius=bar_height // 2,
                fill=accent,
            )
