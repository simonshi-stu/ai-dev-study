"""Text-to-SQL Agent 的五个工具。"""

from __future__ import annotations

import json

from sqlagent import db, memory
from sqlagent.types import ToolContext, ToolResult


RUN_SQL_SPEC = {
    "name": "run_sql",
    "description": "执行一条只读 SELECT，返回前 20 行或报错信息。",
    "parameters": {
        "type": "object",
        "properties": {"sql": {"type": "string"}},
        "required": ["sql"],
    },
}

LIST_TABLES_SPEC = {
    "name": "list_tables",
    "description": "列出数据库里的表名和每张表的行数。",
    "parameters": {"type": "object", "properties": {}},
}

DESCRIBE_TABLE_SPEC = {
    "name": "describe_table",
    "description": "查看一张表的字段、类型、主外键和样例行。",
    "parameters": {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    },
}

SEARCH_VALUES_SPEC = {
    "name": "search_values",
    "description": "查询字段里包含关键词的实际取值。",
    "parameters": {
        "type": "object",
        "properties": {
            "table": {"type": "string"},
            "column": {"type": "string"},
            "keyword": {"type": "string"},
        },
        "required": ["table", "column", "keyword"],
    },
}

RECALL_EXAMPLES_SPEC = {
    "name": "recall_examples",
    "description": "检索相似问题及其已验证的 SQL。",
    "parameters": {
        "type": "object",
        "properties": {"question": {"type": "string"}},
        "required": ["question"],
    },
}

TOOL_SPECS: list[dict] = [
    RUN_SQL_SPEC,
    LIST_TABLES_SPEC,
    SEARCH_VALUES_SPEC,
    RECALL_EXAMPLES_SPEC,
    DESCRIBE_TABLE_SPEC,
]


def list_tables(ctx: ToolContext) -> dict:
    """列出表名和每张表的行数。"""
    names = [row[0] for row in ctx.conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )]
    tables = []
    for name in names:
        quoted = name.replace('"', '""')
        count = ctx.conn.execute(f'SELECT COUNT(*) FROM "{quoted}"').fetchone()[0]
        tables.append({"name": name, "rows": count})
    return {"tables": tables}


def describe_table(ctx: ToolContext, name: str) -> dict:
    """返回一张表的字段、类型、主外键和 3 行样例。"""
    conn = ctx.conn
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
        raise ValueError(f"表不存在：{name}")
    quoted = '"' + name.replace('"', '""') + '"'
    columns = [{"name": r[1], "type": r[2], "pk": r[5]} for r in conn.execute(f"PRAGMA table_info({quoted})")]
    foreign_keys = [{"table": r[2], "from": r[3], "to": r[4]} for r in conn.execute(f"PRAGMA foreign_key_list({quoted})")]
    cursor = conn.execute(f"SELECT * FROM {quoted} LIMIT 3")
    samples = [dict(zip((d[0] for d in cursor.description), row)) for row in cursor.fetchall()]
    return {"columns": columns, "foreign_keys": foreign_keys, "samples": samples}


def run_sql(ctx: ToolContext, sql: str) -> dict:
    result = db.run_readonly(ctx.conn, sql)
    if not result.ok:
        error = result.error
        return {"ok": False, "error": error}
    return {"ok": True, "rows": result.rows, "total_rows": result.total_rows}


def search_values(ctx: ToolContext, table: str, column: str, keyword: str) -> dict:
    conn = ctx.conn
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if not exists:
        raise ValueError("表不存在：" + table)
    quoted_table = '"' + table.replace('"', '""') + '"'
    columns = [row[1] for row in conn.execute(f"PRAGMA table_info({quoted_table})")]
    if column not in columns:
        raise ValueError("字段不存在：" + column)
    quoted_column = '"' + column.replace('"', '""') + '"'
    sql = f"SELECT DISTINCT {quoted_column} FROM {quoted_table} WHERE instr(CAST({quoted_column} AS TEXT), ?) > 0 ORDER BY {quoted_column} LIMIT 20"
    values = [row[0] for row in conn.execute(sql, (keyword,))]
    return {"values": values}


def recall_examples(question: str) -> list[dict]:
    """从长期示例库里检索相似问题和 SQL。"""
    return memory.recall_examples(question)


def tool_result_message(result: ToolResult | dict | list[dict]) -> str:
    """把工具结果转成模型可读的 JSON 文本。"""
    return json.dumps(result, ensure_ascii=False, default=str)
