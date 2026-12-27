"""轨迹记录的是每次模型实际收到的消息统计。"""
import copy
import json
import sqlite3

import pytest

from common.llm import ChatResult, ToolCall, Usage
from common.trace import read_trace
from sqlagent import agent, db, memory

@pytest.mark.parametrize("preparation", ["within_budget", "trim"])
def test_trace_records_prepared_messages_for_each_call(monkeypatch, preparation):
    monkeypatch.setattr(db, "database_path", lambda _: ":memory:")
    monkeypatch.setattr(db, "open_readonly", lambda _: sqlite3.connect(":memory:"))
    monkeypatch.setattr(agent, "is_repeat", lambda call, previous: False)
    monkeypatch.setattr(agent, "execute_tool_call", lambda call, ctx: {
        "role": "tool", "tool_call_id": call["id"],
        "content": json.dumps({"ok": True, "rows": [{"value": "x" * 500}]}),
    })
    monkeypatch.setattr(memory, "message_tokens",
                        lambda message: len(json.dumps(message, ensure_ascii=False, sort_keys=True)))
    monkeypatch.setenv("SQLAGENT_MESSAGE_BUDGET_TOKENS", "100000")
    if preparation == "trim":
        # 模拟一次移除旧轮，检查条数确实来自传给 chat 的列表。
        monkeypatch.setattr(memory, "prepare_messages", lambda messages: messages[:2])

    calls = []

    def fake_chat(messages, *, tools):
        calls.append(copy.deepcopy(messages))
        if len(calls) < 3:
            call = ToolCall(str(len(calls)), "list_tables", {})
            return ChatResult("", [call], Usage(100 + len(calls), 10))
        return ChatResult("完成", [ToolCall("3", "submit_sql", {"sql": "SELECT 1"})], Usage(103, 10))

    monkeypatch.setattr(agent.llm, "chat", fake_chat)
    result = agent.run_agent("查询", "fixture")
    records = [row for row in read_trace(result.run_id) if row["kind"] == "llm"]

    assert len(records) == len(calls) == 3
    for record, sent in zip(records, calls):
        assert record["sent_messages"] == {
            "count": len(sent),
            "estimated_tokens": sum(memory.message_tokens(message) for message in sent),
        }
        assert record["usage"]["input_tokens"] >= 101
        assert record["usage"]["input_tokens"] != record["sent_messages"]["estimated_tokens"]
    assert len(records[-1]["input"]) == 6
    if preparation == "trim":
        assert records[-1]["sent_messages"]["count"] == 2
    else:
        assert records[-1]["input"] == calls[-1]
        assert json.loads(calls[-1][3]["content"])["rows"] == [{"value": "x" * 500}]
