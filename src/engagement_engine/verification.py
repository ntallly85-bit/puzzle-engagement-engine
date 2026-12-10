"""Fail-closed puzzle verification with a signed, auditable ledger.

A puzzle is never rendered just because a caller says it is verified. The
structural verifier checks the answer against the presented options, validates
extra puzzles and rejects unfair debate setups. The production HTTP adapter can
replace it with an authoritative external verifier; the ledger records either
result with an HMAC signature so later audits can detect tampering.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from .errors import EngagementEngineError
from .models import PuzzleBrief, SolutionVerification, StrictModel
from .storage import JsonlStore


class VerificationError(EngagementEngineError):
    """Verification evidence is malformed or the ledger entry is invalid."""


class PuzzleVerifier(Protocol):
    def verify(self, puzzle: PuzzleBrief) -> SolutionVerification: ...


def puzzle_digest(puzzle: PuzzleBrief) -> str:
    payload = json.dumps(
        puzzle.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class StructuralPuzzleVerifier:
    """Checks the invariants that can be proven from the puzzle brief itself."""

    def __init__(
        self,
        *,
        require_catalog_approval: bool = True,
        require_verified_extra: bool = True,
    ) -> None:
        self.require_catalog_approval = require_catalog_approval
        self.require_verified_extra = require_verified_extra

    def verify(self, puzzle: PuzzleBrief) -> SolutionVerification:
        issues: list[str] = []
        checks: list[str] = []

        if self.require_catalog_approval and not puzzle.solution_verified:
            issues.append("catalog_approval_missing")
        else:
            checks.append("catalog_approval")

        accepted = list(dict.fromkeys([puzzle.answer, *puzzle.accepted_answers]))
        if not accepted:
            issues.append("accepted_answer_missing")
        else:
            checks.append("accepted_answer_present")

        options = list(puzzle.options)
        if options:
            if len(options) > 4:
                issues.append("too_many_options")
            if len(set(options)) != len(options):
                issues.append("duplicate_options")
            matches = [answer for answer in accepted if answer in options]
            if not matches:
                issues.append("answer_not_in_options")
            elif len(matches) > 1 and not puzzle.has_multiple_valid_answers:
                issues.append("multiple_options_match_accepted_answers")
            else:
                checks.append("answer_in_options")
                if len(matches) > 1:
                    checks.append("multiple_valid_answers_acknowledged")

        if puzzle.has_multiple_valid_answers and len(accepted) < 2:
            issues.append("multiple_answers_not_acknowledged")
        if puzzle.ambiguities and not puzzle.has_multiple_valid_answers:
            issues.append("unresolved_ambiguity")

        if puzzle.extra_puzzle is not None:
            extra = puzzle.extra_puzzle
            if self.require_verified_extra and not extra.verified:
                issues.append("extra_puzzle_unverified")
            if extra.options:
                if extra.answer not in extra.options:
                    issues.append("extra_answer_not_in_options")
                if len(set(extra.options)) != len(extra.options):
                    issues.append("extra_duplicate_options")
            checks.append("extra_puzzle_structure")

        if puzzle.debate is not None:
            debate = puzzle.debate
            if not debate.fair:
                issues.append("debate_not_fair")
            if not debate.solvable:
                issues.append("debate_not_solvable")
            if not debate.answer_verified:
                issues.append("debate_answer_unverified")
            if debate.misleading:
                issues.append("debate_misleading")
            if debate.intentional_wrong_solution:
                issues.append("debate_intentionally_wrong")
            if debate.multiple_valid_answers and len(debate.accepted_answers) < 2:
                issues.append("debate_multiple_answers_not_acknowledged")
            checks.append("debate_fairness")

        reason = "structural verification passed" if not issues else ", ".join(issues)
        return SolutionVerification(
            verified=not issues,
            reason=reason,
            verified_answers=accepted if not issues else [],
            verifier="structural-v1",
            evidence={
                "checks": checks,
                "issues": issues,
                "answer": puzzle.answer,
                "option_count": len(options),
                "accepted_answers": accepted,
            },
            puzzle_digest=puzzle_digest(puzzle),
        )


class VerificationRecord(StrictModel):
    puzzle_id: str
    puzzle_digest: str
    verifier: str
    verified: bool
    reason: str
    verified_answers: list[str]
    evidence: dict[str, Any]
    verified_at: datetime
    signature: str


class VerificationLedger:
    """Append/upsert signed verification evidence.

    The HMAC key is generated once under ``verification/key`` with mode 0600.
    A missing key is created locally; it is never committed or logged.
    """

    def __init__(
        self,
        data_dir: str | Path,
        *,
        key_path: str | Path | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.store = JsonlStore(self.data_dir / "verification" / "ledger.jsonl")
        self.key_path = (
            Path(key_path)
            if key_path is not None
            else self.data_dir / "verification" / "key"
        )
        self._key: bytes | None = None

    def record(
        self, puzzle: PuzzleBrief, verification: SolutionVerification
    ) -> SolutionVerification:
        payload = verification.model_dump(mode="json")
        payload["puzzle_id"] = puzzle.puzzle_id
        payload["puzzle_digest"] = puzzle_digest(puzzle)
        payload.pop("signature", None)
        signature = self._sign(payload)
        record = VerificationRecord(
            puzzle_id=puzzle.puzzle_id,
            puzzle_digest=payload["puzzle_digest"],
            verifier=verification.verifier,
            verified=verification.verified,
            reason=verification.reason,
            verified_answers=verification.verified_answers,
            evidence=verification.evidence,
            verified_at=verification.verified_at,
            signature=signature,
        )
        self.store.upsert(record.model_dump(mode="json"), key="puzzle_digest")
        return verification.model_copy(
            update={
                "puzzle_digest": payload["puzzle_digest"],
                "signature": signature,
            }
        )

    def records(self) -> list[VerificationRecord]:
        return [
            VerificationRecord.model_validate(item) for item in self.store.read_all()
        ]

    def verify_record(self, record: VerificationRecord) -> bool:
        payload = record.model_dump(mode="json")
        signature = payload.pop("signature")
        return hmac.compare_digest(signature, self._sign(payload))

    def _sign(self, payload: dict[str, Any]) -> str:
        key = self._get_key()
        canonical = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hmac.new(key, canonical, hashlib.sha256).hexdigest()

    def _get_key(self) -> bytes:
        if self._key is None:
            if self.key_path.exists():
                self._key = self.key_path.read_bytes()
                if len(self._key) < 32:
                    raise VerificationError(
                        f"verification key is too short: {self.key_path}"
                    )
            else:
                self.key_path.parent.mkdir(parents=True, exist_ok=True)
                self._key = secrets.token_bytes(32)
                temporary = self.key_path.with_suffix(".tmp")
                temporary.write_bytes(self._key)
                os.chmod(temporary, 0o600)
                os.replace(temporary, self.key_path)
        return self._key
