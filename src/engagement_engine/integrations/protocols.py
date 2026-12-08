"""Structural contracts expected from the surrounding Puzzle Studio engines."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from ..models import (
    ConsistencyReport,
    EngagementPlan,
    HookProposal,
    PerformanceRecord,
    PuzzleBrief,
    QualityGateReport,
    RenderResult,
    SolutionVerification,
    VideoMetadata,
)


class PuzzleIntelligenceEngine(Protocol):
    def get_puzzle(self, puzzle_id: str) -> PuzzleBrief: ...

    def verify_solution(self, puzzle: PuzzleBrief) -> SolutionVerification: ...


class HookIntelligenceEngine(Protocol):
    def propose_hooks(
        self, puzzle: PuzzleBrief, limit: int = 5
    ) -> list[HookProposal]: ...


class StoryEngine(Protocol):
    def beats(self, puzzle: PuzzleBrief) -> list[str]: ...


class EmojiMotionEngine(Protocol):
    def motion_cues(self, puzzle: PuzzleBrief) -> list[str]: ...


class VideoEngine(Protocol):
    def render(self, plan: EngagementPlan) -> RenderResult: ...


class ChannelConsistencyEngine(Protocol):
    def check(self, plan: EngagementPlan) -> ConsistencyReport: ...


class MetadataEngine(Protocol):
    def build(self, plan: EngagementPlan) -> VideoMetadata: ...


class QualityAssurance(Protocol):
    def audit(
        self, plan: EngagementPlan, gate: QualityGateReport
    ) -> ConsistencyReport: ...


class AnalyticsEngine(Protocol):
    def fetch_records(
        self, channel_id: str, since: datetime | None = None
    ) -> list[PerformanceRecord]: ...
