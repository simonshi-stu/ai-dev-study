"""把五个 SQL 工具暴露成 MCP 服务。"""

from __future__ import annotations

import os
import re
from pathlib import Path

from mcp.server import MCPServer

from sqlagent import db, tools
from sqlagent.types import ToolContext

mcp = MCPServer("sqlagent")
if os.environ.get("SQLAGENT_MCP_FIXTURE") == "1":
    db.set_database_dir(Path(__file__).resolve().parents[1] / "fixtures")


def _context(db_id: str) -> ToolContext:
    if not isinstance(db_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", db_id):
        raise ValueError("数据库编号只能包含字母、数字、下划线和连字符。")
    path = db.database_path(db_id)
    return ToolContext(db.open_readonly(path), db_id)


def _with_context(db_id: str, function, *args, **kwargs):
    """每次调用独立打开只读连接，结束时关闭。"""
    ctx = _context(db_id)
    try:
        return function(ctx, *args, **kwargs)
    finally:
        ctx.conn.close()


@mcp.tool()
def run_sql(db_id: str, sql: str) -> str:
    """执行一条只读 SELECT，返回前 20 行或报错信息。"""
    result = _with_context(db_id, tools.run_sql, sql)
    return tools.tool_result_message(result)


def other_tool(name: str, db_id: str, arguments: dict) -> str:
    """分发其余四个工具并返回 JSON；未知名称报 ValueError。"""
    if name == "recall_examples":
        result = tools.recall_examples(**arguments)
    else:
        functions = {
            "list_tables": tools.list_tables,
            "describe_table": tools.describe_table,
            "search_values": tools.search_values,
        }
        if name not in functions:
            raise ValueError("未知工具：" + name)
        result = _with_context(db_id, functions[name], **arguments)
    return tools.tool_result_message(result)


@mcp.tool()
def list_tables(db_id: str) -> str:
    """列出数据库里的表名和行数。"""
    return other_tool("list_tables", db_id, {})


@mcp.tool()
def describe_table(db_id: str, name: str) -> str:
    """查看一张表的字段、类型、主外键和样例行。"""
    return other_tool("describe_table", db_id, {"name": name})


@mcp.tool()
def search_values(db_id: str, table: str, column: str, keyword: str) -> str:
    """查询字段里的实际取值。"""
    return other_tool("search_values", db_id, {"table": table, "column": column, "keyword": keyword})


@mcp.tool()
def recall_examples(question: str) -> str:
    """检索相似问题和已验证的 SQL。"""
    return other_tool("recall_examples", "", {"question": question})


if __name__ == "__main__":
    mcp.run(transport="stdio")
