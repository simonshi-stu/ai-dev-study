"""重排序打分器的离线检查。测试里换掉打分器，不下载模型。"""

from __future__ import annotations

from common import rerank


class FakeScorer:
    """按段落长度打分的替身，接口和 CrossEncoder.predict 一致。"""

    def __init__(self, as_array: bool = False) -> None:
        self.calls: list[list[list[str]]] = []
        self.as_array = as_array

    def predict(self, pairs, **kwargs):
        self.calls.append([list(pair) for pair in pairs])
        values = [float(len(text)) for _, text in pairs]
        return _FakeArray(values) if self.as_array else values


class _FakeArray(list):
    def tolist(self):
        return list(self)


def test_score_pairs_returns_one_float_per_text(monkeypatch) -> None:
    scorer = FakeScorer()
    monkeypatch.setattr(rerank, "_scorer", scorer)

    assert rerank.score_pairs("revenue 2024", ["ab", "abc"]) == [2.0, 3.0]
    assert scorer.calls == [[["revenue 2024", "ab"], ["revenue 2024", "abc"]]]


def test_score_pairs_accepts_numpy_like_output(monkeypatch) -> None:
    monkeypatch.setattr(rerank, "_scorer", FakeScorer(as_array=True))

    assert rerank.score_pairs("q", ["abcd"]) == [4.0]


def test_empty_texts_do_not_load_the_model(monkeypatch) -> None:
    def fail():
        raise AssertionError("没有段落时不该加载模型。")

    monkeypatch.setattr(rerank, "_scorer", None)
    monkeypatch.setattr(rerank, "get_scorer", fail)

    assert rerank.score_pairs("q", []) == []


def test_set_scorer_switches_and_restores(monkeypatch) -> None:
    scorer = FakeScorer()
    rerank.set_scorer(scorer)
    try:
        assert rerank.get_scorer() is scorer
    finally:
        rerank.set_scorer(None)
    assert rerank._scorer is None


def test_model_name() -> None:
    assert rerank.MODEL_NAME == "BAAI/bge-reranker-base"
