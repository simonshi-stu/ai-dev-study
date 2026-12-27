"""SQLite 只读连接、语句检查、超时和结果截断。"""

from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path

from sqlagent.types import ToolResult

logging.getLogger("sqlglot").setLevel(logging.ERROR)

ROOT = Path(__file__).resolve().parent.parent
_DATABASE_DIR: Path | None = None


def set_database_dir(path: str | Path | None) -> None:
    """替换数据库目录；传 None 时恢复真实的 BIRD 目录。"""
    global _DATABASE_DIR
    _DATABASE_DIR = Path(path) if path is not None else None


def database_path(db_id: str) -> Path:
    """返回 SQLite 数据库的位置。编号只允许字母、数字、下划线和连字符，防止拼出别的路径。"""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", db_id):
        raise ValueError("数据库编号只能包含字母、数字、下划线和连字符。")
    if _DATABASE_DIR is not None:
        return _DATABASE_DIR / f"{db_id}.sqlite"
    return ROOT / "data" / "bird" / "dev_databases" / db_id / f"{db_id}.sqlite"


def schema_text(conn: sqlite3.Connection) -> str:
    """返回库里的表名、字段、类型和主外键说明。"""
    rows = conn.execute(
        "SELECT sql FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    statements = []
    for (sql,) in rows:
        if sql:
            statements.append(sql.rstrip(";") + ";")
    return "\n".join(statements)


def open_readonly(db_path: str | Path) -> sqlite3.Connection:
    """以只读方式打开现有 SQLite 数据库。"""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def is_select_only(sql: str) -> bool:
    """只允许一条 SQLite SELECT，拒绝解析错误和写操作。"""
    import sqlglot
    from sqlglot import exp
    try:
        trees = sqlglot.parse(sql, read="sqlite", error_level=sqlglot.ErrorLevel.RAISE)
    except (sqlglot.errors.SqlglotError, ValueError, TypeError):
        return False
    if len(trees) != 1:
        return False
    root = trees[0]
    while isinstance(root, (exp.Subquery, exp.Paren)):
        root = root.this
    if not isinstance(root, (exp.Select, exp.SetOperation)):
        return False
    forbidden = (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop,
                 exp.Command, exp.Into, exp.Merge)
    return not any(isinstance(node, forbidden) for node in trees[0].walk())


def run_with_timeout(conn: sqlite3.Connection, sql: str, timeout_s: float = 5) -> list[dict]:
    """执行查询，超时由 SQLite 抛出中断错误。"""
    import time
    deadline = time.monotonic() + timeout_s
    conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
    try:
        cursor = conn.execute(sql)
        columns = [column[0] for column in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]
    finally:
        conn.set_progress_handler(None, 0)


def truncate_rows(rows: list[dict], max_rows: int = 20) -> tuple[list[dict], int]:
    """返回最多 max_rows 行及截断前总数。"""
    return rows[:max_rows], len(rows)


def run_readonly(conn: sqlite3.Connection, sql: str, timeout_s: float = 5,
                 max_rows: int = 20) -> ToolResult:
    """按四层限制执行一条查询，并把异常转成 ToolResult。"""
    if not is_select_only(sql):
        return ToolResult(False, error="只允许执行一条 SELECT 查询。")
    try:
        rows = run_with_timeout(conn, sql, timeout_s)
        visible, total = truncate_rows(rows, max_rows)
    except sqlite3.Error as exc:
        error = str(exc)
        if error.lower().startswith("no such table:"):
            names = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            error += "。现有表名：" + "、".join(row[0] for row in names)
        return ToolResult(False, error=error)
    return ToolResult(True, rows=visible, total_rows=total)
