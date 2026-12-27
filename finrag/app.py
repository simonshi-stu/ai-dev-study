"""FinRAG 的 HTTP 接口。"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel

from finrag import index as index_module
from finrag import pipeline
from finrag.types import Answer

# 索引由 scripts/build_index.py 生成。FINRAG_INDEX 可以换成别的索引名，例如 variant_600。
INDEX_FILE = index_module.index_path(os.environ.get("FINRAG_INDEX", "financebench"))


def load_index_if_present(path: Path | None = None) -> bool:
    """启动时把索引读进流程。文件不存在时什么都不做，返回 False。"""
    target = Path(path) if path is not None else INDEX_FILE
    if not target.is_file():
        return False
    pipeline.set_index(index_module.load_index(target))
    return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_index_if_present()
    yield


app = FastAPI(lifespan=lifespan)


class AskBody(BaseModel):
    """一次问答请求。"""

    question: str
    history: list[dict[str, str]] | None = None


@app.post("/ask")
def ask(body: AskBody) -> Answer:
    """接收问题和历史，返回带引用的回答。"""
    turns = list(body.history or [])
    return pipeline.answer(body.question, turns)
