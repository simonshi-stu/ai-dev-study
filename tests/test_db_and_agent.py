"""只读执行、判分口径，以及在夹具库上用脚本化模型跑完整循环。"""

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from common import llm
from sqlagent import app, baseline, db, memory
from sqlagent import eval as sql_eval

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
DB = "sqlagent_fixture"


@pytest.fixture(autouse=True)
def fixture_database(monkeypatch):
    monkeypatch.setattr(db, "_DATABASE_DIR", FIXTURES)
    monkeypatch.setattr(memory, "message_tokens", lambda message: 1)


@pytest.mark.parametrize("sql", ["DROP TABLE books", "DELETE FROM books", "SELECT 1; DROP TABLE books",
                                 "/* SELECT */ UPDATE books SET title = 'x'", "PRAGMA user_version = 1", "not sql"])
def test_only_single_select_is_allowed(sql):
    assert not db.is_select_only(sql)


def test_connection_itself_rejects_writes():
    with closing(db.open_readonly(db.database_path(DB))) as conn:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM books")


@pytest.mark.parametrize("db_id", ["../secret", "a/b", "", "C:x"])
def test_database_id_cannot_escape_the_folder(db_id):
    with pytest.raises(ValueError):
        db.database_path(db_id)


def test_runaway_query_is_interrupted():
    sql = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) FROM n"
    with closing(sqlite3.connect(":memory:")) as conn:
        result = db.run_readonly(conn, sql, timeout_s=0.1)
    assert not result.ok and "interrupted" in result.error


def test_model_sees_20_rows_but_grading_compares_all():
    sql = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 50) SELECT x FROM n"
    with closing(db.open_readonly(db.database_path(DB))) as conn:
        shown = db.run_readonly(conn, sql)
    assert (len(shown.rows), shown.total_rows) == (20, 50)
    full, reverse = sql_eval.run_query(DB, sql), sql_eval.run_query(DB, sql + " ORDER BY x DESC")
    assert len(full.rows) == 50 and sql_eval.results_equal(full.rows, reverse.rows)


def test_results_ignore_column_names_but_not_duplicates_or_extra_columns():
    assert sql_eval.results_equal([{"n": 20}], [{"COUNT(*)": 20}])
    assert not sql_eval.results_equal([{"n": 1}, {"n": 1}], [{"n": 1}, {"n": 2}])
    assert not sql_eval.results_equal([{"n": 1, "m": 2}], [{"n": 1}])


def test_extract_sql_from_code_block():
    assert baseline.extract_sql("说明\n```sqlite\nSELECT 1;\n```") == "SELECT 1;"


def test_agent_reads_schema_fixes_error_and_submits(monkeypatch):
    before = hashlib.sha256((FIXTURES / f"{DB}.sqlite").read_bytes()).hexdigest()
    script = [("describe_table", {"name": "books"}), ("run_sql", {"sql": "SELECT missing FROM books"}),
              ("submit_sql", {"sql": "SELECT COUNT(*) AS n FROM books"})]
    seen = []

    def chat(messages, *, tools=None, **kwargs):
        seen.append(messages[-1]["content"])
        name, arguments = script[len(seen) - 1]
        return llm.ChatResult("", [llm.ToolCall(f"c{len(seen)}", name, arguments)])

    monkeypatch.setattr(llm, "chat", chat)
    reply = TestClient(app.app).post("/ask", json={"question": "有多少本书？", "db_id": DB})
    assert reply.status_code == 200
    body = reply.json()
    assert body["sql"] == script[-1][1]["sql"] and body["steps"] == 3 and body["rows"][0]["n"] > 0
    assert "no such column: missing" in seen[2]
    assert hashlib.sha256((FIXTURES / f"{DB}.sqlite").read_bytes()).hexdigest() == before
