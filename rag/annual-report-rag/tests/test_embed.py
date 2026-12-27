import math
import os

import pytest

from common import embed


class FakeTokenizer:
    """按空格切词，够测试数 token 的接口。"""

    def encode(self, text, add_special_tokens=True):
        ids = list(range(len(text.split())))
        return [101] + ids + [102] if add_special_tokens else ids


class FakeArray(list):
    """模拟 numpy 数组的 tolist()。"""

    def tolist(self):
        return [list(row) for row in self]


class FakeEncoder:
    """不下载模型的替身。故意返回没有归一化的向量，检查 embed() 自己会归一化。"""

    def __init__(self, as_array=False):
        self.tokenizer = FakeTokenizer()
        self.as_array = as_array
        self.calls = []

    def encode(self, sentences, **kwargs):
        self.calls.append((list(sentences), kwargs))
        rows = []
        for s in sentences:
            if s == "":
                rows.append([0.0, 0.0, 0.0])
            else:
                rows.append([float(len(s)), float(s.count("a")) + 1.0, 2.0])
        return FakeArray(rows) if self.as_array else rows


def norm(v):
    return math.sqrt(sum(x * x for x in v))


@pytest.fixture
def fake():
    enc = FakeEncoder()
    embed.set_encoder(enc)
    return enc


def test_embed_returns_unit_vectors(fake):
    vecs = embed.embed(["apple revenue", "banana"])
    assert len(vecs) == 2
    for v in vecs:
        assert len(v) == 3
        assert norm(v) == pytest.approx(1.0)
        assert all(isinstance(x, float) for x in v)


def test_embed_asks_encoder_to_normalize(fake):
    embed.embed(["a"])
    assert fake.calls[0][1].get("normalize_embeddings") is True


def test_embed_accepts_numpy_like_output():
    embed.set_encoder(FakeEncoder(as_array=True))
    (v,) = embed.embed(["abc"])
    assert norm(v) == pytest.approx(1.0)


def test_empty_list_does_not_call_encoder(fake):
    assert embed.embed([]) == []
    assert fake.calls == []


def test_single_string_is_a_clear_error(fake):
    with pytest.raises(TypeError, match="embed_one"):
        embed.embed("apple")


def test_embed_one_matches_embed(fake):
    assert embed.embed_one("apple") == embed.embed(["apple"])[0]


def test_zero_vector_stays_zero(fake):
    assert embed.embed([""]) == [[0.0, 0.0, 0.0]]


def test_count_tokens_uses_model_tokenizer_without_special_tokens(fake):
    assert embed.count_tokens("net revenue was high") == 4


def test_truncation_boundary_is_512_including_special_tokens(fake):
    assert embed.is_truncated(" ".join(["w"] * 510)) is False
    assert embed.is_truncated(" ".join(["w"] * 511)) is True


def test_model_constants_match_spec():
    assert embed.MODEL_NAME == "BAAI/bge-small-en-v1.5"
    assert embed.MAX_TOKENS == 512


@pytest.mark.real_model
@pytest.mark.skipif(os.environ.get("RUN_REAL_MODEL") != "1",
                    reason="需要下载真实向量模型。设 RUN_REAL_MODEL=1 才运行。")
def test_real_model_loads_and_embeds():
    pytest.importorskip("sentence_transformers")
    embed.set_encoder(None)
    a, b, c = embed.embed(["Apple revenue in 2022", "Apple's 2022 net sales", "SQLite foreign keys"])
    assert len(a) == 384
    assert norm(a) == pytest.approx(1.0, abs=1e-5)
    sim = lambda x, y: sum(p * q for p, q in zip(x, y))
    assert sim(a, b) > sim(a, c)
    assert embed.count_tokens("Apple revenue") > 0
