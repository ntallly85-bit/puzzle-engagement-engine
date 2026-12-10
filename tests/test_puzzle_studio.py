from __future__ import annotations

import pytest

from engagement_engine.engine import build_remote_engine
from engagement_engine.integrations.puzzle_studio import (
    HttpPuzzleIntelligenceEngine,
    PuzzleStudioError,
    PuzzleStudioSettings,
    build_http_adapters,
)
from engagement_engine.models import ProductionStatus
from engagement_engine.samples import SAMPLE_PUZZLE
from engagement_engine.verification import StructuralPuzzleVerifier, VerificationLedger


def _settings(server, token="secret"):
    return PuzzleStudioSettings(base_url=server.base_url, token=token)


def test_http_adapters_round_trip(live_http_server, plan, tmp_path):
    puzzle = SAMPLE_PUZZLE.model_dump(mode="json")
    verification = (
        StructuralPuzzleVerifier().verify(SAMPLE_PUZZLE).model_dump(mode="json")
    )
    live_http_server.routes[("GET", "/v1/puzzles/odd-001")] = (
        200,
        {},
        {"puzzle": puzzle},
    )
    live_http_server.routes[("POST", "/v1/puzzles/odd-001/verify")] = (
        200,
        {},
        {"verification": verification},
    )
    live_http_server.routes[("POST", "/v1/hooks")] = (
        200,
        {},
        {"hooks": [{"text": "أي رقم مختلف؟", "style": "zoom"}]},
    )
    live_http_server.routes[("POST", "/v1/story/beats")] = (
        200,
        {},
        {"beats": ["beat"]},
    )
    live_http_server.routes[("POST", "/v1/motion/cues")] = (
        200,
        {},
        {"cues": ["spark"]},
    )
    live_http_server.routes[("POST", "/v1/consistency/check")] = (
        200,
        {},
        {"report": {"passed": True, "issues": []}},
    )
    live_http_server.routes[("POST", "/v1/metadata")] = (
        200,
        {},
        {
            "metadata": {
                "title": "عنوان",
                "description": "وصف",
                "hashtags": ["#لغز"],
            }
        },
    )
    live_http_server.routes[("POST", "/v1/qa/audit")] = (
        200,
        {},
        {"report": {"passed": True, "issues": []}},
    )
    live_http_server.routes[("POST", "/v1/videos/render")] = (
        200,
        {},
        {"render": {"rendered": True, "output_path": str(tmp_path / "remote.mp4")}},
    )
    ledger = VerificationLedger(tmp_path / "ledger")
    adapters = build_http_adapters(_settings(live_http_server), ledger=ledger)
    assert adapters.puzzle.get_puzzle("odd-001").puzzle_id == "odd-001"
    result = adapters.puzzle.verify_solution(SAMPLE_PUZZLE)
    assert result.verified and result.signature
    assert adapters.hooks.propose_hooks(SAMPLE_PUZZLE)[0].text == "أي رقم مختلف؟"
    assert adapters.story.beats(SAMPLE_PUZZLE) == ["beat"]
    assert adapters.motion.motion_cues(SAMPLE_PUZZLE) == ["spark"]
    assert adapters.consistency.check(plan).passed
    assert adapters.metadata.build(plan).title == "عنوان"
    assert adapters.qa.audit(plan, _gate(plan)).passed
    assert adapters.video.render(plan).rendered
    assert all(
        request["headers"].get("Authorization") == "Bearer secret"
        for request in live_http_server.requests
    )


def _gate(plan):
    from engagement_engine.gates import EngagementQualityGate

    return EngagementQualityGate().evaluate(plan)


def test_http_adapter_validation_errors(live_http_server, plan, tmp_path):
    live_http_server.routes[("GET", "/v1/puzzles/x")] = (200, {}, {"puzzle": {}})
    adapter = HttpPuzzleIntelligenceEngine(_settings(live_http_server))
    with pytest.raises(PuzzleStudioError, match="invalid puzzle"):
        adapter.get_puzzle("x")

    live_http_server.routes[("POST", "/v1/hooks")] = (200, {}, {"hooks": "bad"})
    from engagement_engine.integrations.puzzle_studio import HttpHookIntelligenceEngine

    with pytest.raises(PuzzleStudioError, match="hooks response"):
        HttpHookIntelligenceEngine(_settings(live_http_server)).propose_hooks(
            SAMPLE_PUZZLE
        )


def test_http_adapter_rejects_bad_base_url():
    with pytest.raises(PuzzleStudioError, match="http"):
        HttpPuzzleIntelligenceEngine(PuzzleStudioSettings(base_url="ftp://x"))


def test_remote_engine_builds_and_produces(live_http_server, tmp_path):
    puzzle = SAMPLE_PUZZLE.model_dump(mode="json")
    verification = (
        StructuralPuzzleVerifier().verify(SAMPLE_PUZZLE).model_dump(mode="json")
    )
    live_http_server.routes[("GET", "/v1/puzzles/odd-001")] = (
        200,
        {},
        {"puzzle": puzzle},
    )
    live_http_server.routes[("POST", "/v1/puzzles/odd-001/verify")] = (
        200,
        {},
        {"verification": verification},
    )
    live_http_server.routes[("POST", "/v1/hooks")] = (
        200,
        {},
        {"hooks": [{"text": "أي رقم مختلف؟", "style": "zoom"}]},
    )
    live_http_server.routes[("POST", "/v1/story/beats")] = (
        200,
        {},
        {"beats": ["beat"]},
    )
    live_http_server.routes[("POST", "/v1/motion/cues")] = (
        200,
        {},
        {"cues": ["spark"]},
    )
    live_http_server.routes[("POST", "/v1/consistency/check")] = (
        200,
        {},
        {"report": {"passed": True, "issues": []}},
    )
    live_http_server.routes[("POST", "/v1/metadata")] = (
        200,
        {},
        {"metadata": {"title": "عنوان", "description": "وصف"}},
    )
    live_http_server.routes[("POST", "/v1/qa/audit")] = (
        200,
        {},
        {"report": {"passed": True, "issues": []}},
    )
    live_http_server.routes[("POST", "/v1/videos/render")] = (
        200,
        {},
        {"render": {"rendered": True, "output_path": str(tmp_path / "remote.mp4")}},
    )
    engine = build_remote_engine(_settings(live_http_server), tmp_path / "data")
    result = engine.produce("odd-001")
    assert result.status is ProductionStatus.APPROVED
    assert result.verification and result.verification.verified
    assert result.render and result.render.rendered
    assert result.metadata and result.metadata.title == "عنوان"
    assert "qa" in result.plan.metadata
