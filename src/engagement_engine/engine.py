"""Orchestration across the Puzzle Studio engines."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .config import EngagementConfig
from .errors import UnverifiedPuzzleError
from .gates import EngagementQualityGate
from .integrations.defaults import (
    BasicConsistencyEngine,
    DefaultMetadataEngine,
    JsonAnalyticsEngine,
    ManifestVideoEngine,
    StaticPuzzleCatalog,
    TemplateHookIntelligence,
)
from .integrations.protocols import (
    AnalyticsEngine,
    ChannelConsistencyEngine,
    EmojiMotionEngine,
    HookIntelligenceEngine,
    MetadataEngine,
    PuzzleIntelligenceEngine,
    QualityAssurance,
    StoryEngine,
    VideoEngine,
)
from .learning import PerformanceLearning
from .memory import ChannelMemory, LocalChannelMemory, NullChannelMemory
from .models import (
    ChannelIdentity,
    ConsistencyReport,
    EngagementPlan,
    LearningReport,
    PlannerOptions,
    ProductionResult,
    ProductionStatus,
    PuzzleBrief,
    QualityGateReport,
    RepairAction,
    StrategySuggestion,
    StrategyVersion,
)
from .planner import EngagementPlanner
from .repair import repair_plan
from .verification import VerificationLedger


class EngagementEngine:
    """Runs plan -> consistency -> gate -> repair -> render -> memory.

    A plan is rendered only when the engagement gate passes. Blocked plans are
    returned with their report so the author can fix the specific failure.
    """

    def __init__(
        self,
        puzzle_engine: PuzzleIntelligenceEngine,
        video_engine: VideoEngine,
        *,
        config: EngagementConfig | None = None,
        hook_engine: HookIntelligenceEngine | None = None,
        consistency_engine: ChannelConsistencyEngine | None = None,
        metadata_engine: MetadataEngine | None = None,
        memory: ChannelMemory | None = None,
        learning: PerformanceLearning | None = None,
        analytics: AnalyticsEngine | None = None,
        story_engine: StoryEngine | None = None,
        motion_engine: EmojiMotionEngine | None = None,
        qa_engine: QualityAssurance | None = None,
        visual_auditor: object | None = None,
        planner: EngagementPlanner | None = None,
        gate: EngagementQualityGate | None = None,
    ) -> None:
        self.config = config or EngagementConfig()
        self.puzzle_engine = puzzle_engine
        self.video_engine = video_engine
        self.consistency_engine = consistency_engine
        self.metadata_engine = metadata_engine or DefaultMetadataEngine()
        self.memory = memory or NullChannelMemory()
        self.learning = learning
        self.analytics = analytics
        self.story_engine = story_engine
        self.motion_engine = motion_engine
        self.qa_engine = qa_engine
        self.visual_auditor = visual_auditor
        self.planner = planner or EngagementPlanner(
            config=self.config, memory=self.memory, hook_engine=hook_engine
        )
        self.gate = gate or EngagementQualityGate(self.config)

    # ------------------------------------------------------------ production
    def produce(
        self,
        puzzle_id: str,
        options: PlannerOptions | None = None,
        *,
        allow_repair: bool = True,
    ) -> ProductionResult:
        puzzle = self.puzzle_engine.get_puzzle(puzzle_id)
        verification = self.puzzle_engine.verify_solution(puzzle)
        if not verification.verified:
            raise UnverifiedPuzzleError(
                puzzle.puzzle_id, verification.reason or "solution verification failed"
            )
        accepted = list(
            dict.fromkeys([*puzzle.accepted_answers, *verification.verified_answers])
        )
        puzzle = puzzle.model_copy(
            update={"solution_verified": True, "accepted_answers": accepted}
        )

        plan = self.planner.plan(puzzle, options)
        if self.story_engine is not None:
            plan.metadata["story_beats"] = self.story_engine.beats(puzzle)
        if self.motion_engine is not None:
            plan.metadata["motion_cues"] = self.motion_engine.motion_cues(puzzle)
        plan.metadata["verification"] = verification.model_dump(mode="json")

        consistency = self._consistency(plan)
        gate = self.gate.evaluate(plan, consistency)
        repairs: list[RepairAction] = []
        attempts = 0
        while (
            allow_repair
            and not gate.passed
            and attempts < self.config.max_repair_attempts
        ):
            repaired, actions = repair_plan(plan, self.config)
            if not actions:
                break
            plan = repaired
            repairs.extend(actions)
            consistency = self._consistency(plan)
            gate = self.gate.evaluate(plan, consistency)
            attempts += 1

        if not gate.passed:
            return ProductionResult(
                status=ProductionStatus.BLOCKED,
                plan=plan,
                gate=gate,
                repairs=repairs,
                consistency=consistency,
                verification=verification,
            )

        if self.qa_engine is not None:
            qa_report = self.qa_engine.audit(plan, gate)
            plan.metadata["qa"] = qa_report.model_dump(mode="json")
            if not qa_report.passed:
                return ProductionResult(
                    status=ProductionStatus.BLOCKED,
                    plan=plan,
                    gate=gate,
                    repairs=repairs,
                    consistency=qa_report,
                    verification=verification,
                )

        render = self.video_engine.render(plan)
        if not render.rendered:
            return ProductionResult(
                status=ProductionStatus.BLOCKED,
                plan=plan,
                gate=gate,
                repairs=repairs,
                consistency=consistency,
                verification=verification,
                render=render,
            )
        visual_audit: dict[str, object] | None = None
        if self.visual_auditor is not None:
            try:
                audit = self.visual_auditor.audit(render.output_path, plan)
                visual_audit = audit.model_dump(mode="json")
            except Exception as exc:
                visual_audit = {
                    "passed": False,
                    "error": f"{type(exc).__name__}: {exc}",
                }
                return ProductionResult(
                    status=ProductionStatus.BLOCKED,
                    plan=plan,
                    gate=gate,
                    repairs=repairs,
                    consistency=consistency,
                    verification=verification,
                    render=render,
                    visual_audit=visual_audit,
                )
            if not audit.passed:
                return ProductionResult(
                    status=ProductionStatus.BLOCKED,
                    plan=plan,
                    gate=gate,
                    repairs=repairs,
                    consistency=consistency,
                    verification=verification,
                    render=render,
                    visual_audit=visual_audit,
                )
        metadata = self.metadata_engine.build(plan) if self.metadata_engine else None
        self.memory.record_plan(plan)
        return ProductionResult(
            status=ProductionStatus.APPROVED,
            plan=plan,
            gate=gate,
            repairs=repairs,
            consistency=consistency,
            verification=verification,
            render=render,
            metadata=metadata,
            visual_audit=visual_audit,
        )

    def check(self, plan: EngagementPlan) -> QualityGateReport:
        return self.gate.evaluate(plan, self._consistency(plan))

    def repair(
        self, plan: EngagementPlan
    ) -> tuple[EngagementPlan, list[RepairAction], QualityGateReport]:
        repaired, actions = repair_plan(plan, self.config)
        return repaired, actions, self.check(repaired)

    # --------------------------------------------------------------- learning
    def report(self, channel_id: str) -> LearningReport:
        if self.learning is None:
            raise RuntimeError("learning is not configured for this engine")
        return self.learning.report(channel_id)

    def suggestions(self, channel_id: str) -> list[StrategySuggestion]:
        if self.learning is None:
            raise RuntimeError("learning is not configured for this engine")
        return self.learning.suggestions(channel_id)

    def commit_strategy(
        self,
        channel_id: str,
        suggestions: list[StrategySuggestion],
        note: str = "",
        actor: str = "human",
    ) -> StrategyVersion:
        if self.learning is None:
            raise RuntimeError("learning is not configured for this engine")
        return self.learning.commit_strategy(channel_id, suggestions, note, actor)

    def sync_analytics(self, channel_id: str, since: datetime | None = None) -> int:
        if self.learning is None or self.analytics is None:
            raise RuntimeError("analytics and learning must both be configured")
        return self.learning.sync_from_analytics(self.analytics, channel_id, since)

    def _consistency(self, plan: EngagementPlan) -> ConsistencyReport | None:
        if self.consistency_engine is None:
            return None
        return self.consistency_engine.check(plan)


def build_local_engine(
    data_dir: str | Path,
    puzzles: list[PuzzleBrief],
    *,
    output_dir: str | Path | None = None,
    identity: ChannelIdentity | None = None,
    config: EngagementConfig | None = None,
    render_video: bool = False,
    visual_audit: bool = False,
    platform: str = "shorts",
    voiceover_provider: object | None = None,
    ffmpeg_exe: str | Path | None = None,
) -> EngagementEngine:
    """Assemble a fully local engine using the reference adapters.

    ``render_video=True`` uses the optional FFmpeg renderer to produce a real
    MP4. The default stays on the dependency-free manifest adapter.
    """
    cfg = config or EngagementConfig()
    data_path = Path(data_dir)
    output_path = Path(output_dir) if output_dir is not None else data_path / "renders"
    if visual_audit and not render_video:
        raise ValueError("visual_audit requires render_video=True")
    if render_video:
        from .integrations.ffmpeg import FfmpegVideoEngine

        if voiceover_provider is not None:
            from .voice import VoiceoverVideoEngine

            video_engine: VideoEngine = VoiceoverVideoEngine(
                output_path,
                voiceover_provider,
                platform=platform,
                ffmpeg_exe=ffmpeg_exe,
            )
        else:
            video_engine = FfmpegVideoEngine(
                output_path, platform=platform, ffmpeg_exe=ffmpeg_exe
            )
    else:
        video_engine = ManifestVideoEngine(output_path)
    auditor = None
    if visual_audit:
        from .visual import VisualAuditor, visual_config_for_platform

        auditor = VisualAuditor(
            visual_config_for_platform(platform), ffmpeg_exe=ffmpeg_exe
        )
    return EngagementEngine(
        puzzle_engine=StaticPuzzleCatalog(
            puzzles, ledger=VerificationLedger(data_path)
        ),
        video_engine=video_engine,
        config=cfg,
        hook_engine=TemplateHookIntelligence(),
        consistency_engine=BasicConsistencyEngine(identity),
        metadata_engine=DefaultMetadataEngine(),
        memory=LocalChannelMemory(data_path),
        learning=PerformanceLearning(data_path, cfg),
        analytics=JsonAnalyticsEngine(data_path),
        visual_auditor=auditor,
    )


def build_remote_engine(
    settings: object,
    data_dir: str | Path,
    *,
    config: EngagementConfig | None = None,
) -> EngagementEngine:
    """Assemble the engine against the production Puzzle Studio HTTP API.

    ``settings`` is a ``PuzzleStudioSettings`` instance. Keeping the import
    lazy means the dependency-free local engine does not load HTTP adapters.
    """
    from .integrations.puzzle_studio import PuzzleStudioSettings, build_http_adapters

    if not isinstance(settings, PuzzleStudioSettings):
        raise TypeError("settings must be a PuzzleStudioSettings instance")
    data_path = Path(data_dir)
    cfg = config or EngagementConfig()
    adapters = build_http_adapters(settings, ledger=VerificationLedger(data_path))
    return EngagementEngine(
        puzzle_engine=adapters.puzzle,
        video_engine=adapters.video,
        config=cfg,
        hook_engine=adapters.hooks,
        consistency_engine=adapters.consistency,
        metadata_engine=adapters.metadata,
        memory=LocalChannelMemory(data_path),
        learning=PerformanceLearning(data_path, cfg),
        analytics=JsonAnalyticsEngine(data_path),
        story_engine=adapters.story,
        motion_engine=adapters.motion,
        qa_engine=adapters.qa,
    )
