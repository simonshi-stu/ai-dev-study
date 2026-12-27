"""本地示例库和消息裁剪的边界。"""
import copy
import json

import pytest

from sqlagent import memory

def test_example_library_missing_and_bad_format(tmp_path, monkeypatch):
    path = tmp_path / "examples.json"
    monkeypatch.setattr(memory, "EXAMPLES_PATH", path)
    assert memory.load_examples() == []
    path.write_text('{"question": "not a list"}', encoding="utf-8")
    with pytest.raises(ValueError, match="JSON 列表"):
        memory.load_examples()
    entries = [{"question": "多少本书", "sql": "SELECT COUNT(*) FROM books"}]
    path.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    assert memory.load_examples() == entries


def test_empty_example_library_does_not_load_encoder(monkeypatch):
    monkeypatch.setattr(memory, "load_examples", lambda: [])
    monkeypatch.setattr(memory.embed, "embed", lambda texts: pytest.fail("不应加载向量模型"))
    assert memory.recall_examples("问题", 3) == []


def test_summary_keeps_sql_and_row_count():
    """摘要保留 SQL、行数或错误，不是一句固定文字。"""
    call = {"role": "assistant", "tool_calls": [
        {"id": "a", "type": "function",
         "function": {"name": "run_sql", "arguments": json.dumps({"sql": "SELECT * FROM loans"})}},
        {"id": "b", "type": "function",
         "function": {"name": "run_sql", "arguments": json.dumps({"sql": "SELECT COUNT(*) FROM books"})}},
    ]}
    messages = [
        {"role": "user", "content": "查书"},
        call,
        {"role": "tool", "tool_call_id": "a",
         "content": json.dumps({"ok": True, "rows": [], "total_rows": 1000})},
        {"role": "tool", "tool_call_id": "b", "content": json.dumps({"ok": True, "rows": [{"n": 20}]})},
    ]
    before = copy.deepcopy(messages)
    output = memory.summarize_old_steps(messages)
    assert messages == before
    assert output[1] == messages[1]
    assert output[2]["tool_call_id"] == "a"
    assert output[2]["content"] == "历史结果：SELECT * FROM loans，共 1000 行"
    assert output[3] == messages[3]


def test_summary_keeps_the_error_of_an_old_step():
    call = {"role": "assistant", "tool_calls": [
        {"id": "a", "type": "function",
         "function": {"name": "run_sql", "arguments": json.dumps({"sql": "SELECT wrong FROM books"})}},
        {"id": "b", "type": "function",
         "function": {"name": "run_sql", "arguments": json.dumps({"sql": "SELECT 1"})}},
    ]}
    messages = [
        call,
        {"role": "tool", "tool_call_id": "a",
         "content": json.dumps({"ok": False, "error": "no such column: wrong"})},
        {"role": "tool", "tool_call_id": "b", "content": json.dumps({"ok": True, "rows": []})},
    ]
    output = memory.summarize_old_steps(messages)
    assert output[1]["content"] == "历史结果：SELECT wrong FROM books，出错：no such column: wrong"


def test_trim_keeps_whole_multi_tool_turn(monkeypatch):
    monkeypatch.setattr(memory, "message_tokens", lambda message: message["cost"])
    messages = [
        {"role": "system", "content": "只读", "cost": 1},
        {"role": "user", "content": "旧题", "cost": 1},
        {"role": "assistant", "content": "旧答", "cost": 1},
        {"role": "user", "content": "新题", "cost": 1},
        {"role": "assistant", "tool_calls": [{"id": "a"}, {"id": "b"}], "cost": 1},
        {"role": "tool", "tool_call_id": "a", "content": "A", "cost": 1},
        {"role": "tool", "tool_call_id": "b", "content": "B", "cost": 1},
    ]
    trim = memory.trim_messages
    assert trim(messages, 5) == [messages[0], *messages[3:]]
    with pytest.raises(ValueError, match="最新一轮"):
        trim(messages, 4)


