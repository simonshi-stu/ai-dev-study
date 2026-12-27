"""小数据检查切块窗口、季度文件元数据和完全相同文本的向量复用。"""

import re
from types import SimpleNamespace

import pytest

from finrag.types import Chunk, Page
from scripts import build_index_variants as build


@pytest.mark.parametrize("size,overlap,count", [(250, 50, 4), (600, 80, 2)])
def test_windows_preserve_source_and_identity(monkeypatch, size, overlap, count):
    def tokenizer(text, **kwargs):
        return {"offset_mapping": [m.span() for m in re.finditer(r"\S+", text)]}

    monkeypatch.setattr(build.embed, "get_encoder", lambda: SimpleNamespace(tokenizer=tokenizer))
    doc = "NORTH_WIND_2021Q3_10Q.pdf"
    words = [f"USD{i},500" for i in range(751)]
    source = "  ".join(words)
    blocks = build.rechunk({doc: [Page(doc, 4, source), Page(doc, 5, "")]}, size)
    assert len(blocks) == count
    assert blocks[0].text == "  ".join(words[:size])
    assert blocks[-1].text.endswith(words[-1])
    for i, block in enumerate(blocks):
        assert (block.company, block.year, block.doc) == ("NORTH_WIND", 2021, doc)
        assert (block.page, block.id) == (4, f"{doc}-p4-c{i}")
        if i:
            assert blocks[i-1].text.split()[-overlap:] == block.text.split()[:overlap]


def test_embed_only_unseen_exact_text(monkeypatch):
    batches = []

    def encode(texts):
        batches.append(texts)
        return [[float(i)] for i, _ in enumerate(texts, 1)]

    monkeypatch.setattr(build.embed, "embed", encode)
    texts = ["Q1", "Q2", "Q1", "q2", "Q2"]
    blocks = [Chunk(str(i), "A.pdf", "A", 2023, i, text) for i, text in enumerate(texts)]
    vectors = {"Q1": [0.]}
    result, fresh = build.encode(blocks, vectors)
    assert batches == [["Q2", "q2"]]
    assert fresh == 2
    assert result.chunks == blocks
    assert result.dense == [[0.], [1.], [0.], [2.], [1.]]
    assert build.encode(blocks, vectors)[1] == 0
    assert len(batches) == 1
