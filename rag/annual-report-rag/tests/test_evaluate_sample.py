"""固定 50 题上的精排对照，全程使用替身。"""
from types import SimpleNamespace

from scripts import evaluate


def test_first_question_keeps_business_conditions():
    assert evaluate.first_question("Assume you are an analyst. Here's the question: what is FY22 sales? Round.") == "what is FY22 sales?"
    assert evaluate.first_question("If we exclude M&A, what grew? Explain.") == "If we exclude M&A, what grew?"
    assert evaluate.first_question("Compute 1.5 times sales. Round it.") == "Compute 1.5 times sales."


def test_sample_rerank_only_changes_pairs(monkeypatch):
    questions = [{"financebench_id": str(i), "question": f"Revenue {i}? Round it.", "answer": "5"}
                 for i in range(50)]
    pages = [{("a.pdf", 1)} for _ in questions]
    index = SimpleNamespace(chunks=[SimpleNamespace(company="A")])
    hits = [SimpleNamespace(chunk=SimpleNamespace(id=str(i), doc="a.pdf", page=i))
            for i in range(60)]
    reranked, generated = [], []

    def rerank(query, candidates, top_n):
        reranked.append((query, candidates))
        return candidates[:top_n]

    tools = SimpleNamespace(
        dense=lambda index, text, k: hits[:k], bm25=lambda index, text, k: hits[k:],
        rrf=lambda rankings: rankings[0] + rankings[1], rerank=rerank,
        extract_filter=lambda text, companies: {"company": None, "year": None},
        apply_filter=lambda candidates, company, year: candidates,
        closed_book=lambda text: "closed", build_prompt=lambda text, selected: text,
        judge=lambda *args: "correct", evaluate_retrieval=lambda *a, **kw: {})
    monkeypatch.setattr(evaluate.real_data, "evaluation_set",
                        lambda sample: (questions, pages) if sample else None)
    monkeypatch.setattr(evaluate.real_data, "load_index", lambda sample: index if sample else None)
    monkeypatch.setattr(evaluate, "_can_call_model", lambda: True)
    monkeypatch.setattr(evaluate, "product_tools", lambda: tools)
    monkeypatch.setattr(evaluate.llm, "chat", lambda text, **kw:
                        generated.append(text) or SimpleNamespace(text="answer"))
    metrics = evaluate.run_configured("all", with_answers=True, sample=True)
    assert [c["config_id"] for c in metrics["configs"]] == [
        "closed-book", "dense", "hybrid", "rerank", "filter", "rerank-short"]
    assert all(c["total"] == 50 for c in metrics["configs"])
    assert reranked[0] == ("Revenue 0? Round it.", hits)
    assert reranked[-50] == ("Revenue 0?", hits[:30])
    assert generated[-50:] == [q["question"] for q in questions]
