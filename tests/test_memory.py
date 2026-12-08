from __future__ import annotations

from engagement_engine.memory import InMemoryChannelMemory, LocalChannelMemory


def test_local_memory_records_plan_and_returns_newest_first(tmp_path, plan):
    memory = LocalChannelMemory(tmp_path)
    memory.record_plan(plan)
    assert memory.recent_share_phrases(plan.channel_id) == [plan.share_trigger.text]
    assert memory.recent_comment_phrases(plan.channel_id) == [plan.comment_prompt.text]
    assert memory.recent_hook_texts(plan.channel_id) == [plan.hook.text]


def test_local_memory_persists_across_instances(tmp_path, plan):
    LocalChannelMemory(tmp_path).record_plan(plan)
    fresh = LocalChannelMemory(tmp_path)
    assert fresh.recent_share_phrases(plan.channel_id)[0] == plan.share_trigger.text


def test_local_memory_sanitizes_channel_file_name(tmp_path, plan):
    plan.channel_id = "قناة تجريبية/2026"
    memory = LocalChannelMemory(tmp_path)
    memory.record_plan(plan)
    files = list((tmp_path / "channel_memory").glob("*.json"))
    assert len(files) == 1
    assert "/" not in files[0].name


def test_in_memory_memory_keeps_order(plan):
    memory = InMemoryChannelMemory()
    memory.record_plan(plan)
    second = plan.model_copy(deep=True)
    second.share_trigger.text = "دعوة مختلفة تماماً"
    memory.record_plan(second)
    assert memory.recent_share_phrases(plan.channel_id)[0] == second.share_trigger.text
