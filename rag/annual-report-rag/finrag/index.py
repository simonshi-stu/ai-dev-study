"""向量索引和 BM25 索引。"""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

from common import embed
from finrag.retrieve import tokenize
from finrag.types import Chunk, Hit, Index

ROOT = Path(__file__).resolve().parents[1]
INDEX_DIR = ROOT / "data" / "index"
INDEX_VERSION = 1


def build_index(chunks: list[Chunk]) -> Index:
    """为文本块建立向量索引和 BM25 索引。"""
    dense = embed.embed([chunk.text for chunk in chunks])
    return Index(chunks=chunks, dense=dense)


def index_path(name: str) -> Path:
    """索引文件的位置：data/index/<name>.json。"""
    return INDEX_DIR / f"{name}.json"


def save_index(index: Index, path: str | Path) -> Path:
    """把索引写到磁盘，返回写好的路径。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": INDEX_VERSION,
        "chunks": [
            {
                "id": chunk.id,
                "doc": chunk.doc,
                "company": chunk.company,
                "year": chunk.year,
                "page": chunk.page,
                "text": chunk.text,
            }
            for chunk in index.chunks
        ],
        "dense": index.dense,
    }
    with target.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return target


def load_index(path: str | Path) -> Index:
    """从磁盘读回索引。文件不存在或版本不对时抛出 FileNotFoundError / ValueError。"""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"找不到索引文件 {target}。先运行构建索引的脚本。")
    with target.open("r", encoding="utf-8") as f:
        payload = json.load(f)
    if payload.get("version") != INDEX_VERSION:
        raise ValueError(
            f"{target} 的索引版本是 {payload.get('version')}，当前代码要的是 {INDEX_VERSION}。"
            "删掉这个文件后重新构建索引。")
    chunks = [Chunk(**row) for row in payload["chunks"]]
    return Index(chunks=chunks, dense=payload["dense"])


def search_dense(index: Index, query: str, k: int = 30) -> list[Hit]:
    """用向量相似度取回前 k 个文本块。"""
    if k <= 0 or not index.chunks:
        return []
    query_vector = embed.embed_one(query)
    scored = []
    for chunk, vector in zip(index.chunks, index.dense):
        score = sum(x * y for x, y in zip(query_vector, vector))
        scored.append((score, chunk))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        Hit(chunk, score, rank)
        for rank, (score, chunk) in enumerate(scored[:k], start=1)
    ]


def search_bm25(index: Index, query: str, k: int = 30, *,
                terms: list[str] | None = None) -> list[Hit]:
    """用 BM25 分数取回前 k 个文本块。terms 给定时用它代替从 query 切出来的词。"""
    if k <= 0 or not index.chunks:
        return []
    if terms is None:
        terms = tokenize(query)
    else:
        terms = list(terms)
    if not terms:
        return []
    documents = [tokenize(chunk.text) for chunk in index.chunks]
    average_length = sum(len(document) for document in documents) / len(documents)
    if average_length == 0:
        return []
    document_frequency = Counter(term for document in documents for term in set(document))
    scored = []
    for chunk, document in zip(index.chunks, documents):
        term_frequency = Counter(document)
        score = 0.0
        for term in terms:
            frequency = term_frequency[term]
            if frequency == 0:
                continue
            idf = math.log(1 + (len(documents) - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5))
            denominator = frequency + 1.5 * (1 - 0.75 + 0.75 * len(document) / average_length)
            score += idf * frequency * 2.5 / denominator
        if score > 0:
            scored.append((score, chunk))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [Hit(chunk, score, rank) for rank, (score, chunk) in enumerate(scored[:k], start=1)]
