"""Voiceover synthesis, timing and mixing for the rendered video.

Providers are deliberately pluggable. ``EdgeTTSProvider`` is the default online
provider when the optional ``tts`` extra is installed; ``CommandTTSProvider``
wraps any local engine (espeak-ng, Piper, a licensed voice service) without
changing the renderer contract.
"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import imageio_ffmpeg

from .errors import EngagementEngineError, MediaValidationError
from .integrations.ffmpeg import FfmpegVideoEngine
from .models import EngagementPlan, RenderResult, ScenePurpose, StrictModel


class VoiceoverError(EngagementEngineError):
    """A voiceover provider or mix operation failed."""


class VoiceSegment(StrictModel):
    purpose: str
    text: str
    start_s: float
    end_s: float


class VoiceoverProvider(Protocol):
    def synthesize(
        self,
        text: str,
        output_path: str | Path,
        *,
        voice: str | None = None,
        rate: str = "+0%",
    ) -> Path: ...


def build_voiceover_script(plan: EngagementPlan) -> list[VoiceSegment]:
    """Build an Arabic narration script aligned to plan scenes.

    The extra puzzle's answer is never included: the script ends with the
    question and the comments prompt, preserving the open loop.
    """
    by_scene: dict[ScenePurpose, list[float]] = {}
    for scene in plan.pacing.scenes:
        by_scene.setdefault(scene.purpose, []).append(scene.start_s)
    texts: list[tuple[ScenePurpose, str]] = [
        (ScenePurpose.HOOK, plan.hook.text),
        (
            ScenePurpose.QUESTION,
            " ".join(
                [
                    plan.main_question,
                    *[
                        f"الخيار {index + 1}: {value}"
                        for index, value in enumerate(plan.silent_viewing.options)
                    ],
                ]
            ),
        ),
    ]
    if plan.hint is not None:
        texts.append((ScenePurpose.HINT, plan.hint.text))
    texts.append((ScenePurpose.REVEAL, f"الإجابة الصحيحة: {plan.reveal.answer}"))
    texts.append((ScenePurpose.EXPLANATION, plan.explanation.text))
    if plan.extra_puzzle is not None:
        texts.append((ScenePurpose.EXTRA_PUZZLE, plan.extra_puzzle.text))
    texts.append((ScenePurpose.COMMENT, plan.comment_prompt.text))
    texts.append((ScenePurpose.SHARE, plan.share_trigger.text))

    segments: list[VoiceSegment] = []
    for purpose, text in texts:
        starts = by_scene.get(purpose)
        if not starts or not text.strip():
            continue
        start = min(starts)
        end = start + max(0.5, min(8.0, len(text) / 13.0))
        segments.append(
            VoiceSegment(
                purpose=purpose.value,
                text=text.strip(),
                start_s=round(start, 2),
                end_s=round(end, 2),
            )
        )
    return segments


class EdgeTTSProvider:
    """Microsoft Edge neural TTS through the optional ``edge-tts`` package."""

    def __init__(self, *, default_voice: str = "ar-EG-SalmaNeural") -> None:
        self.default_voice = default_voice

    def synthesize(
        self,
        text: str,
        output_path: str | Path,
        *,
        voice: str | None = None,
        rate: str = "+0%",
    ) -> Path:
        try:
            import edge_tts
        except ImportError as exc:  # pragma: no cover - optional extra
            raise VoiceoverError(
                "Edge TTS is not installed; run `uv sync --extra tts` or use a command provider"
            ) from exc
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        mp3 = target.with_suffix(".mp3")

        async def _save() -> None:
            communicate = edge_tts.Communicate(
                text, voice or self.default_voice, rate=rate
            )
            await communicate.save(str(mp3))

        try:
            asyncio.run(_save())
        except Exception as exc:  # pragma: no cover - requires network
            raise VoiceoverError(f"Edge TTS failed: {exc}") from exc
        return ensure_wav(mp3, target)


class CommandTTSProvider:
    """Wrap a local TTS executable using named placeholders."""

    def __init__(
        self,
        command: list[str] | tuple[str, ...],
        *,
        timeout_s: float = 60.0,
        voice: str | None = None,
    ) -> None:
        if not command:
            raise VoiceoverError("TTS command may not be empty")
        self.command = list(command)
        self.timeout_s = timeout_s
        self.default_voice = voice

    def synthesize(
        self,
        text: str,
        output_path: str | Path,
        *,
        voice: str | None = None,
        rate: str = "+0%",
    ) -> Path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="engagement-tts-") as directory:
            text_file = Path(directory) / "text.txt"
            text_file.write_text(text, encoding="utf-8")
            raw = Path(directory) / "speech.wav"
            values = {
                "text_file": str(text_file),
                "output": str(raw),
                "voice": voice or self.default_voice or "",
                "rate": rate,
            }
            command = [part.format(**values) for part in self.command]
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_s,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise VoiceoverError(f"TTS command failed: {exc}") from exc
            if result.returncode != 0 or not raw.exists() or raw.stat().st_size == 0:
                raise VoiceoverError(
                    f"TTS command failed ({result.returncode}): {result.stderr[-500:]}"
                )
            return ensure_wav(raw, target)


def _ffmpeg() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def ensure_wav(source: str | Path, target: str | Path) -> Path:
    """Transcode any provider output to mono 44.1 kHz PCM WAV."""
    source_path = Path(source)
    target_path = Path(target)
    if not source_path.exists() or source_path.stat().st_size == 0:
        raise VoiceoverError(f"voiceover output missing or empty: {source_path}")
    target_path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            _ffmpeg(),
            "-y",
            "-v",
            "error",
            "-i",
            str(source_path),
            "-ac",
            "1",
            "-ar",
            "44100",
            "-c:a",
            "pcm_s16le",
            str(target_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 or not target_path.exists():
        raise VoiceoverError(f"cannot convert voiceover to WAV: {result.stderr[-500:]}")
    return target_path


@dataclass(frozen=True)
class VoiceoverTrack:
    path: Path
    segments: list[VoiceSegment]
    duration_s: float


class VoiceoverRenderer:
    def __init__(
        self,
        provider: VoiceoverProvider,
        *,
        voice: str | None = None,
        rate: str = "+0%",
        sample_rate: int = 44100,
    ) -> None:
        self.provider = provider
        self.voice = voice
        self.rate = rate
        self.sample_rate = sample_rate

    def render(
        self,
        plan: EngagementPlan,
        output_path: str | Path,
        *,
        duration_s: float | None = None,
    ) -> VoiceoverTrack:
        duration = duration_s or plan.pacing.duration_s
        segments = build_voiceover_script(plan)
        if not segments:
            raise VoiceoverError("plan has no narratable segments")
        samples = [0.0] * max(1, int(duration * self.sample_rate))
        with tempfile.TemporaryDirectory(prefix="engagement-voice-") as directory:
            root = Path(directory)
            for index, segment in enumerate(segments):
                generated = self.provider.synthesize(
                    segment.text,
                    root / f"segment-{index}.wav",
                    voice=self.voice,
                    rate=self.rate,
                )
                wav = ensure_wav(generated, root / f"segment-{index}-44.wav")
                with wave.open(str(wav), "rb") as handle:
                    if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
                        raise VoiceoverError("voiceover must be mono 16-bit PCM")
                    frames = array("h")
                    frames.frombytes(handle.readframes(handle.getnframes()))
                start = int(segment.start_s * self.sample_rate)
                for offset, value in enumerate(frames):
                    position = start + offset
                    if 0 <= position < len(samples):
                        samples[position] += value / 32768.0
        peak = max((abs(value) for value in samples), default=0.0)
        gain = min(1.0, 0.92 / peak) if peak > 0 else 1.0
        pcm = array(
            "h",
            (int(max(-1.0, min(1.0, value * gain)) * 32767) for value in samples),
        )
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(target), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(self.sample_rate)
            handle.writeframes(pcm.tobytes())
        return VoiceoverTrack(path=target, segments=segments, duration_s=duration)


def mix_wav_files(
    first: str | Path,
    second: str | Path,
    output: str | Path,
    *,
    sample_rate: int = 44100,
    first_gain: float = 1.0,
    second_gain: float = 0.85,
) -> Path:
    """Mix two PCM WAV files with clipping protection."""
    buffers: list[array[int]] = []
    for source in (first, second):
        with wave.open(str(source), "rb") as handle:
            if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
                raise VoiceoverError("mixing requires mono 16-bit WAV files")
            if handle.getframerate() != sample_rate:
                raise VoiceoverError("mixing requires 44.1 kHz WAV files")
            data = array("h")
            data.frombytes(handle.readframes(handle.getnframes()))
            buffers.append(data)
    size = max(len(data) for data in buffers)
    mixed = array("h", [0]) * size
    for data, gain in zip(buffers, (first_gain, second_gain), strict=True):
        for index, value in enumerate(data):
            mixed[index] = max(
                -32768,
                min(32767, mixed[index] + int(value * gain)),
            )
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(mixed.tobytes())
    return target


class VoiceoverVideoEngine:
    """FfmpegVideoEngine wrapper that synthesizes and mixes narration."""

    def __init__(
        self,
        output_dir: str | Path,
        provider: VoiceoverProvider,
        *,
        voice: str | None = None,
        rate: str = "+0%",
        **renderer_kwargs: Any,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.provider = provider
        self.voice = voice
        self.rate = rate
        self.renderer_kwargs = renderer_kwargs
        self._renderer = FfmpegVideoEngine(self.output_dir, **renderer_kwargs)

    def render(self, plan: EngagementPlan) -> RenderResult:
        duration = plan.pacing.duration_s
        max_duration = self.renderer_kwargs.get("max_duration_s")
        if max_duration is not None:
            duration = min(duration, float(max_duration))
        try:
            with tempfile.TemporaryDirectory(
                prefix="engagement-voice-video-"
            ) as directory:
                root = Path(directory)
                cues = root / "cues.wav"
                self._renderer.write_cue_audio(plan, duration, cues)
                narration = VoiceoverRenderer(
                    self.provider, voice=self.voice, rate=self.rate
                ).render(plan, root / "voice.wav", duration_s=duration)
                mixed = mix_wav_files(cues, narration.path, root / "mixed.wav")
                kwargs = {**self.renderer_kwargs, "audio_path": mixed}
                return FfmpegVideoEngine(self.output_dir, **kwargs).render(plan)
        except (VoiceoverError, MediaValidationError, OSError) as exc:
            return RenderResult(rendered=False, message=f"voiceover failed: {exc}")
