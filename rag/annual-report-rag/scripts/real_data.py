"""真实年报数据：题目、PDF 解析、切块和索引，供评测脚本的 --data real 使用。

数据由 python scripts/download_data.py 下载到 data\\。索引第一次用到时建立并存进
data\\index\\financebench.json，之后直接读盘。全部只用本地模型，不需要密钥。
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from finrag import chunk as chunk_module
from finrag import index as index_module
from finrag import parse as parse_module
from finrag.eval_retrieval import hit_at_k, mrr
from finrag.types import Chunk, Hit, Index
from scripts.download_data import sample_pdf, sample_rows

DATA = ROOT / "data"
PDFS = DATA / "pdfs"
QUESTIONS = DATA / "financebench_questions.jsonl"
INDEX_NAME = "financebench"
SAMPLE_INDEX = "financebench_sample"
SAMPLE_QUESTIONS = DATA / "financebench_sample_questions.jsonl"
YEAR = re.compile(r"^\d{4}$")


def documents() -> list[Path]:
    """能用文档名解析出公司和四位年份的 PDF，按文件名排序。"""
    paths = []
    for path in sorted(PDFS.glob("*.pdf")):
        parts = path.name.split("_")
        if len(parts) >= 2 and YEAR.match(parts[1]):
            paths.append(path)
    return paths


def load_questions(path: Path | None = None) -> list[dict]:
    path = path or QUESTIONS
    if not path.is_file():
        raise FileNotFoundError(f"找不到 {path}。先运行 python scripts/download_data.py。")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def gold_pages(row: dict) -> set[tuple[str, int]]:
    """一道题的标准证据页，文档名带 .pdf，页码从 0 开始。"""
    return {
        (f"{item['doc_name']}.pdf", int(item["evidence_page_num"]))
        for item in row["evidence"]
    }


def evaluation_set(*, sample: bool = False) -> tuple[list[dict], list[set[tuple[str, int]]]]:
    """只保留标准证据全部落在索引里的题目。"""
    if sample:
        selected = sample_rows(load_questions(SAMPLE_QUESTIONS))
        return selected, [gold_pages(row) for row in selected]
    names = {path.name for path in documents()}
    rows: list[dict] = []
    gold: list[set[tuple[str, int]]] = []
    for row in load_questions():
        pages = gold_pages(row)
        if pages and all(doc in names for doc, _ in pages):
            rows.append(row)
            gold.append(pages)
    return rows, gold


def document_metadata(doc: str) -> tuple[str, int]:
    """季度文件取四位年份，公司名可含下划线。"""
    match = re.match(r"^(.+?)_(\d{4})(?:Q[1-4])?_", doc)
    if not match:
        raise ValueError(f"无法从文件名提取公司和年份：{doc}")
    return match[1], int(match[2])


def sample_chunks(pdf: Path) -> list[Chunk]:
    """先换成标准文件名切块，随后恢复实际文件名、公司和块编号。"""
    company, year = document_metadata(pdf.name)
    temporary = f"DOC_{year}_report.pdf"
    pages = [replace(page, doc=temporary) for page in parse_module.parse_pdf(pdf)]
    chunks = chunk_module.chunk_pages(pages)
    return [replace(chunk, doc=pdf.name, company=company,
                    id=pdf.name + chunk.id.removeprefix(temporary)) for chunk in chunks]


def _sample_index(path: Path, rebuild: bool) -> Index:
    _, gold = evaluation_set(sample=True)
    names = sorted({doc for pages in gold for doc, _ in pages})
    if path.is_file() and not rebuild:
        index = index_module.load_index(path)
    else:
        paths = [sample_pdf(Path(name).stem) for name in names]
        for pdf in paths:
            if not pdf.is_file() or not pdf.stat().st_size:
                raise FileNotFoundError(f"缺少 {pdf.name}，先运行 scripts/download_data.py --sample。")
        chunks = []
        for pdf in paths:
            chunks.extend(sample_chunks(pdf))
            print(f"{pdf.name}，累计 {len(chunks)} 块", flush=True)
        if sorted({chunk.doc for chunk in chunks}) != names:
            raise ValueError("部分样本文件没有切出文本块，请检查 PDF。")
        index = index_module.build_index(chunks)
        index_module.save_index(index, path)
    if sorted({chunk.doc for chunk in index.chunks}) != names:
        raise ValueError("索引与固定样本的文档不一致，请重新建索引。")
    return index


def load_index(rebuild: bool = False, *, sample: bool = False) -> Index:
    """读盘上的索引；没有或要求重建时，从 PDF 解析、切块、建索引并存盘。"""
    if sample:
        return _sample_index(index_module.index_path(SAMPLE_INDEX), rebuild)
    path = index_module.index_path(INDEX_NAME)
    if path.is_file() and not rebuild:
        return index_module.load_index(path)
    paths = documents()
    if not paths:
        raise FileNotFoundError(f"{PDFS} 里没有可用的 PDF。先运行 python scripts/download_data.py。")
    pages = []
    for pdf in paths:
        pages.extend(parse_module.parse_pdf(pdf))
    index = index_module.build_index(chunk_module.chunk_pages(pages))
    index_module.save_index(index, path)
    return index


def retrieval_metrics(
    rankings: list[list[Hit]],
    gold: list[set[tuple[str, int]]],
) -> dict[str, float]:
    """一批题的 hit@1、hit@3、hit@5、hit@30 和 MRR。"""
    total = len(rankings)
    if not total:
        return {"hit@1": 0.0, "hit@3": 0.0, "hit@5": 0.0, "hit@30": 0.0, "mrr": 0.0}
    return {
        "hit@1": sum(hit_at_k(hits, pages, 1) for hits, pages in zip(rankings, gold)) / total,
        "hit@3": sum(hit_at_k(hits, pages, 3) for hits, pages in zip(rankings, gold)) / total,
        "hit@5": sum(hit_at_k(hits, pages, 5) for hits, pages in zip(rankings, gold)) / total,
        "hit@30": sum(hit_at_k(hits, pages, 30) for hits, pages in zip(rankings, gold)) / total,
        "mrr": mrr(rankings, gold),
    }


def gold_company_year(pages: set[tuple[str, int]]) -> tuple[str, int]:
    """标准证据所在文档的公司和年份，取文档名排序后的第一份。"""
    doc = sorted(pages)[0][0]
    return document_metadata(doc)


def first_gold_rank(hits: list[Hit], gold: set[tuple[str, int]]) -> int | None:
    """第一个正确结果的名次，没有取到时返回 None。"""
    for hit in hits:
        if (hit.chunk.doc, hit.chunk.page) in gold:
            return hit.rank
    return None
