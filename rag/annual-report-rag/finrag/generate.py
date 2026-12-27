"""提示词、引用和拒答规则。"""

from __future__ import annotations

import re

from finrag.types import Hit


def build_prompt(question: str, hits: list[Hit]) -> list[dict[str, str]]:
    """把问题和检索段落拼成模型消息。"""
    evidence = "\n".join(
        f"[{hit.chunk.doc}:{hit.chunk.page}] {hit.chunk.text}"
        for hit in hits
    )
    return [
        {"role": "system", "content": PROMPT_TEMPLATE},
        {"role": "user", "content": f"资料：\n{evidence}\n\n问题：{question}"},
    ]


def parse_citations(
    text: str,
    valid_pages: set[tuple[str, int]] | None = None,
) -> list[dict[str, object]]:
    """从回答中解析引用，可选地过滤不存在的文档页码。"""
    found: dict[tuple[str, int], dict[str, object]] = {}
    for doc, page in re.findall(r"\[([^\[\]:]+):(\d+)\]", text):
        item = (doc.strip(), int(page))
        if valid_pages is None or item in valid_pages:
            found.setdefault(item, {"doc": item[0], "page": item[1]})
    return list(found.values())


PROMPT_TEMPLATE = """你是财报助手。只根据资料回答。
如果资料没有答案，回答“资料中没有足够信息”，不要编造数字。
引用格式：[文档名:页码]。"""


def _prompt_template() -> str:
    return PROMPT_TEMPLATE
