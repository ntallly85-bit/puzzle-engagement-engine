from __future__ import annotations

import json
from datetime import UTC, datetime

from engagement_engine.cli import main
from engagement_engine.models import EngagementPlan, PerformanceRecord
from engagement_engine.samples import SAMPLE_PUZZLE


def _write(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_demo_command_runs(tmp_path):
    code = main(
        [
            "demo",
            "--data-dir",
            str(tmp_path / "data"),
            "--out-dir",
            str(tmp_path / "out"),
        ]
    )
    assert code == 0
    assert (tmp_path / "out" / "plan.json").exists()
    assert (tmp_path / "out" / "gate.json").exists()
    assert (tmp_path / "out" / "production.json").exists()


def test_plan_check_and_repair_commands(tmp_path):
    brief = tmp_path / "brief.json"
    plan_path = tmp_path / "plan.json"
    repaired_path = tmp_path / "repaired.json"
    _write(brief, SAMPLE_PUZZLE.model_dump(mode="json"))

    assert (
        main(
            [
                "plan",
                "--brief",
                str(brief),
                "--out",
                str(plan_path),
                "--data-dir",
                str(tmp_path / "data"),
            ]
        )
        == 0
    )
    assert main(["check", "--plan", str(plan_path)]) == 0

    plan = EngagementPlan.model_validate(_read(plan_path))
    plan.share_trigger.at_s = 0.0
    _write(plan_path, plan.model_dump(mode="json"))
    assert main(["check", "--plan", str(plan_path)]) == 1
    assert main(["repair", "--plan", str(plan_path), "--out", str(repaired_path)]) == 0
    assert main(["check", "--plan", str(repaired_path)]) == 0


def test_learn_commands(tmp_path):
    data_dir = tmp_path / "data"
    records = []
    for index in range(3):
        records.append(
            PerformanceRecord(
                video_id=f"a{index}",
                channel_id="ch",
                puzzle_type="odd_one_out",
                hook_style="A",
                thinking_time_s=3.5,
                views=1000,
                retention_rate=0.8,
                completion_rate=0.6,
                comments=10,
                shares=5,
                likes=100,
                source="test",
                measured_at=datetime(2026, 1, 1, tzinfo=UTC),
            ).model_dump(mode="json")
        )
    for index in range(3):
        records.append(
            PerformanceRecord(
                video_id=f"b{index}",
                channel_id="ch",
                puzzle_type="odd_one_out",
                hook_style="B",
                thinking_time_s=3.5,
                views=1000,
                retention_rate=0.4,
                completion_rate=0.4,
                comments=5,
                shares=2,
                likes=40,
                source="test",
                measured_at=datetime(2026, 1, 1, tzinfo=UTC),
            ).model_dump(mode="json")
        )
    record_path = tmp_path / "records.json"
    _write(record_path, records)

    assert (
        main(
            ["learn", "add", "--record", str(record_path), "--data-dir", str(data_dir)]
        )
        == 0
    )
    assert (
        main(
            [
                "learn",
                "report",
                "--channel",
                "ch",
                "--data-dir",
                str(data_dir),
                "--out",
                str(tmp_path / "report.json"),
            ]
        )
        == 0
    )
    assert _read(tmp_path / "report.json")["total_records"] == 6

    suggestions_path = tmp_path / "suggestions.json"
    assert (
        main(
            [
                "learn",
                "suggest",
                "--channel",
                "ch",
                "--data-dir",
                str(data_dir),
                "--out",
                str(suggestions_path),
            ]
        )
        == 0
    )
    suggestions = _read(suggestions_path)
    assert suggestions
    assert (
        main(
            [
                "learn",
                "commit",
                "--channel",
                "ch",
                "--suggestion-ids",
                suggestions[0]["suggestion_id"],
                "--note",
                "تجربة",
                "--data-dir",
                str(data_dir),
            ]
        )
        == 0
    )
    assert (data_dir / "strategy" / "ch.json").exists()


def test_invalid_json_returns_error_code(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert main(["check", "--plan", str(bad)]) == 2
