"""Performance learning: real analytics in, evidence-based suggestions out."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from .config import EngagementConfig
from .errors import InvalidPerformanceRecordError, StrategyIdentityViolationError
from .models import (
    DimensionAnalysis,
    LearningReport,
    MetricSummary,
    PerformanceRecord,
    StrategySuggestion,
    StrategyVersion,
    utcnow,
)
from .storage import JsonFileStore, JsonlStore

_MEAN_METRICS = (
    "retention_rate",
    "avg_watch_time_s",
    "completion_rate",
    "hook_retention_3s",
    "rewatch_rate",
    "engagement_rate",
    "comment_share_rate",
)
_SUM_METRICS = ("comments", "shares", "replays", "likes")
_SUGGESTION_METRICS = (
    "retention_rate",
    "hook_retention_3s",
    "completion_rate",
    "engagement_rate",
)


class AnalyticsSource(Protocol):
    def fetch_records(
        self, channel_id: str, since: datetime | None = None
    ) -> list[PerformanceRecord]: ...


class PerformanceLearning:
    """Stores real analytics snapshots and derives conservative suggestions.

    Missing metrics are never imputed: they are excluded from the sample and
    reported through ``coverage``. Suggestions are produced only when both the
    candidate group and the channel baseline meet ``learning_min_sample``.
    """

    def __init__(
        self,
        data_dir: str | Path,
        config: EngagementConfig | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.config = config or EngagementConfig()
        self.record_store = JsonlStore(self.data_dir / "performance" / "records.jsonl")

    # --------------------------------------------------------------- ingest
    def add_record(self, record: PerformanceRecord) -> None:
        self._validate(record)
        self.record_store.upsert(record.model_dump(mode="json"), key="video_id")

    def add_records(self, records: list[PerformanceRecord]) -> int:
        added = 0
        for record in records:
            self.add_record(record)
            added += 1
        return added

    def sync_from_analytics(
        self,
        analytics: AnalyticsSource,
        channel_id: str,
        since: datetime | None = None,
    ) -> int:
        return self.add_records(analytics.fetch_records(channel_id, since))

    def records(self, channel_id: str | None = None) -> list[PerformanceRecord]:
        raw = self.record_store.read_all()
        records = [PerformanceRecord.model_validate(item) for item in raw]
        if channel_id is not None:
            records = [record for record in records if record.channel_id == channel_id]
        return records

    def _validate(self, record: PerformanceRecord) -> None:
        if record.views <= 0:
            raise InvalidPerformanceRecordError(
                f"video '{record.video_id}' has views={record.views}; "
                "rates cannot be derived from a video with no views"
            )
        if record.measured_at > utcnow() + timedelta(days=1):
            raise InvalidPerformanceRecordError(
                f"video '{record.video_id}' has a measurement timestamp in the future"
            )

    # --------------------------------------------------------------- report
    def report(self, channel_id: str) -> LearningReport:
        records = self.records(channel_id)
        total = len(records)
        notes: list[str] = []
        overall: dict[str, MetricSummary] = {}

        for metric in _MEAN_METRICS:
            overall[metric] = _mean_summary(metric, records, total)
        for metric in _SUM_METRICS:
            overall[metric] = _sum_summary(metric, records, total)

        dimensions: list[DimensionAnalysis] = []
        minimum = self.config.learning_min_sample
        dimensions.extend(
            _dimension(records, "puzzle_type", lambda r: r.puzzle_type, minimum)
        )
        dimensions.extend(
            _dimension(records, "hook_style", lambda r: r.hook_style, minimum)
        )
        dimensions.extend(
            _dimension(
                records,
                "thinking_time",
                lambda r: _thinking_bucket(r.thinking_time_s),
                minimum,
            )
        )
        dimensions.extend(
            _dimension(
                records,
                "ending_type",
                lambda r: str(r.ending_type.value),
                minimum,
            )
        )

        if total == 0:
            notes.append(
                "لا توجد بيانات أداء حقيقية لهذه القناة بعد؛ لم تُحسب أي أرقام."
            )
        elif total < self.config.learning_min_sample:
            notes.append(
                f"عدد الفيديوهات {total} أقل من الحد الأدنى "
                f"{self.config.learning_min_sample}؛ النتائج وصفية فقط."
            )
        insufficient = [d for d in dimensions if not d.sufficient]
        if insufficient:
            notes.append(
                f"{len(insufficient)} مجموعة بياناتها غير كافية ولم تُستخدم في الاقتراحات."
            )

        return LearningReport(
            channel_id=channel_id,
            total_records=total,
            total_views=sum(record.views for record in records),
            overall=overall,
            dimensions=dimensions,
            notes=notes,
        )

    # ----------------------------------------------------------- suggestions
    def suggestions(self, channel_id: str) -> list[StrategySuggestion]:
        report = self.report(channel_id)
        metric = next(
            (
                name
                for name in _SUGGESTION_METRICS
                if report.overall[name].sample_size >= self.config.learning_min_sample
                and (report.overall[name].value or 0) > 0
            ),
            None,
        )
        if metric is None:
            return []
        baseline = report.overall[metric].value
        assert baseline is not None
        baseline_sample = report.overall[metric].sample_size

        best_by_dimension: dict[str, StrategySuggestion] = {}
        for dimension in report.dimensions:
            if not dimension.sufficient:
                continue
            summary = dimension.metrics.get(metric)
            if summary is None or summary.value is None:
                continue
            if summary.sample_size < self.config.learning_min_sample:
                continue
            lift = (summary.value - baseline) / baseline
            if lift < self.config.learning_min_lift:
                continue
            candidate = StrategySuggestion(
                suggestion_id=_suggestion_id(
                    dimension.dimension, dimension.value, metric
                ),
                dimension=dimension.dimension,
                current_value="channel_average",
                recommended_value=dimension.value,
                metric=metric,
                baseline_value=round(baseline, 4),
                candidate_value=round(summary.value, 4),
                relative_lift=round(lift, 4),
                sample_size=summary.sample_size,
                confidence=_confidence(summary.sample_size),
                rationale=(
                    f"في بُعد {dimension.dimension}، القيمة '{dimension.value}' "
                    f"حققت {metric}={summary.value:.3f} مقابل متوسط القناة "
                    f"{baseline:.3f} على {summary.sample_size} فيديو "
                    f"(العينة الأساسية {baseline_sample})."
                ),
            )
            current_best = best_by_dimension.get(dimension.dimension)
            if (
                current_best is None
                or candidate.relative_lift > current_best.relative_lift
            ):
                best_by_dimension[dimension.dimension] = candidate

        return sorted(
            best_by_dimension.values(),
            key=lambda item: item.relative_lift,
            reverse=True,
        )

    # ------------------------------------------------------------ strategies
    def versions(self, channel_id: str) -> list[StrategyVersion]:
        raw = JsonFileStore(self._strategy_path(channel_id)).read({"versions": []})
        return [
            StrategyVersion.model_validate(item) for item in raw.get("versions", [])
        ]

    def current_version(self, channel_id: str) -> StrategyVersion | None:
        versions = self.versions(channel_id)
        return versions[-1] if versions else None

    def commit_strategy(
        self,
        channel_id: str,
        suggestions: list[StrategySuggestion],
        note: str = "",
        actor: str = "human",
    ) -> StrategyVersion:
        if any(suggestion.affects_channel_identity for suggestion in suggestions):
            raise StrategyIdentityViolationError(
                "strategy changes may not modify locked channel identity"
            )
        existing = self.versions(channel_id)
        previous = existing[-1] if existing else None
        version = StrategyVersion(
            version=(previous.version + 1) if previous else 1,
            channel_id=channel_id,
            applied_suggestions=suggestions,
            note=note,
            actor=actor,
            previous_version=previous.version if previous else None,
            identity_unchanged=True,
        )
        existing.append(version)
        JsonFileStore(self._strategy_path(channel_id)).write(
            {
                "channel_id": channel_id,
                "versions": [item.model_dump(mode="json") for item in existing],
            }
        )
        return version

    def _strategy_path(self, channel_id: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", channel_id) or "channel"
        return self.data_dir / "strategy" / f"{safe}.json"


def _metric_value(record: PerformanceRecord, metric: str) -> float | None:
    if metric == "engagement_rate":
        if (
            record.likes is None
            or record.comments is None
            or record.shares is None
            or record.views <= 0
        ):
            return None
        return (record.likes + record.comments + record.shares) / record.views
    if metric == "comment_share_rate":
        if record.comments is None or record.shares is None or record.views <= 0:
            return None
        return (record.comments + record.shares) / record.views
    if metric in _SUM_METRICS:
        return (
            float(getattr(record, metric))
            if getattr(record, metric) is not None
            else None
        )
    return getattr(record, metric)


def _mean_summary(
    metric: str, records: list[PerformanceRecord], total: int
) -> MetricSummary:
    values = [
        value
        for value in (_metric_value(record, metric) for record in records)
        if value is not None
    ]
    return MetricSummary(
        metric=metric,
        value=round(sum(values) / len(values), 4) if values else None,
        sample_size=len(values),
        coverage=round(len(values) / total, 4) if total else 0.0,
    )


def _sum_summary(
    metric: str, records: list[PerformanceRecord], total: int
) -> MetricSummary:
    values = [
        value
        for value in (_metric_value(record, metric) for record in records)
        if value is not None
    ]
    return MetricSummary(
        metric=metric,
        value=round(sum(values), 4) if values else None,
        sample_size=len(values),
        coverage=round(len(values) / total, 4) if total else 0.0,
    )


def _dimension(
    records: list[PerformanceRecord],
    dimension: str,
    key,
    minimum_sample: int,
) -> list[DimensionAnalysis]:
    groups: dict[str, list[PerformanceRecord]] = defaultdict(list)
    for record in records:
        groups[str(key(record))].append(record)
    analyses: list[DimensionAnalysis] = []
    for value, group in groups.items():
        analyses.append(
            DimensionAnalysis(
                dimension=dimension,
                value=value,
                sample_size=len(group),
                sufficient=len(group) >= minimum_sample,
                metrics={
                    metric: _mean_summary(metric, group, len(group))
                    for metric in (
                        "retention_rate",
                        "completion_rate",
                        "hook_retention_3s",
                        "rewatch_rate",
                        "engagement_rate",
                    )
                },
            )
        )
    return sorted(analyses, key=lambda item: (-item.sample_size, item.value))


def _thinking_bucket(seconds: float) -> str:
    lower = math.floor(seconds * 2) / 2
    upper = lower + 0.5
    return f"{lower:.1f}-{upper:.1f}s"


def _confidence(sample_size: int) -> str:
    if sample_size >= 10:
        return "high"
    if sample_size >= 5:
        return "medium"
    return "low"


def _suggestion_id(dimension: str, value: str, metric: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{dimension}_{value}_{metric}")
    return slug.strip("_").lower()
