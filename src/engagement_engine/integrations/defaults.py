"""Reference adapters that keep the engine runnable without external services."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ..copy_library import HookLibrary
from ..errors import EngagementEngineError
from ..models import (
    ChannelIdentity,
    ConsistencyIssue,
    ConsistencyReport,
    EngagementPlan,
    HookProposal,
    PerformanceRecord,
    PuzzleBrief,
    RenderResult,
    SolutionVerification,
    VideoMetadata,
)
from ..storage import JsonlStore
from ..verification import PuzzleVerifier, StructuralPuzzleVerifier, VerificationLedger

_TYPE_LABELS = {
    "odd_one_out": "الغريب",
    "hidden_number": "الرقم المخفي",
    "pattern": "النمط",
    "logic": "المنطق",
    "visual_count": "العد البصري",
    "sequence": "التسلسل",
    "riddle": "اللغز",
}


class TemplateHookIntelligence:
    """Hook Intelligence Engine adapter backed by the local Arabic templates."""

    def __init__(self, library: HookLibrary | None = None) -> None:
        self.library = library or HookLibrary()

    def propose_hooks(self, puzzle: PuzzleBrief, limit: int = 5) -> list[HookProposal]:
        return [
            HookProposal(
                text=template.text,
                style=template.style,
                visual_action=template.visual_action,
                sound_effect=template.sound_effect,
            )
            for template in self.library.candidates(puzzle)[:limit]
        ]


class StaticPuzzleCatalog:
    """Puzzle Intelligence Engine adapter over an in-memory puzzle catalog.

    ``solution_verified`` is treated as an authoring approval, not as proof.
    The structural verifier re-checks the answer against the presented options
    and the signed ledger keeps tamper-evident evidence.
    """

    def __init__(
        self,
        puzzles: list[PuzzleBrief],
        *,
        verifier: PuzzleVerifier | None = None,
        ledger: VerificationLedger | None = None,
    ) -> None:
        self.puzzles = {puzzle.puzzle_id: puzzle for puzzle in puzzles}
        self.verifier = verifier or StructuralPuzzleVerifier()
        self.ledger = ledger

    def get_puzzle(self, puzzle_id: str) -> PuzzleBrief:
        try:
            return self.puzzles[puzzle_id]
        except KeyError as exc:
            raise EngagementEngineError(f"unknown puzzle id: {puzzle_id}") from exc

    def verify_solution(self, puzzle: PuzzleBrief) -> SolutionVerification:
        verification = self.verifier.verify(puzzle)
        if self.ledger is not None:
            verification = self.ledger.record(puzzle, verification)
        return verification


class ManifestVideoEngine:
    """Local Video Engine adapter that writes the render manifest as JSON.

    The production Video Engine consumes this manifest; the adapter exists so
    the full plan -> gate -> render hand-off can run and be tested locally.
    """

    def __init__(self, output_dir: str | Path) -> None:
        self.output_dir = Path(output_dir)

    def render(self, plan: EngagementPlan) -> RenderResult:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        path = self.output_dir / f"{plan.plan_id}.render.json"
        path.write_text(
            json.dumps(plan.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return RenderResult(
            rendered=True,
            output_path=str(path),
            artifacts={"manifest": str(path)},
            message="render manifest written",
        )


class DefaultMetadataEngine:
    def build(self, plan: EngagementPlan) -> VideoMetadata:
        label = _TYPE_LABELS.get(plan.puzzle_type, "لغز")
        title = f"{plan.hook.text} | {label}"
        description = (
            f"{plan.hook.text}\n{plan.comment_prompt.text}\n{plan.share_trigger.text}"
        )
        hashtags = ["#ألغاز", "#تحدي_ذهني", "#ذكاء"]
        type_tag = _TYPE_LABELS.get(plan.puzzle_type)
        if type_tag:
            hashtags.append("#" + type_tag.replace(" ", "_"))
        return VideoMetadata(
            title=title[:100],
            description=description,
            hashtags=hashtags,
            thumbnail_text=plan.hook.text[:40],
        )


class BasicConsistencyEngine:
    """Channel Consistency Engine adapter with an optional locked identity."""

    def __init__(self, identity: ChannelIdentity | None = None) -> None:
        self.identity = identity

    def check(self, plan: EngagementPlan) -> ConsistencyReport:
        issues: list[ConsistencyIssue] = []
        if self.identity is not None and plan.channel_id != self.identity.channel_id:
            issues.append(
                ConsistencyIssue(
                    code="channel_mismatch",
                    message="معرّف القناة في الخطة لا يطابق هوية القناة",
                )
            )
        return ConsistencyReport(
            passed=not any(issue.blocking for issue in issues), issues=issues
        )


class JsonAnalyticsEngine:
    """Analytics Engine adapter reading the local performance record store."""

    def __init__(self, data_dir: str | Path) -> None:
        self.store = JsonlStore(Path(data_dir) / "performance" / "records.jsonl")

    def fetch_records(
        self, channel_id: str, since: datetime | None = None
    ) -> list[PerformanceRecord]:
        records = [
            PerformanceRecord.model_validate(item) for item in self.store.read_all()
        ]
        records = [record for record in records if record.channel_id == channel_id]
        if since is not None:
            records = [record for record in records if record.measured_at >= since]
        return records


class NullStoryEngine:
    def beats(self, puzzle: PuzzleBrief) -> list[str]:
        return []


class NullMotionEngine:
    def motion_cues(self, puzzle: PuzzleBrief) -> list[str]:
        return []
