from __future__ import annotations

from datetime import UTC, datetime

import pytest

from engagement_engine.errors import (
    InvalidPerformanceRecordError,
    StrategyIdentityViolationError,
)
from engagement_engine.integrations.defaults import JsonAnalyticsEngine
from engagement_engine.learning import PerformanceLearning
from engagement_engine.models import (
    EndingType,
    PerformanceRecord,
    StrategySuggestion,
)


def _record(
    video_id: str,
    *,
    hook_style: str = "sudden_zoom",
    retention: float | None = 0.5,
    completion: float | None = 0.5,
    comments: int | None = 10,
    shares: int | None = 5,
    likes: int | None = 100,
    views: int = 1000,
    thinking: float = 3.5,
    puzzle_type: str = "odd_one_out",
    ending: EndingType = EndingType.SOLUTION_ONLY,
) -> PerformanceRecord:
    return PerformanceRecord(
        video_id=video_id,
        channel_id="ch",
        puzzle_type=puzzle_type,
        hook_style=hook_style,
        thinking_time_s=thinking,
        ending_type=ending,
        views=views,
        retention_rate=retention,
        avg_watch_time_s=12.0 if retention is not None else None,
        completion_rate=completion,
        comments=comments,
        shares=shares,
        likes=likes,
        source="test-analytics",
        measured_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_zero_views_is_rejected(tmp_path):
    learning = PerformanceLearning(tmp_path)
    with pytest.raises(InvalidPerformanceRecordError):
        learning.add_record(_record("v0", views=0))


def test_records_are_upserted_by_video_id(tmp_path):
    learning = PerformanceLearning(tmp_path)
    learning.add_record(_record("v1", retention=0.4))
    learning.add_record(_record("v1", retention=0.6))
    records = learning.records("ch")
    assert len(records) == 1
    assert records[0].retention_rate == 0.6


def test_empty_report_does_not_invent_numbers(tmp_path):
    learning = PerformanceLearning(tmp_path)
    report = learning.report("ch")
    assert report.total_records == 0
    assert report.total_views == 0
    assert report.overall["retention_rate"].value is None
    assert report.overall["retention_rate"].sample_size == 0
    assert report.notes


def test_report_computes_means_and_coverage(tmp_path):
    learning = PerformanceLearning(tmp_path)
    learning.add_records(
        [
            _record("v1", retention=0.4, completion=0.5),
            _record("v2", retention=0.6, completion=None),
        ]
    )
    report = learning.report("ch")
    assert report.total_records == 2
    assert report.overall["retention_rate"].value == pytest.approx(0.5)
    assert report.overall["retention_rate"].coverage == 1.0
    assert report.overall["completion_rate"].value == pytest.approx(0.5)
    assert report.overall["completion_rate"].sample_size == 1
    assert report.overall["completion_rate"].coverage == 0.5
    assert report.overall["engagement_rate"].value == pytest.approx(0.115)


def test_suggestions_require_enough_data(tmp_path):
    learning = PerformanceLearning(tmp_path)
    learning.add_records([_record("v1"), _record("v2")])
    assert learning.suggestions("ch") == []


def test_suggestions_use_only_measured_lift(tmp_path):
    learning = PerformanceLearning(tmp_path)
    records = [
        _record("a1", hook_style="A", retention=0.8),
        _record("a2", hook_style="A", retention=0.8),
        _record("a3", hook_style="A", retention=0.8),
        _record("b1", hook_style="B", retention=0.4),
        _record("b2", hook_style="B", retention=0.4),
        _record("b3", hook_style="B", retention=0.4),
    ]
    learning.add_records(records)
    suggestions = learning.suggestions("ch")
    assert suggestions
    top = suggestions[0]
    assert top.dimension == "hook_style"
    assert top.recommended_value == "A"
    assert top.baseline_value == pytest.approx(0.6)
    assert top.candidate_value == pytest.approx(0.8)
    assert top.relative_lift == pytest.approx(0.3333, abs=1e-3)
    assert top.sample_size == 3
    assert top.affects_channel_identity is False


def test_commit_strategy_is_append_only(tmp_path):
    learning = PerformanceLearning(tmp_path)
    learning.add_records(
        [
            _record("a1", hook_style="A", retention=0.8),
            _record("a2", hook_style="A", retention=0.8),
            _record("a3", hook_style="A", retention=0.8),
            _record("b1", hook_style="B", retention=0.4),
            _record("b2", hook_style="B", retention=0.4),
            _record("b3", hook_style="B", retention=0.4),
        ]
    )
    suggestions = learning.suggestions("ch")
    first = learning.commit_strategy("ch", suggestions, note="v1", actor="tester")
    second = learning.commit_strategy("ch", suggestions, note="v2", actor="tester")
    assert first.version == 1
    assert first.previous_version is None
    assert second.version == 2
    assert second.previous_version == 1
    assert len(learning.versions("ch")) == 2
    assert learning.current_version("ch").version == 2


def test_identity_changing_suggestion_is_rejected(tmp_path):
    learning = PerformanceLearning(tmp_path)
    suggestion = StrategySuggestion(
        suggestion_id="identity",
        dimension="brand",
        current_value="a",
        recommended_value="b",
        metric="retention_rate",
        baseline_value=0.5,
        candidate_value=0.6,
        relative_lift=0.2,
        sample_size=5,
        confidence="medium",
        rationale="test",
        affects_channel_identity=True,
    )
    with pytest.raises(StrategyIdentityViolationError):
        learning.commit_strategy("ch", [suggestion])


def test_sync_from_analytics(tmp_path):
    writer = PerformanceLearning(tmp_path)
    writer.add_records([_record("v1"), _record("v2")])
    reader = PerformanceLearning(tmp_path)
    added = reader.sync_from_analytics(JsonAnalyticsEngine(tmp_path), "ch")
    assert added == 2
    assert len(reader.records("ch")) == 2


def test_dimensions_cover_puzzle_type_hook_thinking_and_ending(tmp_path):
    learning = PerformanceLearning(tmp_path)
    learning.add_records([_record(f"v{i}") for i in range(3)])
    report = learning.report("ch")
    dimensions = {dimension.dimension for dimension in report.dimensions}
    assert {"puzzle_type", "hook_style", "thinking_time", "ending_type"} <= dimensions
    assert all(dimension.sufficient for dimension in report.dimensions)
