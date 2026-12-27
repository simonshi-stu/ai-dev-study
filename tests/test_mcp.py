"""MCP 服务的安全边界。"""
from pathlib import Path
import json

import pytest

from sqlagent import db, mcp_server, tools

ROOT = Path(__file__).resolve().parents[1]


def test_database_id_validation(monkeypatch):
    seen = []
    monkeypatch.setattr(db, "database_path", lambda value: seen.append(value) or value)
    monkeypatch.setattr(db, "open_readonly", lambda value: value)
    valid = ["a", "A1", "a_b", "a-b", "123", "Z", "_", "x-1_2"]
    invalid = ["", ".", "..", "../x", r"..\x", "/x", "x/y", "x\\y", "x:1", "x\n", "a b"]
    for value in valid:
        assert mcp_server._context(value).conn == value
    for value in invalid:
        with pytest.raises(ValueError):
            mcp_server._context(value)
    assert seen == valid


def test_connection_closed_on_success_and_error(monkeypatch):
    class Connection:
        closed = False

        def close(self):
            self.closed = True

    connections = []
    def context(db_id):
        conn = Connection()
        connections.append(conn)
        return type("Context", (), {"conn": conn})()
    monkeypatch.setattr(mcp_server, "_context", context)
    assert mcp_server._with_context("fixture", lambda ctx: 7) == 7
    def fail(ctx):
        raise ValueError("failure")
    with pytest.raises(ValueError):
        mcp_server._with_context("fixture", fail)
    assert all(conn.closed for conn in connections)
    assert len(connections) == 2


def test_query_security_through_mcp_function(monkeypatch):
    monkeypatch.setattr(db, "_DATABASE_DIR", ROOT / "fixtures")
    query = mcp_server.run_sql
    allow = ["SELECT 1", "SELECT 2 AS n", "SELECT count(*) FROM books",
             "SELECT title FROM books LIMIT 1", "SELECT 1 WHERE 0",
             "SELECT 1 UNION SELECT 2", "SELECT 2 EXCEPT SELECT 1",
             "WITH x AS (SELECT 3) SELECT * FROM x"]
    reject = ["DROP TABLE books", "DELETE FROM books", "UPDATE books SET title='x'",
              "INSERT INTO books(title) VALUES ('x')", "PRAGMA user_version=1",
              "ATTACH DATABASE ':memory:' AS other", "CREATE TABLE x(a)",
              "SELECT 1; DROP TABLE books", "VACUUM"]
    for sql in allow:
        result = json.loads(query("sqlagent_fixture", sql))
        assert result["ok"] is True, (sql, result)
    for sql in reject:
        result = json.loads(query("sqlagent_fixture", sql))
        assert result["ok"] is False, (sql, result)


def test_dispatch_allowlist_eight_each(monkeypatch):
    for name in ("list_tables", "describe_table", "search_values", "recall_examples"):
        monkeypatch.setattr(tools, name, lambda *args, **kwargs: {"args": kwargs})
    monkeypatch.setattr(mcp_server, "_with_context", lambda db_id, function, **kwargs: function(**kwargs))
    dispatch = mcp_server.other_tool
    allowed = [("list_tables", {}), ("list_tables", {}),
               ("describe_table", {"name": "books"}), ("describe_table", {"name": "authors"}),
               ("search_values", {"table": "books", "column": "title", "keyword": "a"}),
               ("search_values", {"table": "books", "column": "title", "keyword": ""}),
               ("recall_examples", {"question": "one"}), ("recall_examples", {"question": "two"})]
    for name, arguments in allowed:
        assert json.loads(dispatch(name, "fixture", arguments))["args"] == arguments
    for name in ["", "run_sql", "delete", "LIST_TABLES", "__import__", "../x", "list_tables ", "drop"]:
        with pytest.raises(ValueError):
            dispatch(name, "fixture", {})


def test_registered_tool_wrappers_forward_all_arguments(monkeypatch):
    monkeypatch.setattr(mcp_server, "other_tool", lambda name, db_id, args: (name, db_id, args))
    assert mcp_server.list_tables("db") == ("list_tables", "db", {})
    assert mcp_server.describe_table("db", "books") == ("describe_table", "db", {"name": "books"})
    assert mcp_server.search_values("db", "books", "title", "fox") == (
        "search_values", "db", {"table": "books", "column": "title", "keyword": "fox"})
    assert mcp_server.recall_examples("question") == ("recall_examples", "", {"question": "question"})
