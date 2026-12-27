"""PDF 页面解析。"""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

from finrag.types import Page


def parse_pdf(path: str | Path) -> list[Page]:
    """读取 PDF，每页返回文档名、从 0 开始的页码和文字。"""
    reader = PdfReader(path)
    pages = []
    for page_num, page in enumerate(reader.pages):
        text = page.extract_text() or ""
        pages.append(Page(Path(path).name, page_num, text))
    return pages
