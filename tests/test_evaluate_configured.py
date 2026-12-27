"""真实评测配置的离线集成检查：模型、向量和精排都使用替身。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from common import embed, llm, rerank
from finrag.types import Chunk, Index


ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def evaluator():
    spec = importlib.util.spec_from_file_location("configured_evaluate", ROOT / "scripts" / "evaluate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def experiment(evaluator, monkeypatch):
    chunks = [
        Chunk("other", "OTHER_2023_10K.pdf", "OTHER", 2023, 1, "revenue other"),
        Chunk("nova", "NOVA_2024_10K.pdf", "NOVA", 2024, 2, "revenue nova 2024"),
    ]
    questions = [
        {"financebench_id": str(i), "question": f"NOVA 2024 revenue question {i}?",
         "answer": f"gold {i}"}
        for i in range(18)
    ]
    gold = [{("NOVA_2024_10K.pdf", 2)} for _ in questions]
    index = Index(chunks=chunks, dense=[[1.0, 0.0], [0.8, 0.6]])
    monkeypatch.setattr(evaluator.real_data, "evaluation_set", lambda: (questions, gold))
    monkeypatch.setattr(evaluator.real_data, "load_index", lambda: index)
    monkeypatch.setattr(evaluator, "_can_call_model", lambda: True)

    class Encoder:
        def encode(self, texts, **kwargs):
            return [[1.0, 0.0] for _ in texts]

    class Scorer:
        def predict(self, pairs):
            return [1.0 if "nova" in text else 0.0 for _, text in pairs]

    embed.set_encoder(Encoder())
    rerank.set_scorer(Scorer())
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append((messages, kwargs))
        system = messages[0]["content"]
        if "判分员" in system:
            return llm.ChatResult("correct")
        if "提取公司和年份" in system:
            return llm.ChatResult(json.dumps({"company": "NOVA", "year": 2024}))
        return llm.ChatResult("generated answer")

    monkeypatch.setattr(llm, "chat", fake_chat)
    yield questions, calls
    rerank.set_scorer(None)


def test_all_configs_run_the_package_functions(evaluator, experiment):
    questions, calls = experiment
    result = evaluator.run_configured("all", with_answers=True)

    assert [config["config_id"] for config in result["configs"]] == [
        "closed-book", "dense", "hybrid", "rerank", "filter",
    ]
    assert result["configs"][0]["exact_match_correct"] == 0
    assert result["configs"][0]["exact_match_accuracy"] == 0
    for config in result["configs"]:
        assert config["total"] == 18
        assert config["accuracy"] == 1
        assert config["refusal_rate"] == 0
        for row, question in zip(config["rows"], questions):
            assert (row["id"], row["question"], row["gold_answer"]) == (
                question["financebench_id"], question["question"], question["answer"])
            assert row["predicted"] == "generated answer"
            assert row["label"] == "correct"
    assert result["configs"][1]["rows"][0]["retrieved"][0]["id"] == "other"
    assert result["configs"][3]["rows"][0]["retrieved"][0]["id"] == "nova"
    assert [hit["id"] for hit in result["configs"][4]["rows"][0]["retrieved"]] == ["nova"]
    assert result["configs"][4]["rows"][0]["filter"] == {"company": "NOVA", "year": 2024}
    assert len(calls) == 18 * (5 * 2 + 1)
    assert all(len(messages) == 2 for messages, _ in calls)


def test_closed_book_does_not_load_index_or_include_evidence(evaluator, experiment, monkeypatch):
    _, calls = experiment
    monkeypatch.setattr(evaluator.real_data, "load_index", lambda: pytest.fail("index loaded"))
    result = evaluator.run_configured("closed-book", with_answers=True)
    assert "hit@5" not in result
    assert "retrieved" not in result["rows"][0]
    assert all("资料：" not in messages[-1]["content"] for messages, _ in calls)


def test_filter_fallback_and_invalid_judge_output(evaluator, experiment, monkeypatch):
    def fake_chat(messages, **kwargs):
        if "提取公司和年份" in messages[0]["content"]:
            return llm.ChatResult('{"company":"MISSING","year":2024}')
        if "判分员" in messages[0]["content"]:
            return llm.ChatResult("not a label")
        return llm.ChatResult("answer")

    monkeypatch.setattr(llm, "chat", fake_chat)
    result = evaluator.run_configured("filter", with_answers=True)
    assert all(row["filter_fallback"] for row in result["rows"])
    assert all(row["retrieved"][0]["id"] == "nova" for row in result["rows"])
    assert result["accuracy"] == 0
    assert all(row["label"] == "wrong" for row in result["rows"])


def test_explicit_authorization_and_complete_dataset_required(evaluator, experiment, monkeypatch):
    _, calls = experiment
    with pytest.raises(ValueError, match="--with-answers"):
        evaluator.run_configured("all")
    with pytest.raises(ValueError, match="--with-answers"):
        evaluator.run_configured("filter")
    monkeypatch.setattr(evaluator, "_can_call_model", lambda: False)
    with pytest.raises(RuntimeError, match="密钥"):
        evaluator.run_configured("dense", with_answers=True)
    monkeypatch.setattr(evaluator.real_data, "evaluation_set", lambda: ([{"question": "q"}], [set()]))
    with pytest.raises(ValueError, match="18"):
        evaluator.run_configured("dense")
    assert calls == []


def test_retrieval_only_does_not_call_model(evaluator, experiment, monkeypatch):
    _, calls = experiment
    monkeypatch.setattr(evaluator, "_can_call_model", lambda: pytest.fail("checked credentials"))
    result = evaluator.run_configured("hybrid")
    assert result["total"] == 18
    assert result["hit@5"] == 1
    assert "predicted" not in result["rows"][0]
    assert calls == []
