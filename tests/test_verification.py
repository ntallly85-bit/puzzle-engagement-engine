from __future__ import annotations

import os

import pytest

from engagement_engine.integrations.defaults import StaticPuzzleCatalog
from engagement_engine.models import DebateBrief, ExtraPuzzleBrief
from engagement_engine.samples import SAMPLE_PUZZLE
from engagement_engine.verification import (
    StructuralPuzzleVerifier,
    VerificationLedger,
    VerificationRecord,
    puzzle_digest,
)


def test_structural_verifier_accepts_sample_with_evidence():
    verification = StructuralPuzzleVerifier().verify(SAMPLE_PUZZLE)
    assert verification.verified
    assert verification.verifier == "structural-v1"
    assert "answer_in_options" in verification.evidence["checks"]
    assert verification.puzzle_digest == puzzle_digest(SAMPLE_PUZZLE)
    assert set(verification.verified_answers) == {"٩", "9"}


def test_structural_verifier_rejects_unapproved_puzzle():
    puzzle = SAMPLE_PUZZLE.model_copy(update={"solution_verified": False})
    verification = StructuralPuzzleVerifier().verify(puzzle)
    assert not verification.verified
    assert "catalog_approval_missing" in verification.reason
    assert verification.verified_answers == []


def test_structural_verifier_can_trust_its_own_checks():
    puzzle = SAMPLE_PUZZLE.model_copy(update={"solution_verified": False})
    verification = StructuralPuzzleVerifier(require_catalog_approval=False).verify(
        puzzle
    )
    assert verification.verified


@pytest.mark.parametrize(
    "update, expected",
    [
        ({"answer": "٧", "accepted_answers": ["٧"]}, "answer_not_in_options"),
        ({"options": ["٢", "٢", "٩", "١٠"]}, "duplicate_options"),
        (
            {"options": ["٢", "٤", "٦", "٩", "١٠"]},
            "too_many_options",
        ),
        (
            {"has_multiple_valid_answers": True, "accepted_answers": ["٩"]},
            "multiple_answers_not_acknowledged",
        ),
        ({"ambiguities": ["could also be 10"]}, "unresolved_ambiguity"),
    ],
)
def test_structural_verifier_rejects_invalid_answers(update, expected):
    puzzle = SAMPLE_PUZZLE.model_copy(update=update)
    verification = StructuralPuzzleVerifier().verify(puzzle)
    assert not verification.verified
    assert expected in verification.reason


def test_structural_verifier_rejects_extra_and_debate():
    extra = ExtraPuzzleBrief(
        text="سؤال", options=["١", "٢"], answer="١", verified=False
    )
    puzzle = SAMPLE_PUZZLE.model_copy(update={"extra_puzzle": extra})
    assert "extra_puzzle_unverified" in StructuralPuzzleVerifier().verify(puzzle).reason

    extra = ExtraPuzzleBrief(text="سؤال", options=["١", "١"], answer="١", verified=True)
    puzzle = SAMPLE_PUZZLE.model_copy(update={"extra_puzzle": extra})
    assert "extra_duplicate_options" in StructuralPuzzleVerifier().verify(puzzle).reason

    debate = DebateBrief(
        description="خدعة",
        fair=False,
        solvable=True,
        answer_verified=False,
        misleading=True,
        intentional_wrong_solution=True,
    )
    puzzle = SAMPLE_PUZZLE.model_copy(update={"debate": debate})
    reason = StructuralPuzzleVerifier().verify(puzzle).reason
    for item in (
        "debate_not_fair",
        "debate_answer_unverified",
        "debate_misleading",
        "debate_intentionally_wrong",
    ):
        assert item in reason


def test_verification_ledger_signs_and_detects_tampering(tmp_path):
    ledger = VerificationLedger(tmp_path)
    verification = ledger.record(
        SAMPLE_PUZZLE, StructuralPuzzleVerifier().verify(SAMPLE_PUZZLE)
    )
    assert verification.signature
    records = ledger.records()
    assert len(records) == 1
    assert ledger.verify_record(records[0])
    assert os.stat(tmp_path / "verification" / "key").st_mode & 0o777 == 0o600

    raw = records[0].model_dump(mode="json")
    raw["reason"] = "tampered"
    tampered = VerificationRecord.model_validate(raw)
    assert not ledger.verify_record(tampered)


def test_verification_ledger_rejects_short_key(tmp_path):
    key = tmp_path / "verification" / "key"
    key.parent.mkdir(parents=True)
    key.write_bytes(b"short")
    with pytest.raises(Exception, match="too short"):
        VerificationLedger(tmp_path).record(
            SAMPLE_PUZZLE, StructuralPuzzleVerifier().verify(SAMPLE_PUZZLE)
        )


def test_static_catalog_records_verification(tmp_path):
    ledger = VerificationLedger(tmp_path)
    catalog = StaticPuzzleCatalog([SAMPLE_PUZZLE], ledger=ledger)
    verification = catalog.verify_solution(SAMPLE_PUZZLE)
    assert verification.verified
    assert verification.signature
    assert catalog.get_puzzle(SAMPLE_PUZZLE.puzzle_id) is SAMPLE_PUZZLE
    with pytest.raises(Exception, match="unknown puzzle"):
        catalog.get_puzzle("missing")


def test_puzzle_digest_is_deterministic_and_sensitive():
    assert puzzle_digest(SAMPLE_PUZZLE) == puzzle_digest(SAMPLE_PUZZLE.model_copy())
    changed = SAMPLE_PUZZLE.model_copy(update={"answer": "١٠"})
    assert puzzle_digest(SAMPLE_PUZZLE) != puzzle_digest(changed)


def test_multiple_valid_answers_are_accepted_when_declared():
    puzzle = SAMPLE_PUZZLE.model_copy(
        update={
            "options": ["٢", "٤", "٩", "١٠"],
            "accepted_answers": ["٩", "١٠"],
            "has_multiple_valid_answers": True,
        }
    )
    verification = StructuralPuzzleVerifier().verify(puzzle)
    assert verification.verified
    assert "multiple_valid_answers_acknowledged" in verification.evidence["checks"]

    undeclared = puzzle.model_copy(update={"has_multiple_valid_answers": False})
    rejected = StructuralPuzzleVerifier().verify(undeclared)
    assert not rejected.verified
    assert "multiple_options_match_accepted_answers" in rejected.reason
