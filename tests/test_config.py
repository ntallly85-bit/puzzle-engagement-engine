from __future__ import annotations

import pytest
from pydantic import ValidationError

from engagement_engine.config import EngagementConfig


def test_thinking_times_are_inside_configured_window():
    config = EngagementConfig()
    for difficulty in range(1, 6):
        seconds = config.thinking_time_by_difficulty[difficulty]
        assert config.thinking_min_s <= seconds <= config.thinking_max_s


def test_invalid_thinking_window_is_rejected():
    with pytest.raises(ValidationError):
        EngagementConfig(thinking_min_s=6, thinking_max_s=5)


def test_unknown_blocking_check_is_rejected():
    with pytest.raises(ValidationError):
        EngagementConfig(blocking_checks=["not_a_check"])


def test_safe_zones_must_leave_room():
    with pytest.raises(ValidationError):
        EngagementConfig(safe_top_pct=0.6, safe_bottom_pct=0.6)


def test_font_minimum_by_role():
    config = EngagementConfig()
    assert config.font_min_for_role("question") == config.question_min_font_px
    assert config.font_min_for_role("caption") == config.caption_min_font_px
    assert config.font_min_for_role("unknown") == config.instruction_min_font_px
