"""submit_sql 交卷协议和收尾重试。"""
import sqlite3

import pytest

from common import llm
from common.trace import read_trace
from sqlagent import agent, baseline, db, memory
from sqlagent.types import ToolResult

@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNS_DIR", str(tmp_path))
    monkeypatch.setattr(db, "database_path", lambda _: ":memory:")
    monkeypatch.setattr(db, "open_readonly", lambda _: sqlite3.connect(":memory:"))
    monkeypatch.setattr(memory, "message_tokens", lambda _: 1)

    def execute(conn, sql):
        try:
            return ToolResult(True, [{"n": conn.execute(sql).fetchone()[0]}], 1)
        except sqlite3.Error as error:
            return ToolResult(False, error=str(error))

    monkeypatch.setattr(db, "run_readonly", execute)
    return agent.run_agent


def test_submit_error_then_corrected_submission(run, monkeypatch):
    def chat(messages, *, tools):
        assert baseline.OUTPUT_RULE in messages[0]["content"]
        assert any(t["function"]["name"] == "submit_sql" for t in tools)
        if len(messages) == 2:
            sql = "SELECT missing"
        else:
            assert "no such column" in messages[-1]["content"]
            sql = "SELECT 42"
        return llm.ChatResult("", [llm.ToolCall(str(len(messages)), "submit_sql", {"sql": sql})])

    monkeypatch.setattr(llm, "chat", chat)
    result = run("q", "fixture")
    assert (result.steps, result.sql, result.rows) == (2, "SELECT 42", [{"n": 42}])
    assert [e["output"]["ok"] for e in read_trace(result.run_id)
            if e["name"] == "submit_sql"] == [False, True]


def test_failed_final_retries_once_and_preserves_last_success(run, monkeypatch):
    def chat(messages, *, tools):
        if tools:
            return llm.ChatResult("", [llm.ToolCall("q", "run_sql", {"sql": "SELECT 3"})])
        return llm.ChatResult("SELECT missing")

    monkeypatch.setattr(llm, "chat", chat)
    result = run("q", "fixture", 1)
    assert result.sql == "SELECT 3" and result.rows == [{"n": 3}]
    finals = [e for e in read_trace(result.run_id) if e["name"] == "final_sql"]
    assert len(finals) == 2
    assert "no such column" in finals[1]["input"][0]["content"]
