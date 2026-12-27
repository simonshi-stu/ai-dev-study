"""按题核对证据和判分。"""

from __future__ import annotations


def evidence_outcomes(rows: list[tuple[bool, str]]) -> dict[str, int]:
    """每题按证据页命中与判分标签计数，另外两种组合单独核对。"""
    counts = {"hit_correct": 0, "hit_wrong": 0, "miss_refuse": 0, "miss_correct": 0}
    for hit, label in rows:
        if hit and label == "correct":
            counts["hit_correct"] += 1
        elif hit and label == "wrong":
            counts["hit_wrong"] += 1
        elif not hit and label == "refuse":
            counts["miss_refuse"] += 1
        elif not hit and label == "correct":
            counts["miss_correct"] += 1
    return counts


def judge_agreement(pairs: list[tuple[str, str]]) -> dict:
    """统计有效配对数、一致率、结论相反数和其他分歧数。"""
    paired = 0
    same = 0
    opposite = 0
    for left, right in pairs:
        if not left or not right:
            continue
        paired += 1
        if left == right:
            same += 1
        elif {left, right} == {"correct", "wrong"}:
            opposite += 1
    other = paired - same - opposite
    rate = same / paired if paired else None
    return {"paired": paired, "agreement": rate, "opposite": opposite, "other": other}
