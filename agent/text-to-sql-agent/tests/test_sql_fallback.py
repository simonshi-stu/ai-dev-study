"""收尾时的 SQL 提取、缺表反馈和兜底。"""
import sqlite3

import pytest

from common import llm
from common.trace import read_trace
from sqlagent import agent, db, memory

def test_sql_argument_only():
    marker = ('<｜｜DSML｜｜ invoke name="run_sql">'
              '<｜｜DSML｜｜ parameter name="note">SELECT wrong</｜｜DSML｜｜ parameter>'
              '<｜｜DSML｜｜ parameter name="sql" string="true">SELECT 2 &lt; 3</｜｜DSML｜｜ parameter>')
    assert agent.final_query(marker) == "SELECT 2 < 3"
    assert agent.final_query('<tool_call>{"arguments":{"sql":"SELECT 7"}}</tool_call>') == "SELECT 7"
    assert not agent.final_query('<tool_call>{"arguments":{"name":"SELECT 7"}}</tool_call>')


@pytest.fixture
def database(monkeypatch):
    def connect(_):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE cards (id INTEGER)")
        conn.execute("CREATE TABLE sets (id INTEGER)")
        return conn

    monkeypatch.setattr(db, "database_path", lambda _: ":memory:")
    monkeypatch.setattr(db, "open_readonly", connect)
    return connect


def test_missing_table_feedback(database):
    conn = database(None)
    try:
        error = db.run_readonly(conn, "SELECT * FROM printings").error
        assert "no such table: printings" in error and "cards、sets" in error
        assert "现有表名" not in db.run_readonly(conn, "SELECT wrong FROM cards").error
    finally:
        conn.close()


def test_empty_answers_fall_back_to_the_baseline_once(database, monkeypatch):
    """两次收尾都提取不到 SQL 时，只补一次基线请求，并标明是兜底结果。"""
    monkeypatch.setattr(memory, "message_tokens", lambda m: 1)
    finals = []

    def chat(messages, *, tools=None, temperature=0.0):
        if tools:
            return llm.ChatResult("我不确定。")
        if "工具已不可用" in messages[0]["content"]:
            finals.append(messages[0]["content"])
            return llm.ChatResult("无法回答")
        assert "CREATE TABLE cards" in messages[1]["content"]
        return llm.ChatResult("SELECT count(*) AS n FROM cards")

    monkeypatch.setattr(llm, "chat", chat)
    result = agent.run_agent("有多少张卡？", "fixture", 10)
    assert result.fallback == "baseline" and result.rows == [{"n": 0}]
    assert len(finals) == 2 and "未提取到 SQL" in finals[1]
    assert sum(e["name"] == "baseline" for e in read_trace(result.run_id)) == 1
