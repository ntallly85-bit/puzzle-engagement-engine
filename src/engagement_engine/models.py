"""Domain models shared by the planner, gates, learning loop and integrations."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .text import is_hex_color


def utcnow() -> datetime:
    return datetime.now(UTC)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class GateStatus(StrEnum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


class TextRole(StrEnum):
    HOOK = "hook"
    QUESTION = "question"
    INSTRUCTION = "instruction"
    OPTION = "option"
    TIMER = "timer"
    ANSWER = "answer"
    EXPLANATION = "explanation"
    CAPTION = "caption"
    CTA = "cta"


class ScenePurpose(StrEnum):
    HOOK = "hook"
    QUESTION = "question"
    THINK = "think"
    HINT = "hint"
    REVEAL = "reveal"
    EXPLANATION = "explanation"
    EXTRA_PUZZLE = "extra_puzzle"
    COMMENT = "comment"
    SHARE = "share"


class CommentKind(StrEnum):
    ANSWER = "answer"
    SECONDS_TO_SOLVE = "seconds_to_solve"
    DISCUSSION = "discussion"
    EXTRA_PUZZLE_ANSWER = "extra_puzzle_answer"


class EndingType(StrEnum):
    SOLUTION_ONLY = "solution_only"
    SMART_LOOP = "smart_loop"
    OPEN_LOOP = "open_loop"


class ProductionStatus(StrEnum):
    APPROVED = "approved"
    BLOCKED = "blocked"


class TextElement(StrictModel):
    """A rendered text block with the properties the legibility gate checks."""

    role: TextRole
    text: str = Field(min_length=1)
    font_px: int = Field(gt=0)
    foreground_hex: str
    background_hex: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @field_validator("foreground_hex", "background_hex")
    @classmethod
    def _valid_hex(cls, value: str) -> str:
        if not is_hex_color(value):
            raise ValueError(f"invalid hex color: {value!r}")
        return value


class Hook(StrictModel):
    text: str = Field(min_length=1)
    visual_action: str = Field(min_length=1)
    sound_effect: str = Field(min_length=1)
    style: str = "sudden_zoom"
    starts_at_ms: int = Field(default=0, ge=0)
    challenge_visible_by_ms: int = Field(default=1200, ge=0)
    on_screen: bool = True


class Presentation(StrictModel):
    layout: Literal[
        "question_top_options_center", "image_focus", "grid", "sequence"
    ] = "question_top_options_center"
    options_visible: bool = True
    focus_changes: list[str] = Field(default_factory=list)
    notes: str = ""


class SilentViewingSpec(StrictModel):
    """Everything a muted viewer needs in order to understand the challenge."""

    question_text: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list)
    timer_visual: bool = True
    answer_text: str = Field(min_length=1)
    explanation_text: str = Field(min_length=1)
    has_voiceover: bool = False
    captions_text: str | None = None
    elements: list[TextElement] = Field(default_factory=list)

    @model_validator(mode="after")
    def _captions_when_voiceover(self) -> SilentViewingSpec:
        # Caption presence is enforced by the gate, not silently invented here.
        return self


class ThinkingTime(StrictModel):
    seconds: float = Field(gt=0)
    counter_style: Literal["ring", "bar", "countdown"] = "ring"
    tick_sound: bool = True
    prompt_text: str | None = None


class HintMoment(StrictModel):
    at_s: float = Field(ge=0)
    text: str = Field(min_length=1)


class RevealMoment(StrictModel):
    at_s: float = Field(ge=0)
    text: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    acknowledges_multiple_answers: bool = False
    clear: bool = True


class ExplanationMoment(StrictModel):
    at_s: float = Field(ge=0)
    text: str = Field(min_length=1)


class ExtraPuzzleBrief(StrictModel):
    text: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list)
    answer: str = Field(min_length=1)
    accepted_answers: list[str] = Field(default_factory=list)
    verified: bool = False

    @model_validator(mode="after")
    def _answer_in_accepted(self) -> ExtraPuzzleBrief:
        if self.answer not in self.accepted_answers:
            self.accepted_answers = [self.answer, *self.accepted_answers]
        return self


class ExtraPuzzle(StrictModel):
    """Open loop shown at the end of the video; its solution is never revealed."""

    text: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list)
    prompt: str = Field(min_length=1)
    loop_motif: str = Field(min_length=1)
    transition: str = Field(min_length=1)
    starts_at_s: float = Field(ge=0)
    solution_revealed: bool = False
    hides_main_solution: bool = False


class DebateBrief(StrictModel):
    description: str = Field(min_length=1)
    fair: bool = True
    solvable: bool = True
    answer_verified: bool = True
    multiple_valid_answers: bool = False
    accepted_answers: list[str] = Field(default_factory=list)
    misleading: bool = False
    intentional_wrong_solution: bool = False
    ambiguity_reason: str | None = None


class DebateTrigger(StrictModel):
    description: str = Field(min_length=1)
    fair: bool = True
    solvable: bool = True
    answer_verified: bool = True
    multiple_valid_answers: bool = False
    accepted_answers: list[str] = Field(default_factory=list)
    misleading: bool = False
    intentional_wrong_solution: bool = False
    ambiguity_reason: str | None = None


class CommentPrompt(StrictModel):
    text: str = Field(min_length=1)
    kind: CommentKind = CommentKind.ANSWER
    respectful: bool = True
    fabricated_claim: bool = False


class ShareTrigger(StrictModel):
    text: str = Field(min_length=1)
    variant_id: str = Field(min_length=1)
    at_s: float = Field(ge=0)


class Scene(StrictModel):
    purpose: ScenePurpose
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    adds_value: bool = True
    visual_change: bool = True
    description: str = ""

    @model_validator(mode="after")
    def _positive_duration(self) -> Scene:
        if self.end_s <= self.start_s:
            raise ValueError("scene end_s must be greater than start_s")
        return self


class PacingPlan(StrictModel):
    duration_s: float = Field(gt=0)
    scenes: list[Scene] = Field(min_length=1)


class EngagementPlan(StrictModel):
    schema_version: str = "1.0"
    plan_id: str = Field(min_length=1)
    puzzle_id: str = Field(min_length=1)
    channel_id: str = Field(min_length=1)
    puzzle_type: str = Field(min_length=1)
    difficulty: int = Field(ge=1, le=5)
    created_at: datetime = Field(default_factory=utcnow)
    hook: Hook
    main_question: str = Field(min_length=1)
    presentation: Presentation
    thinking_time: ThinkingTime
    hint: HintMoment | None = None
    reveal: RevealMoment
    explanation: ExplanationMoment
    silent_viewing: SilentViewingSpec
    comment_prompt: CommentPrompt
    share_trigger: ShareTrigger
    extra_puzzle: ExtraPuzzle | None = None
    debate: DebateTrigger | None = None
    pacing: PacingPlan
    solution_verified: bool
    multiple_valid_answers: bool = False
    accepted_answers: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class PuzzleBrief(StrictModel):
    puzzle_id: str = Field(min_length=1)
    channel_id: str = Field(min_length=1)
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    accepted_answers: list[str] = Field(default_factory=list)
    difficulty: int = Field(ge=1, le=5)
    puzzle_type: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list)
    explanation: str = Field(min_length=1)
    visual_clues: list[str] = Field(default_factory=list)
    solution_verified: bool = False
    has_multiple_valid_answers: bool = False
    ambiguities: list[str] = Field(default_factory=list)
    suggested_hook: str | None = None
    voiceover_text: str | None = None
    extra_puzzle: ExtraPuzzleBrief | None = None
    debate: DebateBrief | None = None

    @model_validator(mode="after")
    def _answer_in_accepted(self) -> PuzzleBrief:
        if self.answer not in self.accepted_answers:
            self.accepted_answers = [self.answer, *self.accepted_answers]
        return self


class PlannerOptions(StrictModel):
    include_extra_puzzle: bool | None = None
    include_debate: bool | None = None
    include_hint: bool | None = None
    share_variant_id: str | None = None
    thinking_time_override: float | None = None
    voiceover: bool = False


class SolutionVerification(StrictModel):
    verified: bool
    reason: str = ""
    verified_answers: list[str] = Field(default_factory=list)
    verifier: str = "unknown"
    evidence: dict[str, Any] = Field(default_factory=dict)
    puzzle_digest: str | None = None
    verified_at: datetime = Field(default_factory=utcnow)
    signature: str | None = None


class HookProposal(StrictModel):
    text: str = Field(min_length=1)
    style: str = "sudden_zoom"
    visual_action: str = "sudden_zoom"
    sound_effect: str = "whoosh"


class GateCheck(StrictModel):
    check_id: str
    title: str
    status: GateStatus
    blocking: bool
    detail: str
    remediation: str | None = None


class QualityGateReport(StrictModel):
    plan_id: str
    passed: bool
    score: float = Field(ge=0, le=1)
    checks: list[GateCheck] = Field(default_factory=list)
    blocking_failures: list[str] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=utcnow)

    def check(self, check_id: str) -> GateCheck | None:
        return next((c for c in self.checks if c.check_id == check_id), None)


class RepairAction(StrictModel):
    code: str
    description: str


class PerformanceRecord(StrictModel):
    """A single video's real analytics snapshot.

    Optional metrics stay ``None`` when the analytics provider did not supply
    them. The learning loop never imputes a missing value.
    """

    video_id: str = Field(min_length=1)
    channel_id: str = Field(min_length=1)
    plan_id: str | None = None
    puzzle_type: str = Field(min_length=1)
    hook_style: str = Field(min_length=1)
    thinking_time_s: float = Field(ge=0)
    ending_type: EndingType = EndingType.SOLUTION_ONLY
    views: int = Field(ge=0)
    retention_rate: float | None = Field(default=None, ge=0, le=1)
    avg_watch_time_s: float | None = Field(default=None, ge=0)
    completion_rate: float | None = Field(default=None, ge=0, le=1)
    hook_retention_3s: float | None = Field(default=None, ge=0, le=1)
    replays: int | None = Field(default=None, ge=0)
    rewatch_rate: float | None = Field(default=None, ge=0, le=1)
    comments: int | None = Field(default=None, ge=0)
    shares: int | None = Field(default=None, ge=0)
    likes: int | None = Field(default=None, ge=0)
    source: str = Field(min_length=1)
    measured_at: datetime = Field(default_factory=utcnow)

    @field_validator("measured_at")
    @classmethod
    def _measured_at_in_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class MetricSummary(StrictModel):
    metric: str
    value: float | None = None
    sample_size: int = 0
    coverage: float = Field(default=0.0, ge=0, le=1)


class DimensionAnalysis(StrictModel):
    dimension: str
    value: str
    sample_size: int
    sufficient: bool
    metrics: dict[str, MetricSummary] = Field(default_factory=dict)


class LearningReport(StrictModel):
    channel_id: str
    generated_at: datetime = Field(default_factory=utcnow)
    total_records: int
    total_views: int
    overall: dict[str, MetricSummary] = Field(default_factory=dict)
    dimensions: list[DimensionAnalysis] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class StrategySuggestion(StrictModel):
    suggestion_id: str = Field(min_length=1)
    dimension: str = Field(min_length=1)
    current_value: str = Field(min_length=1)
    recommended_value: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    baseline_value: float
    candidate_value: float
    relative_lift: float
    sample_size: int
    confidence: Literal["low", "medium", "high"]
    rationale: str
    affects_channel_identity: bool = False


class StrategyVersion(StrictModel):
    version: int = Field(ge=1)
    channel_id: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=utcnow)
    applied_suggestions: list[StrategySuggestion] = Field(default_factory=list)
    note: str = ""
    actor: str = "system"
    previous_version: int | None = None
    identity_unchanged: bool = True


class ChannelIdentity(StrictModel):
    """Locked identity fields. Strategy changes may never rewrite these."""

    channel_id: str
    name: str
    tone: str
    palette: list[str] = Field(default_factory=list)
    fonts: list[str] = Field(default_factory=list)
    logo_motif: str = ""
    music_identity: str = ""


class ConsistencyIssue(StrictModel):
    code: str
    message: str
    blocking: bool = True


class ConsistencyReport(StrictModel):
    passed: bool
    issues: list[ConsistencyIssue] = Field(default_factory=list)


class RenderResult(StrictModel):
    rendered: bool
    output_path: str | None = None
    artifacts: dict[str, str] = Field(default_factory=dict)
    message: str = ""


class VideoMetadata(StrictModel):
    title: str
    description: str
    hashtags: list[str] = Field(default_factory=list)
    thumbnail_text: str | None = None


class ProductionResult(StrictModel):
    status: ProductionStatus
    plan: EngagementPlan
    gate: QualityGateReport
    repairs: list[RepairAction] = Field(default_factory=list)
    consistency: ConsistencyReport | None = None
    verification: SolutionVerification | None = None
    render: RenderResult | None = None
    metadata: VideoMetadata | None = None
    visual_audit: dict[str, Any] | None = None
