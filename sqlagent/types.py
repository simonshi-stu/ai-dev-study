"""项目 B 共用的数据结构。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolResult:
    ok: bool
    rows: list[dict[str, Any]] = field(default_factory=list)
    total_rows: int = 0
    error: str | None = None


@dataclass
class AgentResult:
    sql: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    steps: int = 0
    run_id: str = ""
    finished: bool = True
    reason: str | None = None
    fallback: str | None = None


@dataclass
class ToolContext:
    conn: sqlite3.Connection
    db_id: str = ""
