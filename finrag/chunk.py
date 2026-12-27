"""把页面切成带元数据的文本块。"""

from __future__ import annotations

from common import embed
from finrag.types import Chunk, Page


def split_tokens(text: str, size: int = 400, overlap: int = 50) -> list[str]:
    """按向量模型的分词器切块，size 和 overlap 都以 token 计。

    用模型自己的分词器计数，切出来的每一块才不会被模型的 512 token 上限截掉。
    切的时候取分词器给的字符偏移量，直接从原文截取，块里的大小写和数字写法保持原样。
    """
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("size 必须大于 0，overlap 必须在 0 到 size-1 之间。")
    if not text:
        return []
    tokenizer = embed.get_encoder().tokenizer
    offsets = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)["offset_mapping"]
    if not offsets:
        return []
    step = size - overlap
    chunks = []
    start = 0
    while start < len(offsets):
        end = min(start + size, len(offsets))
        chunks.append(text[offsets[start][0]:offsets[end - 1][1]])
        if end >= len(offsets):
            break
        start += step
    return chunks


def split_fixed(text: str, size: int) -> list[str]:
    """按固定长度切分文本，最后一块可以不足长度。"""
    return [text[start:start + size] for start in range(0, len(text), size)]


def split_overlap(text: str, size: int, overlap: int) -> list[str]:
    """按固定长度切分文本，并让相邻块重叠 overlap 个字符。"""
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("size 必须大于 0，overlap 必须在 0 到 size-1 之间。")
    chunks = []
    start = 0
    step = size - overlap
    while start < len(text):
        end = start + size
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start += step
    return chunks


def chunk_pages(pages: list[Page], size: int = 400, overlap: int = 50) -> list[Chunk]:
    """把页面切成块，并从文档名补齐公司、年份和页码。size 和 overlap 以 token 计。"""
    chunks = []
    for page in pages:
        company, year_text, *_ = page.doc.split("_")
        year = int(year_text)
        for index, text in enumerate(split_tokens(page.text, size, overlap)):
            chunks.append(Chunk(
                id=f"{page.doc}-p{page.page}-c{index}",
                doc=page.doc,
                company=company,
                year=year,
                page=page.page,
                text=text,
            ))
    return chunks


def table_to_text(table: list[list[object]]) -> str:
    """把二维表格转成文字，每行都带上表头。"""
    if not table:
        return ""
    header = [str(cell) for cell in table[0]]
    lines = []
    for row in table[1:]:
        pairs = [f"{name} {value}" for name, value in zip(header, row)]
        lines.append("; ".join(pairs))
    return "\n".join(lines)
