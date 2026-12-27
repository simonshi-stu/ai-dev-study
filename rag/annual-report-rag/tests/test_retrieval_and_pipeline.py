"""检索、过滤、引用和完整问答流程。模型、向量和重排序都用替身。"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from common import embed, llm, rerank
from finrag import app as app_module
from finrag import generate, parse, pipeline, retrieve
from finrag.eval_retrieval import hit_at_k, mrr
from finrag.index import search_bm25
from finrag.types import Chunk, Hit, Index

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CHUNKS = [
    Chunk("nova-24", "NOVA_2024_10K.pdf", "NOVA", 2024, 1, "Total revenue was 120 million usd"),
    Chunk("nova-23", "NOVA_2023_10K.pdf", "NOVA", 2023, 1, "Total revenue was 100 million usd"),
    Chunk("orbit-24", "ORBIT_2024_10K.pdf", "ORBIT", 2024, 4, "Lease risk and cash flow"),
]


def test_parse_pdf_keeps_file_name_and_zero_based_pages():
    pages = parse.parse_pdf(FIXTURES / "NOVA_2024_10K.pdf")
    assert pages and pages[0].doc == "NOVA_2024_10K.pdf"
    assert [p.page for p in pages] == list(range(len(pages)))


def test_bm25_only_returns_chunks_with_matching_words():
    index = Index(CHUNKS, [[1.0]] * 3)
    assert [h.chunk.id for h in search_bm25(index, "lease risk", k=3)] == ["orbit-24"]
    assert search_bm25(index, "nothing matches", k=3) == []


def test_rrf_rewards_chunks_found_by_both_retrievers():
    a, b, c = (Hit(chunk, 0.0, rank) for rank, chunk in enumerate(CHUNKS, 1))
    fused = retrieve.rrf([[a, b], [Hit(b.chunk, 0.0, 1), Hit(c.chunk, 0.0, 2)]])
    assert fused[0].chunk.id == "nova-23"
    assert [h.rank for h in fused] == [1, 2, 3]


def test_filter_and_retrieval_metrics():
    hits = [Hit(chunk, 1.0, i) for i, chunk in enumerate(CHUNKS, 1)]
    assert [h.chunk.id for h in retrieve.apply_filter(hits, "NOVA", 2023)] == ["nova-23"]
    gold = {("NOVA_2023_10K.pdf", 1)}
    assert not hit_at_k(hits, gold, 1) and hit_at_k(hits, gold, 2)
    assert mrr([hits], [gold]) == 0.5


def test_citations_must_point_to_retrieved_pages():
    text = "120 [NOVA_2024_10K.pdf:1]，另见 [FAKE.pdf:9]"
    assert generate.parse_citations(text, {("NOVA_2024_10K.pdf", 1)}) == [{"doc": "NOVA_2024_10K.pdf", "page": 1}]


@pytest.fixture
def client(monkeypatch):
    class Encoder:
        def encode(self, texts, **kwargs):
            return [[1.0, 0.0] for _ in texts]

    class Scorer:
        def predict(self, pairs):
            return [float("revenue" in text) for _, text in pairs]

    calls = []

    def chat(messages, **kwargs):
        calls.append(messages)
        if "提取公司和年份" in messages[0]["content"]:
            return llm.ChatResult(json.dumps({"company": "NOVA", "year": 2024}))
        if "改写" in messages[0]["content"]:
            return llm.ChatResult(json.dumps({"question": "NOVA 2024 revenue?"}))
        return llm.ChatResult("120 [NOVA_2024_10K.pdf:1] [ORBIT_2024_10K.pdf:4]")

    embed.set_encoder(Encoder())
    rerank.set_scorer(Scorer())
    monkeypatch.setattr(llm, "chat", chat)
    monkeypatch.setattr(app_module, "load_index_if_present", lambda: False)
    pipeline.set_index(Index(CHUNKS, [[1.0, 0.0]] * 3))
    with TestClient(app_module.app) as test_client:
        yield test_client, calls
    pipeline.set_index(None)
    rerank.set_scorer(None)


def test_ask_filters_then_answers_with_verified_citations(client):
    test_client, calls = client
    reply = test_client.post("/ask", json={"question": "NOVA 2024 revenue?"})
    assert reply.status_code == 200
    body = reply.json()
    # 模型引用了被过滤掉的 ORBIT，程序核对后去掉
    assert body["citations"] == [{"doc": "NOVA_2024_10K.pdf", "page": 1}]
    assert "NOVA_2023" not in calls[-1][-1]["content"]
    assert len(calls) == 2  # 抽取过滤条件、生成；没有历史就不改写


def test_follow_up_question_is_rewritten_first(client):
    test_client, calls = client
    history = [{"role": "user", "content": "NOVA 2024 revenue?"}, {"role": "assistant", "content": "120"}]
    assert test_client.post("/ask", json={"question": "那净利润呢？", "history": history}).status_code == 200
    assert "改写" in calls[0][0]["content"] and len(calls) == 3
