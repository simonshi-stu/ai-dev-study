"""过滤、融合和重排序。"""

from __future__ import annotations

import re
from typing import Sequence

from common import llm, rerank as rerank_model
from finrag.types import Hit

# 夹具里的四家公司。真实索引里的公司代号从索引里取，见 filter_system()。
FILTER_COMPANIES = ("ORBIT", "PINEAPPLE", "NOVA", "KESTREL")

FILTER_SYSTEM = (
    "从问题里提取公司和年份，只输出一个 JSON 对象，格式是 "
    '{"company": "公司代号或 null", "year": 四位年份或 null}。'
    "问题里没写公司时 company 为 null，没写年份时 year 为 null。"
    f"公司代号从 {'、'.join(FILTER_COMPANIES)} 里选。"
)


def filter_system(companies: Sequence[str] | None = None) -> str:
    """过滤提示词。公司列表给定时换成给定的公司，否则用夹具里的四家。"""
    if not companies:
        return FILTER_SYSTEM
    return FILTER_SYSTEM.replace("、".join(FILTER_COMPANIES), "、".join(companies))


def tokenize(text: str) -> list[str]:
    """把文本切成小写词列表，去掉标点。"""
    return re.findall(r"[a-z0-9]+", text.lower())


def rrf(rankings: list[list[Hit]], k: int = 60) -> list[Hit]:
    """用倒数排名融合多路检索结果。"""
    scores = {}
    chunks = {}
    for hits in rankings:
        for hit in hits:
            chunk_id = hit.chunk.id
            chunks.setdefault(chunk_id, hit.chunk)
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + hit.rank)
    ordered = sorted(chunks, key=lambda chunk_id: scores[chunk_id], reverse=True)
    return [
        Hit(chunks[chunk_id], scores[chunk_id], rank)
        for rank, chunk_id in enumerate(ordered, start=1)
    ]


def rerank(query: str, hits: list[Hit], top_n: int = 5) -> list[Hit]:
    """用重排序模型给粗取结果重新打分，只保留前 top_n 个。"""
    if top_n <= 0 or not hits:
        return []
    scores = rerank_model.score_pairs(query, [hit.chunk.text for hit in hits])
    ordered = sorted(enumerate(hits), key=lambda item: (-scores[item[0]], item[0]))
    return [
        Hit(hit.chunk, scores[index], rank)
        for rank, (index, hit) in enumerate(ordered[:top_n], start=1)
    ]


def extract_filter(
    question: str,
    companies: Sequence[str] | None = None,
) -> dict[str, str | int | None]:
    """让模型从问题中提取公司和年份，没有找到时返回 None。

    companies 给定时，提示词里的公司代号换成给定的列表，真实索引里的公司从索引里取。
    """
    messages = [
        {"role": "system", "content": filter_system(companies)},
        {"role": "user", "content": question},
    ]
    reply = llm.chat(messages, temperature=0.0, json_mode=True)
    data = llm.parse_json_reply(reply.text)
    company = data.get("company") or None
    year = data.get("year")
    return {"company": company, "year": int(year) if year else None}


def apply_filter(
    hits: list[Hit],
    company: str | None = None,
    year: int | None = None,
) -> list[Hit]:
    """按公司名和年份过滤检索结果。"""
    kept = [
        hit
        for hit in hits
        if (company is None or hit.chunk.company == company)
        and (year is None or hit.chunk.year == year)
    ]
    return [Hit(hit.chunk, hit.score, rank) for rank, hit in enumerate(kept, start=1)]
