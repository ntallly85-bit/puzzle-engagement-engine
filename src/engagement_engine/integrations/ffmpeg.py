"""Reference MP4 renderer for engagement plans.

This renderer is deliberately small and deterministic: it turns a validated
plan into a playable vertical video with shaped Arabic text, scene labels,
a visual countdown and a progress bar. Production motion graphics belong to
the Video Engine integration; this adapter exists so the plan -> MP4 hand-off
is executable and testable end to end.
"""

from __future__ import annotations

import math
import random
import subprocess
import tempfile
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

import arabic_reshaper
import imageio_ffmpeg
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageFont, features

from ..models import EngagementPlan, RenderResult, Scene, ScenePurpose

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
    ) -> None:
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
        audio_path: Path | None = None
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            duration = plan.pacing.duration_s
            if self.config.max_duration_s is not None:
                duration = min(duration, self.config.max_duration_s)
            duration = max(1 / self.config.fps, duration)
            frame_count = max(1, math.ceil(duration * self.config.fps))
            output_path = self.output_dir / f"{plan.plan_id}.mp4"

            if self.config.include_audio:
                with tempfile.NamedTemporaryFile(
                    suffix=".wav", dir=self.output_dir, delete=False
                ) as handle:
                    audio_path = Path(handle.name)
                self._write_audio(plan, duration, audio_path)

            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            command = [
                ffmpeg,
                "-y",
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
            ]
            if audio_path is not None:
                command += [
                    "-c:a",
                    "aac",
                    "-b:a",
                    self.config.audio_bitrate,
                    "-shortest",
                ]
            command += ["-movflags", "+faststart", str(output_path)]
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            assert process.stdin is not None
            try:
                for index in range(frame_count):
                    timestamp = min(duration, index / self.config.fps)
                    process.stdin.write(
                        self._frame(plan, timestamp, duration).tobytes()
                    )
                process.stdin.close()
            except BrokenPipeError:
                pass
            return_code = process.wait()
            error = (
                process.stderr.read().decode("utf-8", errors="replace")
                if process.stderr
                else ""
            )
            if return_code != 0:
                return RenderResult(
                    rendered=False,
                    message=f"ffmpeg failed: {error.strip()[-500:]}",
                )
            if not output_path.exists() or output_path.stat().st_size == 0:
                return RenderResult(
                    rendered=False, message="ffmpeg produced an empty file"
                )
            return RenderResult(
                rendered=True,
                output_path=str(output_path),
                artifacts={"video": str(output_path)},
                message="mp4 rendered with audio"
                if audio_path is not None
                else "mp4 rendered",
            )
        except Exception as exc:  # pragma: no cover - defensive boundary
            return RenderResult(rendered=False, message=f"{type(exc).__name__}: {exc}")
        finally:
            if audio_path is not None:
                audio_path.unlink(missing_ok=True)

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

    def _wrap_to_width(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont,
        max_width: float,
    ) -> list[str]:
        words = text.split()
        if not words:
            return []
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if not current or self._text_width(draw, candidate, font) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    def _write_audio(self, plan: EngagementPlan, duration: float, path: Path) -> None:
        sample_rate = self.config.audio_sample_rate
        samples = [0.0] * max(1, int(duration * sample_rate))
        starts: dict[ScenePurpose, float] = {}
        ends: dict[ScenePurpose, float] = {}
        for scene in plan.pacing.scenes:
            starts.setdefault(scene.purpose, scene.start_s)
            ends[scene.purpose] = max(ends.get(scene.purpose, scene.end_s), scene.end_s)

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
        self._draw_text(
            draw,
            (self.width / 2, self.height * 0.40),
            "؟",
            self._font(560),
            "#14233C",
        )
        return image

    def _frame(
        self, plan: EngagementPlan, timestamp: float, duration: float
    ) -> Image.Image:
        image = self._background.copy()
        draw = ImageDraw.Draw(image)
        scene = self._active_scene(plan, timestamp)
        accent = _ACCENTS[scene.purpose]
        self._draw_header(draw, scene.purpose, accent, timestamp, duration)

        if scene.purpose is ScenePurpose.HOOK:
            self._draw_centered(draw, plan.hook.text, 84, self.height * 0.42, _TEXT)
            self._draw_centered(draw, "هل يمكنك حلها؟", 38, self.height * 0.56, _MUTED)
        elif scene.purpose is ScenePurpose.QUESTION:
            self._draw_centered(draw, plan.main_question, 62, self.height * 0.25, _TEXT)
            self._draw_options(draw, plan.silent_viewing.options, 0.38, accent)
            self._draw_centered(
                draw, "اختر الإجابة الصحيحة", 36, self.height * 0.68, accent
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
            self._draw_centered(draw, plan.main_question, 54, self.height * 0.24, _TEXT)
            self._draw_timer(draw, remaining, total, accent)
            if plan.thinking_time.prompt_text:
                self._draw_centered(
                    draw, plan.thinking_time.prompt_text, 38, self.height * 0.70, _MUTED
                )
        elif scene.purpose is ScenePurpose.HINT and plan.hint is not None:
            self._draw_centered(draw, "تلميح", 42, self.height * 0.22, accent)
            self._draw_centered(draw, plan.hint.text, 58, self.height * 0.40, _TEXT)
        elif scene.purpose is ScenePurpose.REVEAL:
            self._draw_centered(draw, "الإجابة الصحيحة", 42, self.height * 0.24, accent)
            self._draw_centered(
                draw, plan.reveal.answer, 150, self.height * 0.42, _TEXT
            )
            self._draw_centered(draw, plan.reveal.text, 38, self.height * 0.60, _MUTED)
        elif scene.purpose is ScenePurpose.EXPLANATION:
            self._draw_centered(draw, "لماذا؟", 44, self.height * 0.20, accent)
            self._draw_centered(
                draw, plan.explanation.text, 50, self.height * 0.40, _TEXT
            )
        elif (
            scene.purpose is ScenePurpose.EXTRA_PUZZLE and plan.extra_puzzle is not None
        ):
            extra = plan.extra_puzzle
            self._draw_centered(draw, "قبل أن تغادر…", 44, self.height * 0.18, accent)
            self._draw_centered(draw, extra.text, 52, self.height * 0.28, _TEXT)
            self._draw_options(draw, extra.options, 0.37, accent)
            self._draw_centered(draw, extra.prompt, 36, self.height * 0.68, _MUTED)
        elif scene.purpose is ScenePurpose.COMMENT:
            self._draw_centered(
                draw, plan.comment_prompt.text, 56, self.height * 0.40, _TEXT
            )
            self._draw_centered(
                draw, "ناقش طريقتك في الحل", 36, self.height * 0.54, accent
            )
        elif scene.purpose is ScenePurpose.SHARE:
            self._draw_centered(
                draw, plan.share_trigger.text, 52, self.height * 0.40, _TEXT
            )
            self._draw_centered(
                draw, "من أول شخص ستختبره؟", 36, self.height * 0.54, accent
            )

        return image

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
        pill_top = self.height * 0.145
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
        bar_left = self.width * 0.10
        bar_width = self.width * 0.80
        bar_top = self.height * 0.73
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

    def _draw_centered(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        font_size: int,
        center_y: float,
        fill: str,
    ) -> None:
        font = self._font(font_size)
        lines = self._wrap_to_width(draw, text, font, self.width * 0.86)
        if not lines:
            return
        line_height = int(font.size * 1.6)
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
    ) -> None:
        if not options:
            return
        font = self._font(46)
        spacing = self.height * 0.085
        box_height = max(28, int(78 * self._scale))
        for index, option in enumerate(options[:4]):
            center_y = self.height * start_y + index * spacing
            text = option
            bbox = self._text_bbox(draw, text, font)
            box_width = max(
                self.width * 0.42,
                bbox[2] - bbox[0] + max(24, int(90 * self._scale)),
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
            self._draw_text(
                draw,
                (self.width / 2, center_y),
                text,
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
        center = (self.width / 2, self.height * 0.43)
        radius = min(self.width, self.height) * 0.17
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
            (center[0], center[1] + radius + self.height * 0.035),
            "ثانية",
            self._font(38),
            _MUTED,
        )
        bar_width = self.width * 0.60
        left = (self.width - bar_width) / 2
        top = self.height * 0.64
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
