"""评测口径和评测脚本接线。"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sqlagent import eval as sql_eval
from sqlagent.types import ToolResult
from scripts import evaluate_sql

ROOT = Path(__file__).resolve().parents[1]


def fake_execute(table):
    def execute(db_id, sql):
        value = table.get(sql)
        if isinstance(value, ToolResult):
            return value
        if value is None:
            return ToolResult(False, error=f"没有登记 {sql}")
        return ToolResult(True, rows=value, total_rows=len(value))
    return execute


def test_evaluate_reports_overall_and_per_difficulty(monkeypatch):
    monkeypatch.setattr(sql_eval, "results_equal", lambda a, b: a == b)
    questions = [
        {"id": "a", "db_id": "d", "difficulty": "simple", "question": "q1", "sql": "GOLD1"},
        {"id": "b", "db_id": "d", "difficulty": "challenging", "question": "q2", "sql": "GOLD2"},
    ]
    answers = {"q1": "S1", "q2": "S2"}
    execute = fake_execute({"GOLD1": [{"n": 1}], "S1": [{"n": 1}],
                            "GOLD2": [{"n": 2}], "S2": [{"n": 3}]})
    result = sql_eval.evaluate(
        questions,
        lambda item: {"sql": answers[item["question"]], "steps": 2,
                      "input_tokens": 10, "output_tokens": 4},
        config="配置", execute=execute,
    )
    assert result["accuracy"] == 0.5
    assert result["by_difficulty"]["simple"]["accuracy"] == 1.0
    assert result["by_difficulty"]["challenging"]["accuracy"] == 0.0
    assert result["avg_steps"] == 2.0
    assert result["cost_cny"] == pytest.approx((20 * 2 + 8 * 8) / 1_000_000)
    assert [row["correct"] for row in result["questions"]] == [True, False]


def test_failed_sql_counts_as_wrong_and_keeps_the_error(monkeypatch):
    monkeypatch.setattr(sql_eval, "results_equal", lambda a, b: a == b)
    execute = fake_execute({"GOLD": [{"n": 1}],
                            "BAD": ToolResult(False, error="no such column: wrong")})
    result = sql_eval.evaluate(
        [{"id": "a", "db_id": "d", "difficulty": "simple", "question": "q", "sql": "GOLD"}],
        lambda item: "BAD", config="配置", execute=execute,
    )
    assert result["accuracy"] == 0.0
    assert result["failed_queries"] == 1
    assert result["questions"][0]["error"] == "no such column: wrong"


def test_evaluate_compares_values_with_results_equal(monkeypatch):
    seen = []

    def equals(a, b):
        seen.append((a, b))
        return True

    monkeypatch.setattr(sql_eval, "results_equal", equals)
    execute = fake_execute({"G": [{"n": 1}], "S": [{"m": 1}]})
    result = sql_eval.evaluate(
        [{"id": "a", "db_id": "d", "difficulty": "simple", "question": "q", "sql": "G"}],
        lambda item: sql_eval.SystemAnswer(sql="S", steps=1), config="配置", execute=execute,
    )
    assert result["accuracy"] == 1.0
    assert seen == [([{"m": 1}], [{"n": 1}])]


def test_evaluate_accepts_agent_result(monkeypatch):
    monkeypatch.setattr(sql_eval, "results_equal", lambda a, b: a == b)
    execute = fake_execute({"G": [{"n": 1}], "S": [{"n": 1}]})
    result = sql_eval.evaluate(
        [{"id": "a", "db_id": "d", "difficulty": "simple", "question": "q", "sql": "G"}],
        lambda item: SimpleNamespace(sql="S", steps=4), config="配置", execute=execute,
    )
    assert result["questions"][0]["steps"] == 4


def test_write_metrics_writes_one_file_per_run(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNS_DIR", str(tmp_path))
    metrics = {"data": "fixtures", "total": 3, "configs": [{"config": "基线", "accuracy": 0.5}],
               "paired": {"n": 3}}
    path = sql_eval.write_metrics(metrics, "run-1")
    assert path == tmp_path / "run-1" / "metrics.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["run"] == "run-1"
    assert stored["configs"][0]["accuracy"] == 0.5


def test_solvers_call_the_product_functions(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNS_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(evaluate_sql.baseline, "generate_baseline",
                        lambda question, db_id, trace=None: calls.append(("baseline", question)) or "SELECT 1")
    monkeypatch.setattr(evaluate_sql.agent_module, "run_agent",
                        lambda question, db_id: SimpleNamespace(sql="SELECT 2", steps=3, run_id="r"))
    monkeypatch.setattr(evaluate_sql, "usage_of", lambda run_id: (7, 3))
    item = {"question": "问题", "db_id": "d"}
    baseline_answer = evaluate_sql.baseline_answer(item)
    agent_answer = evaluate_sql.agent_answer(item)
    assert calls == [("baseline", "问题")]
    assert baseline_answer == sql_eval.SystemAnswer(sql="SELECT 1", steps=1,
                                                    input_tokens=7, output_tokens=3)
    assert agent_answer.sql == "SELECT 2"
    assert agent_answer.steps == 3
    assert agent_answer.input_tokens == 7


def test_fixture_questions_and_split_file_agree():
    questions = evaluate_sql.fixture_questions()
    ids = [item["id"] for item in questions]
    assert len(ids) == len(set(ids)) == 5
    assert all(item["db_id"] == evaluate_sql.FIXTURE_DB_ID for item in questions)
    assert {"simple", "moderate", "challenging"} <= {item["difficulty"] for item in questions}
    splits = evaluate_sql.load_splits()
    assert set(splits["tune"]) | set(splits["report"]) <= set(ids)
    assert not set(splits["tune"]) & set(splits["report"])


def test_bird_split_covers_fixed_ids_without_overlap():
    splits = evaluate_sql.load_splits(evaluate_sql.REAL_SPLITS)
    assert len(splits["tune"]) == 40 and len(splits["report"]) == 80
    assert not set(splits["tune"]) & set(splits["report"])
    assert set(splits["tune"]) | set(splits["report"]) <= {str(i) for i in range(500)}
    questions = [{"id": str(i)} for i in range(500)]
    selected = evaluate_sql.select_questions(questions, "tune", evaluate_sql.REAL_SPLITS)
    assert [item["id"] for item in selected[:20]] == sorted(splits["tune"], key=int)[:20]


def test_real_limit_is_applied_after_split(monkeypatch):
    monkeypatch.setattr(evaluate_sql.llm, "is_offline", lambda: False)
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setattr(evaluate_sql, "real_questions",
                        lambda: [{"id": str(i)} for i in range(500)])
    splits = evaluate_sql.load_splits(evaluate_sql.REAL_SPLITS)
    captured = []
    monkeypatch.setattr(evaluate_sql, "run_system",
                        lambda system, questions, *, data, max_steps: captured.extend(questions)
                        or {"accuracy": 0, "config": "baseline"})
    monkeypatch.setattr(evaluate_sql.eval_module, "write_metrics", lambda metrics, run_id: "fake")
    assert evaluate_sql.main(["--data", "real", "--with-model", "--system", "baseline",
                              "--split", "tune", "--limit", "20"]) == 0
    assert [item["id"] for item in captured] == sorted(splits["tune"], key=int)[:20]


def test_real_questions_add_evidence_only_when_present(tmp_path, monkeypatch):
    path = tmp_path / "questions.jsonl"
    rows = [
        {"question_id": 1, "db_id": "d", "question": "First?", "SQL": "SELECT 1",
         "evidence": "Revenue is net sales."},
        {"question_id": 2, "db_id": "d", "question": "Second?", "SQL": "SELECT 2",
         "evidence": None},
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    monkeypatch.setattr(evaluate_sql, "REAL_QUESTIONS", path)
    questions = evaluate_sql.real_questions()
    assert questions[0]["question"] == "First?\n\nSupplementary evidence: Revenue is net sales."
    assert questions[0]["evidence"] == "Revenue is net sales."
    assert questions[1]["question"] == "Second?"
    assert questions[1]["evidence"] == ""


def test_real_agent_warms_tokenizer_before_evaluation_and_reports_evidence(monkeypatch):
    calls = []
    monkeypatch.setattr(evaluate_sql.memory, "message_tokens",
                        lambda message: calls.append("warmup"))
    monkeypatch.setattr(evaluate_sql.eval_module, "evaluate",
                        lambda questions, answer_fn, *, config: calls.append("evaluate") or {})
    questions = [{"evidence": "some context"}, {"evidence": ""}]
    result = evaluate_sql.run_system("agent", questions, data="real")
    assert calls == ["warmup", "evaluate"]
    assert result["evidence_used"] is True
    assert result["questions_with_evidence"] == 1


def test_recorded_replies_have_requests_and_responses():
    rows = evaluate_sql.load_jsonl(evaluate_sql.FIXTURE_RECORDINGS)
    assert rows
    for row in rows:
        assert row["messages"]
        assert isinstance(row["tools"], list)
        assert "response" in row


def test_real_mode_without_data_explains_and_exits(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evaluate_sql, "REAL_QUESTIONS", tmp_path / "questions.jsonl")
    monkeypatch.setattr(evaluate_sql, "REAL_DB_DIR", tmp_path / "databases")
    monkeypatch.setattr(evaluate_sql, "ROOT", tmp_path)
    assert evaluate_sql.check_real_data() == 2
    assert "download_data.py" in capsys.readouterr().out


def test_report_once_per_system_even_with_changed_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate_sql, "ROOT", tmp_path)
    monkeypatch.setattr(evaluate_sql.llm, "is_offline", lambda: False)
    monkeypatch.setenv("LLM_API_KEY", "offline-test")
    monkeypatch.setattr(evaluate_sql, "real_questions", lambda: [{"id": str(i)} for i in range(500)])
    calls = []

    def fake(system, questions, *, data, max_steps):
        calls.append((system, len(questions), max_steps))
        return {"accuracy": 0, "config": system}

    monkeypatch.setattr(evaluate_sql, "run_system", fake)
    monkeypatch.setattr(sql_eval, "write_metrics", lambda metrics, run_id: "fake")
    args = ["--data", "real", "--with-model", "--split", "report", "--system"]
    assert evaluate_sql.main(args + ["agent", "--limit", "1"]) == 2
    assert evaluate_sql.main(args + ["agent", "--max-steps", "15"]) == 0
    assert evaluate_sql.main(args + ["agent", "--run-id", "another"]) == 2
    assert evaluate_sql.main(args + ["baseline"]) == 0
    assert calls == [("agent", 80, 15), ("baseline", 80, 10)]


def test_max_steps_reaches_agent_and_experiment(monkeypatch):
    monkeypatch.setattr(evaluate_sql.memory, "message_tokens", lambda _: 1)
    monkeypatch.setattr(evaluate_sql, "read_trace", lambda _: [{"kind": "llm"}] * 16)
    monkeypatch.setattr(sql_eval, "run_query", lambda *_: ToolResult(True, rows=[]))
    monkeypatch.setattr(sql_eval, "results_equal", lambda a, b: True)
    seen = []

    def run(question, db_id, max_steps):
        seen.append(max_steps)
        return SimpleNamespace(sql="SELECT 1", steps=15, run_id="trace")

    monkeypatch.setattr(evaluate_sql.agent_module, "run_agent", run)
    item = dict(id="1", db_id="d", question="q", sql="SELECT 1", difficulty="simple")
    result = evaluate_sql.run_system("agent", [item], data="real", max_steps=15)
    assert seen == [15]
    assert "max_steps=15" in result["config"]
    assert result["avg_calls"] == 16 and result["exhausted_count"] == 1
