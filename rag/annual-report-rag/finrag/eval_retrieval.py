"""检索评测。"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from common import trace
from finrag.types import Hit


def run_eval(
    questions: list[dict],
    predict: Callable[[str], str],
) -> dict[str, float | int]:
    """逐题调用 predict(question)，与标准答案精确匹配；返回 correct、total、accuracy，空列表准确率为 0.0。"""
    correct = 0
    for item in questions:
        if predict(item["question"]) == item["answer"]:
            correct += 1
    total = len(questions)
    return {
        "correct": correct,
        "total": total,
        "accuracy": correct / total if total else 0.0,
    }


def hit_at_k(
    hits: list[Hit],
    gold_pages: set[tuple[str, int]],
    k: int,
) -> bool:
    """前 k 个结果里是否包含标准证据页。"""
    if k <= 0:
        return False
    return any((hit.chunk.doc, hit.chunk.page) in gold_pages for hit in hits[:k])


def mrr(
    list_of_hits: list[list[Hit]],
    list_of_gold: list[set[tuple[str, int]]],
) -> float:
    """计算每题第一个正确结果的排名倒数的平均值。"""
    if not list_of_hits:
        return 0.0
    total = 0.0
    for hits, gold in zip(list_of_hits, list_of_gold):
        for rank, hit in enumerate(hits, start=1):
            if (hit.chunk.doc, hit.chunk.page) in gold:
                total += 1.0 / rank
                break
    return total / len(list_of_hits)


def evaluate_retrieval(
    rankings: list[list[Hit]],
    gold: list[set[tuple[str, int]]],
    *,
    config: str,
) -> dict[str, float | int | str]:
    """一批题的检索指标：hit@1、hit@3、hit@5 和 MRR。config 是实验表里的配置名。"""
    total = len(rankings)
    if not total:
        return {"config": config, "total": 0,
                "hit@1": 0.0, "hit@3": 0.0, "hit@5": 0.0, "mrr": 0.0}
    return {
        "config": config,
        "total": total,
        "hit@1": sum(hit_at_k(hits, pages, 1) for hits, pages in zip(rankings, gold)) / total,
        "hit@3": sum(hit_at_k(hits, pages, 3) for hits, pages in zip(rankings, gold)) / total,
        "hit@5": sum(hit_at_k(hits, pages, 5) for hits, pages in zip(rankings, gold)) / total,
        "mrr": mrr(rankings, gold),
    }


def write_metrics(metrics: dict, run_id: str | None = None) -> Path:
    """把一次运行的指标写到 runs/<运行编号>/metrics.json，返回写好的路径。"""
    run = run_id or trace.new_run_id()
    path = trace.runs_dir() / run / "metrics.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump({"run": run, **metrics}, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path
