"""离线替身编码器：不下载模型也能跑通检索流程，不代表真实检索效果。"""

from __future__ import annotations

from common import embed


class ToyTokenizer:
    def encode(self, text: str, add_special_tokens: bool = True):
        tokens = text.split()
        return [101, *tokens, 102] if add_special_tokens else tokens


class ToyEncoder:
    """按几个固定概念编码，忽略数字，用来离线复现检索现象。"""

    concepts = (
        ("revenue", ("revenue", "收入", "sales")),
        ("operating_income", ("operating income", "营业利润")),
        ("net_income", ("net income", "净利润")),
        ("cash_flow", ("cash flow", "现金流")),
        ("risk", ("risk", "风险")),
        ("company", ("nova robotics", "公司")),
    )

    def __init__(self) -> None:
        self.tokenizer = ToyTokenizer()

    def _vector(self, text: str) -> list[float]:
        tokens = self.tokenizer.encode(text, add_special_tokens=False)
        visible = " ".join(tokens[: embed.MAX_TOKENS - 2]).lower()
        return [
            float(sum(visible.count(word) for word in words))
            for _, words in self.concepts
        ]

    def encode(self, sentences: list[str], **kwargs):
        return [self._vector(text) for text in sentences]
