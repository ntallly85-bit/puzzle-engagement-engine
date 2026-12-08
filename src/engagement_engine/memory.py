"""Channel memory used to rotate copy and keep an auditable plan history."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

from .models import EngagementPlan, StrictModel, utcnow
from .storage import JsonFileStore


class MemoryEntry(StrictModel):
    plan_id: str
    puzzle_type: str
    hook_text: str
    share_text: str
    comment_text: str
    ending_type: str
    recorded_at: str


class ChannelMemory(Protocol):
    def recent_share_phrases(self, channel_id: str, limit: int = 8) -> list[str]: ...

    def recent_comment_phrases(self, channel_id: str, limit: int = 8) -> list[str]: ...

    def recent_hook_texts(self, channel_id: str, limit: int = 8) -> list[str]: ...

    def record_plan(self, plan: EngagementPlan) -> None: ...


class NullChannelMemory:
    """Memory that remembers nothing; useful for one-off renders and tests."""

    def recent_share_phrases(self, channel_id: str, limit: int = 8) -> list[str]:
        return []

    def recent_comment_phrases(self, channel_id: str, limit: int = 8) -> list[str]:
        return []

    def recent_hook_texts(self, channel_id: str, limit: int = 8) -> list[str]:
        return []

    def record_plan(self, plan: EngagementPlan) -> None:
        return None


class LocalChannelMemory:
    """File-backed channel memory under ``data_dir/channel_memory``."""

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self._cache: dict[str, list[MemoryEntry]] = {}

    def _path(self, channel_id: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", channel_id) or "channel"
        return self.data_dir / "channel_memory" / f"{safe}.json"

    def _entries(self, channel_id: str) -> list[MemoryEntry]:
        if channel_id not in self._cache:
            raw = JsonFileStore(self._path(channel_id)).read({"entries": []})
            self._cache[channel_id] = [
                MemoryEntry.model_validate(item) for item in raw.get("entries", [])
            ]
        return self._cache[channel_id]

    def _recent(self, channel_id: str, field: str, limit: int) -> list[str]:
        entries = self._entries(channel_id)
        return [getattr(entry, field) for entry in reversed(entries)][:limit]

    def recent_share_phrases(self, channel_id: str, limit: int = 8) -> list[str]:
        return self._recent(channel_id, "share_text", limit)

    def recent_comment_phrases(self, channel_id: str, limit: int = 8) -> list[str]:
        return self._recent(channel_id, "comment_text", limit)

    def recent_hook_texts(self, channel_id: str, limit: int = 8) -> list[str]:
        return self._recent(channel_id, "hook_text", limit)

    def record_plan(self, plan: EngagementPlan) -> None:
        entries = self._entries(plan.channel_id)
        entry = MemoryEntry(
            plan_id=plan.plan_id,
            puzzle_type=plan.puzzle_type,
            hook_text=plan.hook.text,
            share_text=plan.share_trigger.text,
            comment_text=plan.comment_prompt.text,
            ending_type=str(plan.metadata.get("ending_type", "solution_only")),
            recorded_at=utcnow().isoformat(),
        )
        entries.append(entry)
        JsonFileStore(self._path(plan.channel_id)).write(
            {
                "channel_id": plan.channel_id,
                "entries": [e.model_dump() for e in entries],
            }
        )


class InMemoryChannelMemory(NullChannelMemory):
    """Non-persistent memory used by the demo and by tests."""

    def __init__(self) -> None:
        self.entries: list[MemoryEntry] = []

    def _recent(self, field: str, limit: int) -> list[str]:
        return [getattr(entry, field) for entry in reversed(self.entries)][:limit]

    def recent_share_phrases(self, channel_id: str, limit: int = 8) -> list[str]:
        return self._recent("share_text", limit)

    def recent_comment_phrases(self, channel_id: str, limit: int = 8) -> list[str]:
        return self._recent("comment_text", limit)

    def recent_hook_texts(self, channel_id: str, limit: int = 8) -> list[str]:
        return self._recent("hook_text", limit)

    def record_plan(self, plan: EngagementPlan) -> None:
        self.entries.append(
            MemoryEntry(
                plan_id=plan.plan_id,
                puzzle_type=plan.puzzle_type,
                hook_text=plan.hook.text,
                share_text=plan.share_trigger.text,
                comment_text=plan.comment_prompt.text,
                ending_type=str(plan.metadata.get("ending_type", "solution_only")),
                recorded_at=utcnow().isoformat(),
            )
        )
