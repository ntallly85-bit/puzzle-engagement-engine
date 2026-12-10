from __future__ import annotations

import sys
import wave
from pathlib import Path

import pytest

from engagement_engine.integrations.ffmpeg import FfmpegVideoEngine
from engagement_engine.voice import (
    CommandTTSProvider,
    VoiceoverError,
    VoiceoverRenderer,
    VoiceoverVideoEngine,
    build_voiceover_script,
    ensure_wav,
    mix_wav_files,
)


def _tts_script(tmp_path: Path) -> list[str]:
    script = tmp_path / "fake_tts.py"
    script.write_text(
        "import sys, wave\n"
        "text = open(sys.argv[1], encoding='utf-8').read()\n"
        "with wave.open(sys.argv[2], 'wb') as w:\n"
        "    w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)\n"
        "    frames = b'\\x01\\x00' * max(100, min(2000, len(text) * 10))\n"
        "    w.writeframes(frames)\n",
        encoding="utf-8",
    )
    return [sys.executable, str(script), "{text_file}", "{output}"]


def test_voice_script_includes_structure_but_not_extra_answer(plan):
    segments = build_voiceover_script(plan)
    purposes = [segment.purpose for segment in segments]
    assert "hook" in purposes
    assert "question" in purposes
    assert "reveal" in purposes
    assert "extra_puzzle" in purposes
    assert "comment" in purposes
    assert "share" in purposes
    assert all(segment.text for segment in segments)
    assert all(segment.end_s > segment.start_s for segment in segments)


def test_command_provider_and_renderer(tmp_path, plan):
    provider = CommandTTSProvider(_tts_script(tmp_path))
    track = VoiceoverRenderer(provider).render(
        plan, tmp_path / "voice.wav", duration_s=3.0
    )
    assert track.path.exists()
    assert len(track.segments) >= 5
    with wave.open(str(track.path), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getframerate() == 44100
        assert handle.getnframes() > 0


def test_command_provider_failure(tmp_path):
    provider = CommandTTSProvider([sys.executable, "-c", "raise SystemExit(3)"])
    with pytest.raises(VoiceoverError, match="failed"):
        provider.synthesize("مرحبا", tmp_path / "out.wav")


def test_ensure_wav_and_mix(tmp_path, plan):
    provider = CommandTTSProvider(_tts_script(tmp_path))
    raw = provider.synthesize("نص", tmp_path / "raw.wav")
    with wave.open(str(raw), "rb") as handle:
        assert handle.getframerate() == 44100

    def tone(path: Path, frequency: int, duration: float = 0.2) -> None:
        import math
        import struct

        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(44100)
            frames = b"".join(
                struct.pack(
                    "<h", int(1000 * math.sin(2 * math.pi * frequency * i / 44100))
                )
                for i in range(int(44100 * duration))
            )
            handle.writeframes(frames)

    tone(tmp_path / "a.wav", 220)
    tone(tmp_path / "b.wav", 440)
    mixed = mix_wav_files(tmp_path / "a.wav", tmp_path / "b.wav", tmp_path / "mix.wav")
    assert mixed.exists()
    assert mixed.stat().st_size > 1000
    with pytest.raises(VoiceoverError, match="missing or empty"):
        ensure_wav(tmp_path / "missing.wav", tmp_path / "x.wav")


def test_voiceover_video_engine_renders_mp4(tmp_path, plan):
    provider = CommandTTSProvider(_tts_script(tmp_path))
    engine = VoiceoverVideoEngine(
        tmp_path / "renders",
        provider,
        width=360,
        height=640,
        fps=15,
        max_duration_s=1.5,
    )
    result = engine.render(plan)
    assert result.rendered is True, result.message
    assert result.output_path and Path(result.output_path).exists()
    assert result.artifacts["has_audio"] == "true"


def test_voiceover_video_engine_reports_failure(tmp_path, plan):
    class Broken:
        def synthesize(self, *args, **kwargs):
            raise VoiceoverError("no voice")

    engine = VoiceoverVideoEngine(
        tmp_path / "renders", Broken(), width=360, height=640, fps=15
    )
    result = engine.render(plan)
    assert result.rendered is False
    assert "voiceover failed" in result.message


def test_cue_audio_public_method(tmp_path, plan):
    engine = FfmpegVideoEngine(tmp_path / "renders", width=360, height=640, fps=15)
    path = engine.write_cue_audio(plan, 1.0, tmp_path / "cues.wav")
    assert path.exists()
    assert path.stat().st_size > 44
