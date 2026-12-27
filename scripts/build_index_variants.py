"""为调参建两份不同切块长度的索引（250/50 和 600/80）。先运行 scripts/build_index.py --sample。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common import embed
from finrag import chunk, index, parse
from finrag.types import Index
from scripts import real_data

OVERLAPS = {250: 50, 600: 80}


def read_pages(pdf):
    return parse.parse_pdf(pdf)


def rechunk(pages, size):
    """沿用 sample_chunks 的公司名、季度和块编号处理。"""
    blocks = []
    for doc, original in pages.items():
        company, year = real_data.document_metadata(doc)
        temporary = f"DOC_{year}_report.pdf"
        source = [replace(p, doc=temporary) for p in original]
        for block in chunk.chunk_pages(source, size=size, overlap=OVERLAPS[size]):
            blocks.append(replace(block, company=company, doc=doc,
                                  id=doc + block.id.removeprefix(temporary)))
    return blocks


def encode(blocks, vectors):
    """只复用整块原文完全相同的向量，避免再次编码相同输入。"""
    missing = list(dict.fromkeys(b.text for b in blocks if b.text not in vectors))
    for start in range(0, len(missing), 512):
        batch = missing[start:start + 512]
        vectors.update(zip(batch, embed.embed(batch), strict=True))
        print(f"新编码 {start + len(batch)}/{len(missing)}", flush=True)
    return Index(blocks, [vectors[b.text] for b in blocks]), len(missing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, choices=OVERLAPS, nargs="+", default=list(OVERLAPS))
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    start = perf_counter()
    base = index.load_index(index.index_path(real_data.SAMPLE_INDEX))
    expected = {(b.doc, b.page) for b in base.chunks}
    docs = sorted({b.doc for b in base.chunks})
    _, gold = real_data.evaluation_set(sample=True)
    if not set.union(*gold) <= expected or set(docs) != {d for g in gold for d, _ in g}:
        raise ValueError("400/50 索引不匹配，请先用 --sample 建索引。")
    paths = [real_data.sample_pdf(Path(d).stem) for d in docs]
    pages = {}
    with ProcessPoolExecutor(max_workers=3) as pool:
        for name, result in zip(docs, pool.map(read_pages, paths), strict=True):
            pages[name] = result
            print(f"已解析 {len(pages)}/{len(docs)}", flush=True)
    vectors = {b.text: v for b, v in zip(base.chunks, base.dense, strict=True)}
    del base
    embed.get_encoder()
    shared = perf_counter() - start
    print(f"共享准备 {shared:.2f} 秒", flush=True)
    for size in args.size:
        begin = perf_counter()
        blocks = rechunk(pages, size)
        if {(b.doc, b.page) for b in blocks} != expected or len({b.id for b in blocks}) != len(blocks):
            raise ValueError("切块丢失页面或块编号重复。")
        truncated = sum(embed.is_truncated(b.text) for b in blocks) if size > embed.MAX_TOKENS else 0
        print(f"{size} 共 {len(blocks)} 块，向量模型截断 {truncated} 块", flush=True)
        rebuilt, fresh = encode(blocks, vectors)
        target = index.index_path(f"variant_{size}")
        temp = target.with_suffix(".tmp")
        index.save_index(rebuilt, temp)
        temp.replace(target)
        report = dict(size=size, overlap=OVERLAPS[size], docs=len(docs), pages=len(expected),
                      chunks=len(blocks), encoded=fresh, truncated=truncated,
                      shared_seconds=round(shared, 2), build_seconds=round(perf_counter() - begin, 2))
        print(report, flush=True)
        target.with_suffix(".timing.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
