"""Typed exceptions raised by the engagement engine."""

from __future__ import annotations


class EngagementEngineError(Exception):
    """Base class for every error raised by this package."""


class UnverifiedPuzzleError(EngagementEngineError):
    """Raised when a puzzle cannot be verified before production."""

    def __init__(self, puzzle_id: str, reason: str) -> None:
        self.puzzle_id = puzzle_id
        self.reason = reason
        super().__init__(f"Puzzle '{puzzle_id}' is not verified: {reason}")


class InvalidPerformanceRecordError(EngagementEngineError):
    """Raised when an analytics record is incomplete or inconsistent."""


class StrategyIdentityViolationError(EngagementEngineError):
    """Raised when a strategy change would modify locked channel identity."""


class UnknownShareVariantError(EngagementEngineError):
    """Raised when a caller requests a share variant that does not exist."""


class StorageError(EngagementEngineError):
    """Raised when persisted engine data cannot be read or written."""


class MediaValidationError(EngagementEngineError):
    """Raised when a rendered media file is missing, corrupt or off-spec."""
