"""SQL Agent 的 HTTP 接口。"""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from sqlagent import memory
from sqlagent.agent import run_agent
from sqlagent.types import AgentResult

app = FastAPI()


class AskBody(BaseModel):
    question: str
    db_id: str
    max_steps: int = 10


class ConfirmBody(BaseModel):
    question: str
    sql: str
    rows: list[dict] = []
    ok: bool = True
    error: str | None = None


@app.post("/ask")
def ask(body: AskBody) -> AgentResult:
    return run_agent(body.question, body.db_id, body.max_steps)


@app.post("/confirm")
def confirm(body: ConfirmBody) -> dict:
    """人工确认后把一个已验证的示例写进示例库。"""
    result = {"ok": body.ok, "rows": body.rows, "error": body.error}
    stored = memory.store_example(body.question, body.sql, result, confirmed=True)
    return {"stored": stored, "examples": len(memory.load_examples())}
