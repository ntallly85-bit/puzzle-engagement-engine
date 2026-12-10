from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from engagement_engine.engine import build_local_engine
from engagement_engine.samples import SAMPLE_PUZZLE


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="media validation requires ffmpeg and ffprobe",
)
def test_production_renderer_outputs_valid_vertical_mp4(tmp_path):
    engine = build_local_engine(
        tmp_path / "data", [SAMPLE_PUZZLE], output_dir=tmp_path / "renders"
    )
    result = engine.produce(SAMPLE_PUZZLE.puzzle_id)

    assert result.status.value == "approved"
    assert result.render is not None and result.render.rendered
    assert result.render.output_path is not None
    output = tmp_path / "renders" / f"{result.plan.plan_id}.mp4"
    assert Path(result.render.output_path) == output
    assert output.stat().st_size > 10_000

    probe_path = tmp_path / "renders" / f"{result.plan.plan_id}.ffprobe.json"
    probe = json.loads(probe_path.read_text(encoding="utf-8"))
    streams = probe["streams"]
    video = next(stream for stream in streams if stream["codec_type"] == "video")
    audio = next(stream for stream in streams if stream["codec_type"] == "audio")
    assert (video["width"], video["height"]) == (1080, 1920)
    assert video["r_frame_rate"] == "30/1"
    assert float(video["duration"]) > 20
    assert audio["codec_type"] == "audio"
