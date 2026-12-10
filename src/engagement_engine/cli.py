"""Command line interface for planning, checking, repairing and learning."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import EngagementConfig
from .engine import build_local_engine
from .errors import EngagementEngineError
from .gates import EngagementQualityGate
from .integrations.defaults import JsonAnalyticsEngine, TemplateHookIntelligence
from .learning import PerformanceLearning
from .memory import LocalChannelMemory
from .models import (
    EngagementPlan,
    GateStatus,
    PerformanceRecord,
    PlannerOptions,
    ProductionStatus,
    PuzzleBrief,
    QualityGateReport,
)
from .planner import EngagementPlanner
from .repair import repair_plan
from .samples import SAMPLE_PUZZLE


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="engagement",
        description="Puzzle engagement engine: plan, gate, repair and learn.",
    )
    parser.add_argument("--config", help="path to an EngagementConfig JSON file")
    subparsers = parser.add_subparsers(dest="command", required=True)

    plan = subparsers.add_parser(
        "plan", help="build an engagement plan from a puzzle brief"
    )
    plan.add_argument("--brief", required=True, help="puzzle brief JSON file")
    plan.add_argument("--out", required=True, help="output plan JSON file")
    plan.add_argument("--data-dir", default="data", help="channel memory directory")
    plan.add_argument("--no-extra-puzzle", action="store_true")
    plan.add_argument("--no-debate", action="store_true")
    plan.add_argument("--voiceover", action="store_true")
    plan.add_argument("--thinking-time", type=float)
    plan.add_argument("--share-variant")
    plan.set_defaults(func=_cmd_plan)

    check = subparsers.add_parser("check", help="run the engagement quality gate")
    check.add_argument("--plan", required=True)
    check.add_argument("--out", help="write the gate report as JSON")
    check.set_defaults(func=_cmd_check)

    repair = subparsers.add_parser(
        "repair", help="apply mechanical repairs and re-gate"
    )
    repair.add_argument("--plan", required=True)
    repair.add_argument("--out", required=True)
    repair.add_argument("--report-out")
    repair.set_defaults(func=_cmd_repair)

    demo = subparsers.add_parser(
        "demo", help="run the full local pipeline on a sample puzzle"
    )
    demo.add_argument("--data-dir", default="data")
    demo.add_argument("--out-dir", default="out")
    demo.add_argument(
        "--video",
        action="store_true",
        help="render a real MP4 with the optional FFmpeg adapter",
    )
    demo.set_defaults(func=_cmd_demo)

    learn = subparsers.add_parser(
        "learn", help="ingest analytics and manage strategy versions"
    )
    learn_sub = learn.add_subparsers(dest="learn_command", required=True)

    add = learn_sub.add_parser("add", help="add one performance record or a JSON list")
    add.add_argument("--record", required=True)
    add.add_argument("--data-dir", default="data")
    add.set_defaults(func=_cmd_learn_add)

    report = learn_sub.add_parser("report", help="build a learning report")
    report.add_argument("--channel", required=True)
    report.add_argument("--data-dir", default="data")
    report.add_argument("--out")
    report.set_defaults(func=_cmd_learn_report)

    suggest = learn_sub.add_parser("suggest", help="derive evidence-based suggestions")
    suggest.add_argument("--channel", required=True)
    suggest.add_argument("--data-dir", default="data")
    suggest.add_argument("--out")
    suggest.set_defaults(func=_cmd_learn_suggest)

    commit = learn_sub.add_parser(
        "commit", help="commit suggestions as a new strategy version"
    )
    commit.add_argument("--channel", required=True)
    commit.add_argument("--suggestion-ids", required=True, help="comma-separated ids")
    commit.add_argument("--note", default="")
    commit.add_argument("--actor", default="human")
    commit.add_argument("--data-dir", default="data")
    commit.set_defaults(func=_cmd_learn_commit)

    sync = learn_sub.add_parser("sync", help="pull records from the analytics adapter")
    sync.add_argument("--channel", required=True)
    sync.add_argument("--data-dir", default="data")
    sync.add_argument("--since", help="ISO timestamp")
    sync.set_defaults(func=_cmd_learn_sync)

    args = parser.parse_args(argv)
    config = _load_config(args.config)
    try:
        return int(args.func(args, config))
    except EngagementEngineError as exc:
        print(f"error: {exc}")
        return 2


def _cmd_plan(args: argparse.Namespace, config: EngagementConfig) -> int:
    brief = PuzzleBrief.model_validate(_load_json(args.brief))
    options = PlannerOptions(
        include_extra_puzzle=False if args.no_extra_puzzle else None,
        include_debate=False if args.no_debate else None,
        thinking_time_override=args.thinking_time,
        share_variant_id=args.share_variant,
        voiceover=args.voiceover,
    )
    planner = EngagementPlanner(
        config=config,
        memory=LocalChannelMemory(args.data_dir),
        hook_engine=TemplateHookIntelligence(),
    )
    plan = planner.plan(brief, options)
    _write_json(args.out, plan.model_dump(mode="json"))
    print(f"plan written: {args.out}")
    warnings = plan.metadata.get("warnings") or []
    if warnings:
        print("warnings: " + ", ".join(str(item) for item in warnings))
    return 0


def _cmd_check(args: argparse.Namespace, config: EngagementConfig) -> int:
    plan = EngagementPlan.model_validate(_load_json(args.plan))
    report = EngagementQualityGate(config).evaluate(plan)
    if args.out:
        _write_json(args.out, report.model_dump(mode="json"))
    _print_gate(report)
    return 0 if report.passed else 1


def _cmd_repair(args: argparse.Namespace, config: EngagementConfig) -> int:
    plan = EngagementPlan.model_validate(_load_json(args.plan))
    repaired, actions = repair_plan(plan, config)
    report = EngagementQualityGate(config).evaluate(repaired)
    _write_json(args.out, repaired.model_dump(mode="json"))
    if args.report_out:
        _write_json(args.report_out, report.model_dump(mode="json"))
    print(f"repaired plan written: {args.out}")
    for action in actions:
        print(f"- {action.code}: {action.description}")
    _print_gate(report)
    return 0 if report.passed else 1


def _cmd_demo(args: argparse.Namespace, config: EngagementConfig) -> int:
    engine = build_local_engine(
        args.data_dir,
        [SAMPLE_PUZZLE],
        output_dir=args.out_dir,
        config=config,
        render_video=args.video,
    )
    result = engine.produce(SAMPLE_PUZZLE.puzzle_id)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / "plan.json", result.plan.model_dump(mode="json"))
    _write_json(out_dir / "gate.json", result.gate.model_dump(mode="json"))
    _write_json(out_dir / "production.json", result.model_dump(mode="json"))
    print(f"status: {result.status.value}")
    if result.render and result.render.output_path:
        print(f"render: {result.render.output_path}")
        artifacts = result.render.artifacts
        if artifacts.get("duration_s"):
            print(
                "media: "
                f"{artifacts.get('width')}x{artifacts.get('height')}, "
                f"{artifacts.get('fps')} fps, "
                f"{artifacts.get('duration_s')}s, "
                f"{artifacts.get('video_codec')}/{artifacts.get('audio_codec')}"
            )
    elif result.render and not result.render.rendered:
        print(f"render error: {result.render.message}")
    if result.metadata:
        print(f"title: {result.metadata.title}")
    _print_gate(result.gate)
    return 0 if result.status is ProductionStatus.APPROVED else 1


def _cmd_learn_add(args: argparse.Namespace, config: EngagementConfig) -> int:
    payload = _load_json(args.record)
    learning = PerformanceLearning(args.data_dir, config)
    if isinstance(payload, list):
        records = [PerformanceRecord.model_validate(item) for item in payload]
        learning.add_records(records)
        print(f"added {len(records)} records")
    else:
        learning.add_record(PerformanceRecord.model_validate(payload))
        print("added 1 record")
    return 0


def _cmd_learn_report(args: argparse.Namespace, config: EngagementConfig) -> int:
    learning = PerformanceLearning(args.data_dir, config)
    report = learning.report(args.channel)
    payload = report.model_dump(mode="json")
    if args.out:
        _write_json(args.out, payload)
        print(f"report written: {args.out}")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _cmd_learn_suggest(args: argparse.Namespace, config: EngagementConfig) -> int:
    learning = PerformanceLearning(args.data_dir, config)
    suggestions = learning.suggestions(args.channel)
    payload = [item.model_dump(mode="json") for item in suggestions]
    if args.out:
        _write_json(args.out, payload)
        print(f"suggestions written: {args.out}")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not suggestions:
        print("no suggestions: real analytics are insufficient or show no lift")
    return 0


def _cmd_learn_commit(args: argparse.Namespace, config: EngagementConfig) -> int:
    learning = PerformanceLearning(args.data_dir, config)
    available = {
        item.suggestion_id: item for item in learning.suggestions(args.channel)
    }
    requested = [
        item.strip() for item in args.suggestion_ids.split(",") if item.strip()
    ]
    missing = [item for item in requested if item not in available]
    if missing:
        print(f"error: unknown suggestion ids: {', '.join(missing)}")
        return 2
    version = learning.commit_strategy(
        args.channel,
        [available[item] for item in requested],
        note=args.note,
        actor=args.actor,
    )
    print(json.dumps(version.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0


def _cmd_learn_sync(args: argparse.Namespace, config: EngagementConfig) -> int:
    since = None
    if args.since:
        since = datetime.fromisoformat(args.since)
        if since.tzinfo is None:
            since = since.replace(tzinfo=UTC)
    learning = PerformanceLearning(args.data_dir, config)
    added = learning.sync_from_analytics(
        JsonAnalyticsEngine(args.data_dir), args.channel, since
    )
    print(f"synced {added} records")
    return 0


def _load_config(path: str | None) -> EngagementConfig:
    if not path:
        return EngagementConfig()
    return EngagementConfig.model_validate(_load_json(path))


def _load_json(path: str | Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EngagementEngineError(f"cannot read JSON from {path}: {exc}") from exc


def _write_json(path: str | Path, payload: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )


def _print_gate(report: QualityGateReport) -> None:
    print(f"gate: {'PASS' if report.passed else 'FAIL'}  score={report.score:.3f}")
    for check in report.checks:
        mark = {
            GateStatus.PASS: "PASS",
            GateStatus.WARN: "WARN",
            GateStatus.FAIL: "FAIL",
        }[check.status]
        print(f"  [{mark}] {check.check_id}: {check.detail}")
    if report.blocking_failures:
        print("blocking: " + ", ".join(report.blocking_failures))


if __name__ == "__main__":
    raise SystemExit(main())
