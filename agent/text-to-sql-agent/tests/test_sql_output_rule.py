"""核对基线实际发送的答案格式要求。"""
import sqlite3
from types import SimpleNamespace

from sqlagent import baseline, agent


def test_baseline_asks_only_for_requested_columns(monkeypatch):
    sent = []
    monkeypatch.setattr(baseline.db, "database_path", lambda _: ":memory:")
    monkeypatch.setattr(baseline.db, "open_readonly", lambda _: sqlite3.connect(":memory:"))
    monkeypatch.setattr(baseline.db, "schema_text", lambda _: "books(id)")
    monkeypatch.setattr(baseline.llm, "chat", lambda messages, **kw:
                        sent.extend(messages) or SimpleNamespace(text="SELECT COUNT(*) FROM books"))
    baseline.generate_baseline("有多少本书？", "fixture")
    prompt = sent[0]["content"]
    assert baseline.OUTPUT_RULE in prompt and baseline.OUTPUT_RULE in agent.AGENT_PROMPT
    assert "只返回题目问的列" in prompt and "只返回一个值" in prompt


def test_trace_counts_submission_separately_from_attempts(monkeypatch):
    from scripts import evaluate_sql as ev
    monkeypatch.setattr(agent, "run_agent", lambda *a, **kw:
                        SimpleNamespace(sql="SELECT 1", steps=1, run_id="mock"))
    for success in (False, True):
        events = [{"kind": "llm"}, {"kind": "tool", "name": "submit_sql", "output": {"ok": success}}]
        monkeypatch.setattr(ev, "read_trace", lambda _: events)
        traces = {}
        ev.agent_answer({"question": "q", "db_id": "d", "id": "1"}, 10, traces)
        assert traces["1"]["submit_called"]
        assert traces["1"]["submitted"] == success