def test_prepare_messages_sends_a_trimmed_history(monkeypatch):
    """很长的旧工具结果不会整份发给模型；最新结果保留，总长度不超过预算。"""
    monkeypatch.setattr(memory, "message_tokens",
                        lambda message: len(json.dumps(message, ensure_ascii=False)))
    huge = json.dumps({"ok": True, "rows": [{"x": "x" * 100} for _ in range(100)],
                       "total_rows": 100})
    system = {"role": "system", "content": "只读"}
    old_call = {"role": "assistant", "content": None, "tool_calls": [
        {"id": "a", "type": "function",
         "function": {"name": "run_sql", "arguments": json.dumps({"sql": "SELECT * FROM loans"})}}]}
    new_call = {"role": "assistant", "content": None, "tool_calls": [
        {"id": "b", "type": "function",
         "function": {"name": "run_sql", "arguments": json.dumps({"sql": "SELECT COUNT(*) FROM books"})}}]}
    newest = {"role": "tool", "tool_call_id": "b",
              "content": json.dumps({"ok": True, "rows": [{"n": 20}]})}
    messages = [
        system,
        {"role": "user", "content": "旧题"}, old_call,
        {"role": "tool", "tool_call_id": "a", "content": huge},
        {"role": "user", "content": "新题"}, new_call, newest,
    ]
    summary = {"role": "tool", "tool_call_id": "a",
               "content": "历史结果：SELECT * FROM loans，共 100 行"}
    budget = sum(memory.message_tokens(m) for m in
                 [system, messages[1], old_call, summary, messages[4], new_call, newest])
    prepared = memory.prepare_messages(messages, budget)
    assert sum(memory.message_tokens(m) for m in prepared) <= budget
    assert prepared[3]["content"].startswith("历史结果：")
    assert prepared[-1] == newest
    assert "x" * 100 not in json.dumps(prepared, ensure_ascii=False)


def test_prepare_messages_truncates_only_an_oversized_latest_tool_result(monkeypatch):
    monkeypatch.setattr(memory, "message_tokens",
                        lambda message: len(json.dumps(message, ensure_ascii=False)))
    messages = [
        {"role": "system", "content": "read only"},
        {"role": "user", "content": "question"},
        {"role": "assistant", "tool_calls": [{"id": "x", "type": "function",
          "function": {"name": "run_sql", "arguments": '{"sql":"SELECT 1"}'}}]},
        {"role": "tool", "tool_call_id": "x",
         "content": json.dumps({"rows": [{"value": "a" * 2000}]})},
    ]
    original = copy.deepcopy(messages)
    prepared = memory.prepare_messages(messages, budget_tokens=450)
    assert messages == original
    assert sum(memory.message_tokens(message) for message in prepared) <= 450
    assert prepared[-1]["tool_call_id"] == "x"
    truncated = json.loads(prepared[-1]["content"])
    assert truncated["truncated"] is True
    assert truncated["preview"]
    assert len(truncated["preview"]) < len(messages[-1]["content"])


def test_store_example_writes_only_after_confirmation(tmp_path, monkeypatch):
    path = tmp_path / "examples.json"
    monkeypatch.setattr(memory, "EXAMPLES_PATH", path)
    monkeypatch.setattr(memory, "should_store", lambda question, sql, result, confirmed: confirmed)
    result = {"ok": True, "rows": []}
    assert memory.store_example("查书", "SELECT 1", result, True) is True
    assert memory.store_example("查书", "SELECT 1", result, True) is False
    assert memory.store_example("查书", "SELECT 2", result, False) is False
    assert memory.load_examples(path) == [{"question": "查书", "sql": "SELECT 1"}]


def test_store_example_uses_the_read_only_rule(tmp_path, monkeypatch):
    """store_example 先问 should_store；写入语句和未确认的结果都进不了示例库。"""
    path = tmp_path / "examples.json"
    monkeypatch.setattr(memory, "EXAMPLES_PATH", path)
    ok = {"ok": True, "rows": [{"n": 20}]}
    assert memory.store_example("多少本书", "SELECT COUNT(*) FROM books", ok, True) is True
    assert memory.store_example("多少本书", "DROP TABLE books", ok, True) is False
    assert memory.store_example("多少本书", "SELECT COUNT(*) FROM books", ok, False) is False
    assert memory.store_example("多少本书", "SELECT 1", {"ok": False, "error": "错误"}, True) is False
    stored = memory.load_examples(path)
    assert stored == [{"question": "多少本书", "sql": "SELECT COUNT(*) FROM books"}]


def test_confirm_endpoint_writes_the_example(tmp_path, monkeypatch):
    from sqlagent import app

    path = tmp_path / "examples.json"
    monkeypatch.setattr(memory, "EXAMPLES_PATH", path)
    monkeypatch.setattr(memory, "should_store", lambda question, sql, result, confirmed: True)
    reply = app.confirm(app.ConfirmBody(question="多少本书", sql="SELECT 1"))
    assert reply == {"stored": True, "examples": 1}
