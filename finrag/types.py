"""流程共用的数据结构。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Page:
    doc: str
    page: int
    text: str


@dataclass
class Chunk:
    id: str
    doc: str
    company: str
    year: int
    page: int
    text: str


@dataclass
class Hit:
    chunk: Chunk
    score: float
    rank: int


@dataclass
class Index:
    chunks: list[Chunk]
    dense: list[list[float]]
    bm25: Any | None = None


@dataclass
class Answer:
    text: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    refused: bool = False
    run_id: str = ""
    # 打开过滤后结果被筛空时退回过滤前的结果，这里记下有没有发生。
    filter_fallback: bool = False
