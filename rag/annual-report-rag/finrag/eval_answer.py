"""答案评测。"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from common import llm


def judge(question: str, gold: str, predicted: str) -> str:
    """判定回答是 correct、wrong 还是 refuse。"""
    messages = [
        {
            "role": "system",
            "content": (
                "你是严格的财报答案判分员。只输出 correct、wrong 或 refuse。"
                "数值相同、单位换算一致或合理四舍五入时判 correct；明确拒答判 refuse；其余判 wrong。"
            ),
        },
        {"role": "user", "content": f"问题：{question}\n标准答案：{gold}\n待判回答：{predicted}"},
    ]
    label = llm.chat(messages, temperature=0.0).text.strip().lower()
    return label if label in {"correct", "wrong", "refuse"} else "wrong"


def evaluate_answers(
    questions: list[dict],
    answer_fn: Callable[[str], Any],
    *,
    config: str,
) -> dict[str, Any]:
    """逐题让 answer_fn 回答，用 judge 判分，返回答案正确率、拒答率和每题耗时。

    questions 里每题要有 question 和 answer 两个键。answer_fn 可以返回一段文字，
    也可以返回带 text 字段的 Answer。
    """
    rows = []
    elapsed = 0.0
    for row in questions:
        start = time.perf_counter()
        reply = answer_fn(row["question"])
        ms = (time.perf_counter() - start) * 1000
        elapsed += ms
        text = getattr(reply, "text", reply)
        rows.append({
            "question": row["question"],
            "label": judge(row["question"], row["answer"], text),
            "ms": round(ms, 1),
        })
    total = len(rows)
    labels = [row["label"] for row in rows]
    return {
        "config": config,
        "total": total,
        "accuracy": labels.count("correct") / total if total else 0.0,
        "refusal_rate": labels.count("refuse") / total if total else 0.0,
        "ms_per_question": round(elapsed / total, 1) if total else 0.0,
        "rows": rows,
    }
