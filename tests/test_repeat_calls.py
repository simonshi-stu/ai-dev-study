"""重复检测和工具循环之间的接口。"""
import json

from common.llm import ChatResult, ToolCall
from sqlagent import agent

class Trace:
    def __init__(self):
        self.records = []

    def step(self, kind, name, input=None, output=None, **kwargs):
        self.records.append((kind, name, input, output))


def test_repeat_reuses_result_without_running_again(monkeypatch):
    calls = []

    def execute(call, ctx):
        calls.append(call)
        return {"role": "tool", "tool_call_id": call["id"],
                "content": json.dumps({"ok": True, "rows": [{"n": 1}]})}

    monkeypatch.setattr(agent, "execute_tool_call", execute)
    trace = Trace()
    first = ToolCall("one", "run_sql", {"sql": "SELECT 1"})
    second = ToolCall("two", "run_sql", {"sql": "SELECT 1"})
    messages = [agent.assistant_tool_message(ChatResult("", [first]))]
    assert agent.append_tool_result(messages, trace, first, None)["ok"]
    messages.append(agent.assistant_tool_message(ChatResult("", [second])))
    result = agent.append_tool_result(messages, trace, second, None)
    assert result == {"ok": True, "rows": [{"n": 1}], "note": "结果和上次相同"}
    assert len(calls) == 1
    assert messages[-1]["tool_call_id"] == "two"
    assert len(trace.records) == 2
    third = ToolCall("three", "run_sql", {"sql": "SELECT 1"})
    messages.append(agent.assistant_tool_message(ChatResult("", [third])))
    result = agent.append_tool_result(messages, trace, third, None)
    assert not result["ok"]
    assert result["error"]
    assert len(calls) == 1
    assert messages[-1]["tool_call_id"] == "three"
    assert len(trace.records) == 3


def test_different_arguments_are_not_repeats(monkeypatch):
    """同名工具、参数不同就不算重复，仍然执行。"""
    calls = []
    monkeypatch.setattr(agent, "execute_tool_call", lambda call, ctx: calls.append(call) or {
        "role": "tool", "tool_call_id": call["id"], "content": '{"ok": true}'})
    first = ToolCall("one", "run_sql", {"sql": "SELECT 1"})
    second = ToolCall("two", "run_sql", {"sql": "SELECT 2"})
    messages = [agent.assistant_tool_message(ChatResult("", [first]))]
    agent.append_tool_result(messages, Trace(), first, None)
    messages.append(agent.assistant_tool_message(ChatResult("", [second])))
    assert agent.append_tool_result(messages, Trace(), second, None)["ok"]
    assert len(calls) == 2


def test_repeated_schema_lookup_keeps_schema(monkeypatch):
    """重复查看同一张表时复用上次结果，表结构不被压缩掉。"""
    from sqlagent import memory

    messages = [{"role": "user", "content": "查询虚拟学校"}]
    events = [{"name": "list_tables", "input": {}, "output": {"tables": ["schools", "satscores"]}}]
    events.extend({"name": "describe_table", "input": {"name": name},
                   "output": {"columns": [{"name": col}]}}
                  for name, col in [("schools", "County"), ("satscores", "cds"), ("schools", "")])

    # 离线回放只验证消息内容，不加载向量模型的分词器。
    monkeypatch.setattr(memory, "message_tokens", lambda m: len(json.dumps(m)) // 3 + 1)
    executions = []

    def execute(call, ctx):
        executions.append(call)
        return {"role": "tool", "tool_call_id": call["id"],
                "content": json.dumps(events[int(call["id"])]["output"])}

    monkeypatch.setattr(agent, "execute_tool_call", execute)
    for i, event in enumerate(events):
        call = ToolCall(str(i), event["name"], event["input"])
        messages.append(agent.assistant_tool_message(ChatResult("", [call])))
        result = agent.append_tool_result(messages, Trace(), call, None)
        if i >= 2:
            sent = memory.prepare_messages(messages, 6000)
            schema = next(m for m in sent if m.get("tool_call_id") == "1")
            assert json.loads(schema["content"]) == events[1]["output"]
    assert result == {**events[1]["output"], "note": "结果和上次相同"}
    assert len(executions) == 3


def test_reused_id_keeps_latest_request_paired_after_pruning(monkeypatch):
    from sqlagent import memory

    monkeypatch.setattr(memory, "message_tokens", lambda m: 1)
    monkeypatch.setattr(agent, "execute_tool_call", lambda call, ctx: {
        "role": "tool", "tool_call_id": call["id"], "content": '{"tables": []}'})
    messages = [{"role": "user", "content": "q"}]
    for _ in range(2):
        call = ToolCall("same", "list_tables", {})
        messages.append(agent.assistant_tool_message(ChatResult("", [call])))
        result = agent.append_tool_result(messages, Trace(), call, None)
    assert result["note"] == "结果和上次相同"
    kept = memory.prune_exchanges(messages, 3)
    assert [m["role"] for m in kept] == ["user", "assistant", "tool"]
    assert kept[1]["tool_calls"][0]["id"] == kept[2]["tool_call_id"] != "same"


def test_repeated_examples_keep_list_payload(monkeypatch):
    monkeypatch.setattr(agent, "execute_tool_call", lambda call, ctx: {
        "role": "tool", "tool_call_id": call["id"], "content": "[]"})
    messages = []
    for i in range(2):
        call = ToolCall(str(i), "recall_examples", {"question": "q"})
        messages.append(agent.assistant_tool_message(ChatResult("", [call])))
        result = agent.append_tool_result(messages, Trace(), call, None)
    assert result == {"result": [], "note": "结果和上次相同"}
