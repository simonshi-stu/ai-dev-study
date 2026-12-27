"""向量化。

用 sentence-transformers 加载 BAAI/bge-small-en-v1.5，输出长度为 1 的向量。
这个模型一次最多读 512 个 token，超出的部分会被丢弃，所以切块时要用它自己的分词器数 token。

模型在第一次用到时才加载。测试里用 set_encoder() 换成假的编码器，不下载模型。
sentence-transformers 还没写进 requirements.txt，用到真实模型的任务再加。
"""

from __future__ import annotations

import math
from typing import Any, Protocol, Sequence

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MAX_TOKENS = 512


class Encoder(Protocol):
    """编码器要有的两样东西，和 SentenceTransformer 的同名接口一致。"""

    tokenizer: Any

    def encode(self, sentences: list[str], **kwargs: Any) -> Any: ...


_encoder: Encoder | None = None


def set_encoder(encoder: Encoder | None) -> None:
    """换掉编码器。传 None 恢复为真实模型（下次用到时加载）。"""
    global _encoder
    _encoder = encoder


def get_encoder() -> Encoder:
    """返回当前的编码器，第一次调用时加载真实模型。"""
    global _encoder
    if _encoder is None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as e:
            raise RuntimeError(
                "没有安装 sentence-transformers。"
                "先运行 pip install -r requirements.txt。") from e
        # 模型文件由 Hugging Face 下载，位置可用 HF_HOME 指定
        _encoder = SentenceTransformer(MODEL_NAME)
    return _encoder


def _normalize(vec: Sequence[float]) -> list[float]:
    """缩放到长度 1。零向量原样返回全 0。"""
    v = [float(x) for x in vec]
    norm = math.sqrt(sum(x * x for x in v))
    if norm == 0.0:
        return v
    return [x / norm for x in v]


def embed(texts: list[str]) -> list[list[float]]:
    """把一组文字变成向量，每个向量长度为 1。空列表返回空列表。"""
    if isinstance(texts, str):
        raise TypeError("embed() 要的是文字列表。只有一句时用 embed_one()，或写成 embed([text])。")
    if not texts:
        return []
    raw = get_encoder().encode(list(texts), normalize_embeddings=True)
    rows = raw.tolist() if hasattr(raw, "tolist") else raw
    # 编码器已经归一化过；这里再做一次，保证换了编码器也成立
    return [_normalize(row) for row in rows]


def embed_one(text: str) -> list[float]:
    """把一句文字变成向量。"""
    return embed([text])[0]


def count_tokens(text: str) -> int:
    """用向量模型自己的分词器数 token，不含开头和结尾的特殊符号。"""
    tok = get_encoder().tokenizer
    return len(tok.encode(text, add_special_tokens=False))


def is_truncated(text: str) -> bool:
    """这段文字放进向量模型时会不会被截掉一部分。开头和结尾各占一个特殊符号。"""
    return count_tokens(text) + 2 > MAX_TOKENS
