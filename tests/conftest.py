from __future__ import annotations

import pytest

from engagement_engine.config import EngagementConfig
from engagement_engine.memory import InMemoryChannelMemory
from engagement_engine.models import EngagementPlan, PlannerOptions
from engagement_engine.planner import EngagementPlanner
from engagement_engine.samples import SAMPLE_PUZZLE


@pytest.fixture
def config() -> EngagementConfig:
    return EngagementConfig()


@pytest.fixture
def puzzle():
    return SAMPLE_PUZZLE.model_copy(deep=True)


@pytest.fixture
def memory() -> InMemoryChannelMemory:
    return InMemoryChannelMemory()


@pytest.fixture
def planner(config, memory) -> EngagementPlanner:
    return EngagementPlanner(
        config=config,
        memory=memory,
        id_factory=lambda: "plan-test",
    )


@pytest.fixture
def plan(planner, puzzle) -> EngagementPlan:
    return planner.plan(
        puzzle,
        PlannerOptions(include_extra_puzzle=True, include_debate=True),
    )
