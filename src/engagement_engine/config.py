"""Tunable thresholds for every engagement quality gate."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_BANNED_OPENINGS: list[str] = [
    "مرحبا",
    "مرحباً",
    "اهلا",
    "أهلا",
    "أهلاً",
    "السلام عليكم",
    "صباح الخير",
    "مساء الخير",
    "أهلاً بكم",
    "مرحباً بكم",
    "hello",
    "hi",
    "welcome",
]

DEFAULT_BLOCKING_CHECKS: list[str] = [
    "hook_attention",
    "silent_viewing",
    "text_legibility_safe_zone",
    "thinking_time",
    "pacing",
    "solution_correctness",
    "comment_opportunity",
    "share_invitation",
]

ALL_CHECK_IDS: list[str] = [
    *DEFAULT_BLOCKING_CHECKS,
    "smart_loop",
    "debate_fairness",
    "channel_consistency",
]


class EngagementConfig(BaseModel):
    """Thresholds used by the planner and by the engagement quality gate.

    The defaults encode the module specification: a visible challenge inside
    two seconds, silent-viewing legibility, three to five seconds of thinking
    time, and continuous visual pacing.
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # Hook
    hook_window_ms: int = Field(default=2000, gt=0)
    hook_max_words: int = Field(default=9, ge=1)
    hook_must_start_by_ms: int = Field(default=300, ge=0)
    banned_openings: list[str] = Field(
        default_factory=lambda: list(DEFAULT_BANNED_OPENINGS)
    )

    # Thinking time
    thinking_min_s: float = Field(default=3.0, gt=0)
    thinking_max_s: float = Field(default=5.0, gt=0)
    thinking_time_by_difficulty: dict[int, float] = Field(
        default_factory=lambda: {1: 3.0, 2: 3.2, 3: 3.8, 4: 4.4, 5: 5.0}
    )

    # Legibility and safe zones
    question_min_font_px: int = Field(default=56, gt=0)
    answer_min_font_px: int = Field(default=48, gt=0)
    option_min_font_px: int = Field(default=40, gt=0)
    caption_min_font_px: int = Field(default=32, gt=0)
    cta_min_font_px: int = Field(default=36, gt=0)
    hook_min_font_px: int = Field(default=60, gt=0)
    instruction_min_font_px: int = Field(default=38, gt=0)
    timer_min_font_px: int = Field(default=40, gt=0)
    explanation_min_font_px: int = Field(default=36, gt=0)
    min_contrast_ratio: float = Field(default=4.5, gt=0)
    safe_top_pct: float = Field(default=0.14, ge=0, lt=1)
    safe_bottom_pct: float = Field(default=0.25, ge=0, lt=1)
    safe_side_pct: float = Field(default=0.06, ge=0, lt=0.5)
    max_chars_per_line: int = Field(default=28, ge=1)
    max_text_lines: int = Field(default=6, ge=1)
    max_options: int = Field(default=4, ge=1)

    # Pacing
    max_static_scene_s: float = Field(default=2.5, gt=0)
    max_gap_s: float = Field(default=0.35, ge=0)
    min_visual_changes_per_10s: float = Field(default=4.0, gt=0)
    max_duration_s: float = Field(default=60.0, gt=0)

    # Copy limits
    comment_max_words: int = Field(default=14, ge=1)
    share_max_words: int = Field(default=16, ge=1)
    max_explanation_words: int = Field(default=32, ge=1)
    share_min_gap_after_reveal_s: float = Field(default=0.75, ge=0)

    # Learning
    recent_phrase_window: int = Field(default=8, ge=1)
    learning_min_sample: int = Field(default=3, ge=1)
    learning_min_lift: float = Field(default=0.05, ge=0)

    # Orchestration
    max_repair_attempts: int = Field(default=2, ge=0)
    blocking_checks: list[str] = Field(
        default_factory=lambda: list(DEFAULT_BLOCKING_CHECKS)
    )

    @model_validator(mode="after")
    def _validate_ranges(self) -> EngagementConfig:
        if self.thinking_min_s > self.thinking_max_s:
            raise ValueError("thinking_min_s must be <= thinking_max_s")
        if self.safe_top_pct + self.safe_bottom_pct >= 1:
            raise ValueError("safe_top_pct + safe_bottom_pct must be < 1")
        unknown = set(self.blocking_checks) - set(ALL_CHECK_IDS)
        if unknown:
            raise ValueError(f"unknown blocking check ids: {sorted(unknown)}")
        for difficulty, seconds in self.thinking_time_by_difficulty.items():
            if not 1 <= difficulty <= 5:
                raise ValueError("thinking_time_by_difficulty keys must be in 1..5")
            if not self.thinking_min_s <= seconds <= self.thinking_max_s:
                raise ValueError(
                    f"thinking time for difficulty {difficulty} ({seconds}) "
                    "must be inside thinking_min_s..thinking_max_s"
                )
        return self

    def font_min_for_role(self, role: str) -> int:
        return {
            "hook": self.hook_min_font_px,
            "question": self.question_min_font_px,
            "instruction": self.instruction_min_font_px,
            "option": self.option_min_font_px,
            "timer": self.timer_min_font_px,
            "answer": self.answer_min_font_px,
            "explanation": self.explanation_min_font_px,
            "caption": self.caption_min_font_px,
            "cta": self.cta_min_font_px,
        }.get(role, self.instruction_min_font_px)
