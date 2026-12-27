"""重排序打分。

用 sentence-transformers 的 CrossEncoder 加载 BAAI/bge-reranker-base，
把问题和候选段落成对送进模型，直接输出一个相关性分数。

模型在第一次用到时才加载。测试里用 set_scorer() 换成一个按规则打分的替身，不下载模型。
"""

from __future__ import annotations

from typing import Any, Protocol, Sequence

MODEL_NAME = "BAAI/bge-reranker-base"
# 这个模型一次最多读 512 个 token，和向量模型的上限相同，但分词器不是同一套。
MAX_TOKENS = 512


class Scorer(Protocol):
    """打分器要有的接口，和 CrossEncoder 的 predict 一致。"""

    def predict(self, pairs: list[list[str]], **kwargs: Any) -> Any: ...


_scorer: Scorer | None = None


def set_scorer(scorer: Scorer | None) -> None:
    """换掉打分器。传 None 恢复为真实模型（下次用到时加载）。"""
    global _scorer
    _scorer = scorer


def get_scorer() -> Scorer:
    """返回当前的打分器，第一次调用时加载真实模型。"""
    global _scorer
    if _scorer is None:
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as e:
            raise RuntimeError(
                "没有安装 sentence-transformers。"
                "先运行 pip install -r requirements.txt。") from e
        # 模型文件由 Hugging Face 下载，位置可用 HF_HOME 指定
        _scorer = CrossEncoder(MODEL_NAME)
    return _scorer


def score_pairs(query: str, texts: Sequence[str]) -> list[float]:
    """给问题和每个候选段落打一个相关性分数，分数越高越相关。

    texts 为空时返回空列表，不加载模型。
    """
    texts = list(texts)
    if not texts:
        return []
    pairs = [[query, text] for text in texts]
    raw = get_scorer().predict(pairs)
    values = raw.tolist() if hasattr(raw, "tolist") else raw
    return [float(value) for value in values]
