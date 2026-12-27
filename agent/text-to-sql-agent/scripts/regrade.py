"""用已保存的 SQL 重新判分，不调用模型。先运行 scripts/download_data.py 下载 BIRD Mini-Dev。

    python scripts/regrade.py

逐题执行 results/ 里两组系统写出的 SQL 和标准 SQL，比较完整结果，并给出差值的配对重抽 95% 区间。
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.evaluate_sql import real_questions  # noqa: E402
from sqlagent.eval import results_equal, run_query  # noqa: E402

SEED = 20261214


def grade(name: str, gold: dict[str, dict]) -> dict[str, bool]:
    saved = json.loads((ROOT / "results" / f"report_80_{name}.json").read_text(encoding="utf-8"))
    marks = {}
    for row in saved["questions"]:
        item = gold[row["id"]]
        expected, actual = run_query(item["db_id"], item["sql"]), run_query(item["db_id"], row["sql"])
        marks[row["id"]] = expected.ok and actual.ok and results_equal(actual.rows, expected.rows)
        if marks[row["id"]] != row["correct"]:
            print(f"{name} 第 {row['id']} 题和保存的判分不同")
    print(f"{name}: {sum(marks.values())}/{len(marks)}")
    return marks


def main() -> int:
    gold = {item["id"]: item for item in real_questions()}
    baseline, agent = grade("baseline", gold), grade("agent", gold)
    ids, rng = sorted(baseline), random.Random(SEED)
    gains = sorted(sum(agent[i] - baseline[i] for i in rng.choices(ids, k=len(ids))) / len(ids) for _ in range(10000))
    print(f"差值 95% 区间：{gains[250] * 100:.1f} 到 {gains[9749] * 100:.1f} 个百分点")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
