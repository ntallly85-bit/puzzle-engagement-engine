"""Engagement, retention and virality engine for short-form puzzle videos."""

from .config import EngagementConfig
from .engine import EngagementEngine, build_local_engine, build_remote_engine
from .errors import (
    EngagementEngineError,
    InvalidPerformanceRecordError,
    MediaValidationError,
    StrategyIdentityViolationError,
    UnknownShareVariantError,
    UnverifiedPuzzleError,
)
from .gates import EngagementQualityGate
from .learning import PerformanceLearning
from .memory import InMemoryChannelMemory, LocalChannelMemory, NullChannelMemory
from .models import (
    CommentKind,
    CommentPrompt,
    DebateTrigger,
    EngagementPlan,
    ExtraPuzzle,
    Hook,
    PerformanceRecord,
    PlannerOptions,
    PuzzleBrief,
    QualityGateReport,
    StrategySuggestion,
    StrategyVersion,
)
from .planner import EngagementPlanner
from .repair import repair_plan

__version__ = "0.2.0"

__all__ = [
    "CommentKind",
    "CommentPrompt",
    "DebateTrigger",
    "EngagementConfig",
    "EngagementEngine",
    "EngagementEngineError",
    "EngagementPlan",
    "EngagementPlanner",
    "EngagementQualityGate",
    "ExtraPuzzle",
    "Hook",
    "InMemoryChannelMemory",
    "InvalidPerformanceRecordError",
    "LocalChannelMemory",
    "MediaValidationError",
    "NullChannelMemory",
    "PerformanceLearning",
    "PerformanceRecord",
    "PlannerOptions",
    "PuzzleBrief",
    "QualityGateReport",
    "StrategyIdentityViolationError",
    "StrategySuggestion",
    "StrategyVersion",
    "UnknownShareVariantError",
    "UnverifiedPuzzleError",
    "build_local_engine",
    "build_remote_engine",
    "repair_plan",
]
