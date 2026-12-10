"""Production HTTP adapters for the Puzzle Studio engines.

The wire contract is intentionally explicit and versioned. Each endpoint
receives JSON and returns JSON; the adapter validates every response with a
Pydantic model before it can reach the planner or renderer.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from ..errors import EngagementEngineError
from ..models import (
    ConsistencyReport,
    EngagementPlan,
    HookProposal,
    PuzzleBrief,
    QualityGateReport,
    RenderResult,
    SolutionVerification,
    VideoMetadata,
)
from ..verification import VerificationLedger, puzzle_digest
from .http import HttpClient, UrllibHttpClient, json_headers


class PuzzleStudioError(EngagementEngineError):
    """A Puzzle Studio response could not be validated."""


@dataclass(frozen=True)
class PuzzleStudioSettings:
    base_url: str
    token: str = ""
    timeout_s: float = 30.0


@dataclass
class HttpPuzzleStudioAdapters:
    puzzle: HttpPuzzleIntelligenceEngine
    hooks: HttpHookIntelligenceEngine
    story: HttpStoryEngine
    motion: HttpEmojiMotionEngine
    consistency: HttpChannelConsistencyEngine
    metadata: HttpMetadataEngine
    qa: HttpQualityAssurance
    video: HttpVideoEngine


class _BaseHttpAdapter:
    def __init__(
        self,
        settings: PuzzleStudioSettings,
        *,
        http: HttpClient | None = None,
    ) -> None:
        if not settings.base_url.startswith(("http://", "https://")):
            raise PuzzleStudioError("Puzzle Studio base_url must use http or https")
        self.settings = settings
        self.http = http or UrllibHttpClient(timeout=settings.timeout_s)

    def _url(self, path: str) -> str:
        return f"{self.settings.base_url.rstrip('/')}/{path.lstrip('/')}"

    def _headers(self) -> dict[str, str]:
        return json_headers(self.settings.token)

    def _json(self, method: str, path: str, *, body: Any = None) -> Any:
        try:
            response = self.http.request(
                method,
                self._url(path),
                headers=self._headers(),
                json_body=body,
                timeout=self.settings.timeout_s,
            )
            return response.json()
        except EngagementEngineError:
            raise
        except Exception as exc:  # pragma: no cover - defensive boundary
            raise PuzzleStudioError(f"{method} {path}: {exc}") from exc


class HttpPuzzleIntelligenceEngine(_BaseHttpAdapter):
    def __init__(
        self,
        settings: PuzzleStudioSettings,
        *,
        http: HttpClient | None = None,
        ledger: VerificationLedger | None = None,
    ) -> None:
        super().__init__(settings, http=http)
        self.ledger = ledger

    def get_puzzle(self, puzzle_id: str) -> PuzzleBrief:
        payload = self._json("GET", f"/v1/puzzles/{quote(puzzle_id, safe='')}")
        raw = payload.get("puzzle") if isinstance(payload, dict) else payload
        try:
            return PuzzleBrief.model_validate(raw)
        except Exception as exc:
            raise PuzzleStudioError(f"invalid puzzle payload: {exc}") from exc

    def verify_solution(self, puzzle: PuzzleBrief) -> SolutionVerification:
        payload = self._json(
            "POST",
            f"/v1/puzzles/{quote(puzzle.puzzle_id, safe='')}/verify",
            body=puzzle.model_dump(mode="json"),
        )
        raw = payload.get("verification") if isinstance(payload, dict) else payload
        if not isinstance(raw, dict):
            raise PuzzleStudioError("verification response must be a JSON object")
        raw.setdefault("verifier", "puzzle-studio-http")
        raw.setdefault("puzzle_digest", puzzle_digest(puzzle))
        try:
            verification = SolutionVerification.model_validate(raw)
        except Exception as exc:
            raise PuzzleStudioError(f"invalid verification payload: {exc}") from exc
        if self.ledger is not None:
            verification = self.ledger.record(puzzle, verification)
        return verification


class HttpHookIntelligenceEngine(_BaseHttpAdapter):
    def propose_hooks(self, puzzle: PuzzleBrief, limit: int = 5) -> list[HookProposal]:
        payload = self._json(
            "POST",
            "/v1/hooks",
            body={"puzzle": puzzle.model_dump(mode="json"), "limit": limit},
        )
        raw = payload.get("hooks", payload) if isinstance(payload, dict) else payload
        if not isinstance(raw, list):
            raise PuzzleStudioError("hooks response must be a list")
        try:
            return [HookProposal.model_validate(item) for item in raw[:limit]]
        except Exception as exc:
            raise PuzzleStudioError(f"invalid hook payload: {exc}") from exc


class HttpStoryEngine(_BaseHttpAdapter):
    def beats(self, puzzle: PuzzleBrief) -> list[str]:
        payload = self._json(
            "POST", "/v1/story/beats", body=puzzle.model_dump(mode="json")
        )
        raw = payload.get("beats", payload) if isinstance(payload, dict) else payload
        if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
            raise PuzzleStudioError("story beats response must be a list of strings")
        return list(raw)


class HttpEmojiMotionEngine(_BaseHttpAdapter):
    def motion_cues(self, puzzle: PuzzleBrief) -> list[str]:
        payload = self._json(
            "POST", "/v1/motion/cues", body=puzzle.model_dump(mode="json")
        )
        raw = payload.get("cues", payload) if isinstance(payload, dict) else payload
        if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
            raise PuzzleStudioError("motion cues response must be a list of strings")
        return list(raw)


class HttpChannelConsistencyEngine(_BaseHttpAdapter):
    def check(self, plan: EngagementPlan) -> ConsistencyReport:
        payload = self._json(
            "POST", "/v1/consistency/check", body=plan.model_dump(mode="json")
        )
        raw = payload.get("report", payload) if isinstance(payload, dict) else payload
        try:
            return ConsistencyReport.model_validate(raw)
        except Exception as exc:
            raise PuzzleStudioError(f"invalid consistency payload: {exc}") from exc


class HttpMetadataEngine(_BaseHttpAdapter):
    def build(self, plan: EngagementPlan) -> VideoMetadata:
        payload = self._json("POST", "/v1/metadata", body=plan.model_dump(mode="json"))
        raw = payload.get("metadata", payload) if isinstance(payload, dict) else payload
        try:
            return VideoMetadata.model_validate(raw)
        except Exception as exc:
            raise PuzzleStudioError(f"invalid metadata payload: {exc}") from exc


class HttpQualityAssurance(_BaseHttpAdapter):
    def audit(self, plan: EngagementPlan, gate: QualityGateReport) -> ConsistencyReport:
        payload = self._json(
            "POST",
            "/v1/qa/audit",
            body={
                "plan": plan.model_dump(mode="json"),
                "gate": gate.model_dump(mode="json"),
            },
        )
        raw = payload.get("report", payload) if isinstance(payload, dict) else payload
        try:
            return ConsistencyReport.model_validate(raw)
        except Exception as exc:
            raise PuzzleStudioError(f"invalid QA payload: {exc}") from exc


class HttpVideoEngine(_BaseHttpAdapter):
    def render(self, plan: EngagementPlan) -> RenderResult:
        payload = self._json(
            "POST", "/v1/videos/render", body=plan.model_dump(mode="json")
        )
        raw = payload.get("render", payload) if isinstance(payload, dict) else payload
        try:
            return RenderResult.model_validate(raw)
        except Exception as exc:
            raise PuzzleStudioError(f"invalid render payload: {exc}") from exc


def build_http_adapters(
    settings: PuzzleStudioSettings,
    *,
    http: HttpClient | None = None,
    ledger: VerificationLedger | None = None,
) -> HttpPuzzleStudioAdapters:
    client = http or UrllibHttpClient(timeout=settings.timeout_s)
    return HttpPuzzleStudioAdapters(
        puzzle=HttpPuzzleIntelligenceEngine(settings, http=client, ledger=ledger),
        hooks=HttpHookIntelligenceEngine(settings, http=client),
        story=HttpStoryEngine(settings, http=client),
        motion=HttpEmojiMotionEngine(settings, http=client),
        consistency=HttpChannelConsistencyEngine(settings, http=client),
        metadata=HttpMetadataEngine(settings, http=client),
        qa=HttpQualityAssurance(settings, http=client),
        video=HttpVideoEngine(settings, http=client),
    )
