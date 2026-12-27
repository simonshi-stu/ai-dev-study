"""分组、检索顺序、截断指标及报告保护。"""
import json
from types import SimpleNamespace

import pytest

from finrag.types import Chunk, Hit, Index
from scripts import tune


def test_frozen_split_is_exact():
    ids = json.loads((tune.SPLIT.parent / "financebench_sample.json").read_text())["ids"]
    split = json.loads(tune.SPLIT.read_text())
    assert split == tune.split_ids(list(reversed(ids)))
    assert len(split["tune"]) == len(split["report"]) == 25
    assert not set(split["tune"]) & set(split["report"])


def test_query_variants_keep_conditions():
    q = "What is FY2020 income? Use 2019 prices. Give a response to the question by relying on X."
    assert tune.rewrite(q, "原文") == q
    assert tune.rewrite(q, "首句") == "What is FY2020 income?"
    assert tune.rewrite(q, "去套话") == "What is FY2020 income? Use 2019 prices."


def test_filter_order_and_fallback():
    chunks = [Chunk(str(i), "doc", co, year, i, "x")
              for i, (co, year) in enumerate([("X", 2020), ("X", 2021), ("Y", 2020)])]
    index = Index(chunks, [[1], [2], [3]])
    seen = []

    def search(source, query, k):
        seen.append(source.dense)
        return [Hit(source.chunks[0], 1.0, 1)]

    tools = SimpleNamespace(dense=search, bm25=search, rrf=lambda groups: groups[0],
                            apply_filter=lambda hits, c, y: [h for h in hits if h.chunk.year == y],
                            rerank=lambda q, hits, top_n: hits)
    conditions = {"company": "X", "year": 2021}
    hits, fallback = tune.retrieve(index, "q", conditions, tune.BASE, tools)
    assert fallback and hits[0].chunk.page == 0
    hits, fallback = tune.retrieve(index, "q", conditions, tune.Setting(before=True), tools)
    assert not fallback and hits[0].chunk.page == 1
    assert seen == [index.dense, index.dense, [[2]], [[2]]]
    assert tune.subset(index, {"company": "Z"}) == (index, True)


def test_ranks_and_priority():
    row = tune.metrics([{"rank": n} for n in (1, 5, 10, None)])
    assert row["hit@1"] == .25 and row["hit@5"] == .5 and row["hit@10"] == .75
    assert row["mrr"] == pytest.approx(.325)
    assert tune.score(row) > tune.score({**row, "hit@5": .4, "mrr": .4})


def test_report_cannot_be_reselected(tmp_path):
    tune.once(tmp_path, [tune.BASE, tune.Setting(k=10)])
    with pytest.raises(FileExistsError):
        tune.once(tmp_path, [tune.BASE, tune.Setting(k=15)])
