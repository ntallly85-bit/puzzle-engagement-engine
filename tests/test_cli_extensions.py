from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta

from engagement_engine.cli import main
from engagement_engine.integrations.ffmpeg import FfmpegVideoEngine
from engagement_engine.samples import SAMPLE_PUZZLE
from engagement_engine.verification import StructuralPuzzleVerifier


def _plan_file(tmp_path, plan):
    path = tmp_path / "plan.json"
    path.write_text(
        json.dumps(plan.model_dump(mode="json"), ensure_ascii=False), encoding="utf-8"
    )
    return path


def _tts_command(tmp_path):
    script = tmp_path / "tts.py"
    script.write_text(
        "import sys, wave\n"
        "open(sys.argv[2], 'wb').write(open(sys.argv[1], 'rb').read())\n"
        "with wave.open(sys.argv[2], 'wb') as w:\n"
        "    w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)\n"
        "    w.writeframes(b'\\x01\\x00' * 500)\n",
        encoding="utf-8",
    )
    return f"{sys.executable} {script} {{text_file}} {{output}}"


def test_voice_and_audit_commands(tmp_path, plan):
    plan_path = _plan_file(tmp_path, plan)
    assert (
        main(
            [
                "voice",
                "--plan",
                str(plan_path),
                "--out",
                str(tmp_path / "voice.wav"),
                "--provider",
                "command",
            ]
        )
        == 2
    )
    assert (
        main(
            [
                "voice",
                "--plan",
                str(plan_path),
                "--out",
                str(tmp_path / "voice.wav"),
                "--tts-command",
                _tts_command(tmp_path),
            ]
        )
        == 0
    )
    assert (tmp_path / "voice.wav").exists()

    renderer = FfmpegVideoEngine(
        tmp_path / "renders", width=360, height=640, fps=15, max_duration_s=1.2
    )
    rendered = renderer.render(plan)
    assert rendered.rendered
    assert main(
        [
            "audit",
            "--video",
            rendered.output_path,
            "--plan",
            str(plan_path),
            "--out",
            str(tmp_path / "audit.json"),
        ]
    ) in {0, 1}
    assert (tmp_path / "audit.json").exists()


def test_publish_and_schedule_commands(tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 2048)
    common = [
        "--platform",
        "youtube",
        "--video",
        str(video),
        "--title",
        "اختبار",
        "--hashtag",
        "#لغز",
        "--data-dir",
        str(tmp_path / "data"),
        "--dry-run",
    ]
    assert main(["publish", *common]) == 0
    assert (tmp_path / "data" / "publishing" / "receipts.jsonl").exists()

    add_common = [item for item in common if item != "--dry-run"]
    run_at = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    assert main(["schedule", "add", *add_common, "--run-at", run_at]) == 0
    assert main(["schedule", "list", "--data-dir", str(tmp_path / "data")]) == 0
    assert (
        main(
            [
                "schedule",
                "run",
                "--data-dir",
                str(tmp_path / "data"),
                "--dry-run",
                "--now",
                (datetime.now(UTC) + timedelta(hours=2)).isoformat(),
            ]
        )
        == 0
    )
    queue = json.loads((tmp_path / "data" / "scheduling" / "queue.json").read_text())
    post_id = queue["posts"][0]["post_id"]
    assert (
        main(
            [
                "schedule",
                "cancel",
                "--data-dir",
                str(tmp_path / "data"),
                "--post-id",
                post_id,
            ]
        )
        == 1
    )


def test_learn_csv_sync_and_errors(tmp_path):
    csv_path = tmp_path / "records.csv"
    csv_path.write_text(
        "video_id,channel_id,puzzle_type,hook_style,thinking_time_s,views,source,measured_at\n"
        "c1,ch1,logic,zoom,4,10,csv,2026-01-01T00:00:00Z\n",
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    assert (
        main(
            [
                "learn",
                "sync",
                "--channel",
                "ch1",
                "--source",
                "csv",
                "--csv",
                str(csv_path),
                "--data-dir",
                str(data_dir),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "learn",
                "sync",
                "--channel",
                "ch1",
                "--source",
                "csv",
                "--data-dir",
                str(data_dir),
            ]
        )
        == 2
    )
    assert (
        main(
            [
                "learn",
                "sync",
                "--channel",
                "ch1",
                "--source",
                "youtube",
                "--data-dir",
                str(data_dir),
            ]
        )
        == 2
    )


def test_remote_command(live_http_server, tmp_path):
    puzzle = SAMPLE_PUZZLE.model_dump(mode="json")
    verification = (
        StructuralPuzzleVerifier().verify(SAMPLE_PUZZLE).model_dump(mode="json")
    )
    routes = live_http_server.routes
    routes[("GET", "/v1/puzzles/odd-001")] = (200, {}, {"puzzle": puzzle})
    routes[("POST", "/v1/puzzles/odd-001/verify")] = (
        200,
        {},
        {"verification": verification},
    )
    routes[("POST", "/v1/hooks")] = (200, {}, {"hooks": [{"text": "أي رقم مختلف؟"}]})
    routes[("POST", "/v1/story/beats")] = (200, {}, {"beats": ["beat"]})
    routes[("POST", "/v1/motion/cues")] = (200, {}, {"cues": ["spark"]})
    routes[("POST", "/v1/consistency/check")] = (
        200,
        {},
        {"report": {"passed": True, "issues": []}},
    )
    routes[("POST", "/v1/metadata")] = (
        200,
        {},
        {"metadata": {"title": "عنوان", "description": "وصف"}},
    )
    routes[("POST", "/v1/qa/audit")] = (
        200,
        {},
        {"report": {"passed": True, "issues": []}},
    )
    routes[("POST", "/v1/videos/render")] = (
        200,
        {},
        {"render": {"rendered": True, "output_path": "remote.mp4"}},
    )
    out = tmp_path / "remote.json"
    assert (
        main(
            [
                "remote",
                "--studio-url",
                live_http_server.base_url,
                "--token",
                "token",
                "--puzzle-id",
                "odd-001",
                "--data-dir",
                str(tmp_path / "data"),
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert out.exists()


def test_demo_tts_without_video_is_rejected(tmp_path):
    assert (
        main(
            [
                "demo",
                "--data-dir",
                str(tmp_path / "data"),
                "--out-dir",
                str(tmp_path / "out"),
                "--tts-command",
                _tts_command(tmp_path),
            ]
        )
        == 2
    )


def test_demo_visual_audit_without_video_is_rejected(tmp_path):
    assert (
        main(
            [
                "demo",
                "--data-dir",
                str(tmp_path / "data"),
                "--out-dir",
                str(tmp_path / "out"),
                "--visual-audit",
            ]
        )
        == 2
    )
