"""执行正确率和过程指标。

每题执行标准 SQL 和系统给出的 SQL，用 results_equal 判对错，再按难度汇总。
`evaluate()` 不调用模型：模型调用由 answer_fn 完成，这样离线夹具和真实数据
走同一条评测代码。评测分开记录步数、token、花费和每题耗时。
"""

from __future__ import annotations

import json
import os
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from common import llm
from common.trace import new_run_id
from sqlagent import db
from sqlagent.types import ToolResult

ROOT = Path(__file__).resolve().parents[1]
GRADING_TIMEOUT_S = 30


@dataclass
class SystemAnswer:
    """系统对一道题给出的 SQL，以及这一步的步数和 token 用量。"""

    sql: str
    steps: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


def results_equal(rows_a: list[dict[str, Any]], rows_b: list[dict[str, Any]]) -> bool:
    """按行集合比较两次查询结果，忽略行顺序。"""
    if len(rows_a) != len(rows_b):
        return False
    remaining = [tuple(row.values()) for row in rows_b]
    for row in rows_a:
        values = tuple(row.values())
        if values not in remaining:
            return False
        remaining.remove(values)
    return True


def summarize_usage(records: list[dict[str, Any]], input_price: float | None = None,
                    output_price: float | None = None) -> dict[str, Any]:
    """汇总 token；单价为空时读 sqlagent_price_per_million()，返回 input_tokens、output_tokens、cost_cny。"""
    default_input, default_output = sqlagent_price_per_million()
    input_price = default_input if input_price is None else input_price
    output_price = default_output if output_price is None else output_price
    inputs = 0
    outputs = 0
    for record in records:
        usage = record.get("usage") or {}
        inputs += usage.get("input_tokens", 0)
        outputs += usage.get("output_tokens", 0)
    cost = (inputs * input_price + outputs * output_price) / 1_000_000
    return {"input_tokens": inputs, "output_tokens": outputs, "cost_cny": cost}


# 估算用的单价，元 / 百万 token。默认值取自 deepseek-chat 2026-12 的公开价格，
# 服务商调价后改 .env 的 SQLAGENT_PRICE_INPUT_CNY_PER_M、SQLAGENT_PRICE_OUTPUT_CNY_PER_M。
DEFAULT_PRICE_INPUT = 2.0
DEFAULT_PRICE_OUTPUT = 8.0


def sqlagent_price_per_million() -> tuple[float, float]:
    """输入和输出的估算单价，元 / 百万 token。"""
    input_price = _env_float("SQLAGENT_PRICE_INPUT_CNY_PER_M", DEFAULT_PRICE_INPUT)
    output_price = _env_float("SQLAGENT_PRICE_OUTPUT_CNY_PER_M", DEFAULT_PRICE_OUTPUT)
    return input_price, output_price


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f".env 里的 {name}={raw!r} 不是数字。") from exc


def run_query(db_id: str, sql: str) -> ToolResult:
    """判分用：只读执行一条 SQL，取回全部行。给模型看的结果才截到 20 行。"""
    if not sql or not sql.strip():
        return ToolResult(False, error="系统没有给出 SQL。")
    with closing(db.open_readonly(db.database_path(db_id))) as conn:
        return db.run_readonly(conn, sql, timeout_s=GRADING_TIMEOUT_S, max_rows=sys.maxsize)


def _as_answer(value: Any) -> SystemAnswer:
    """answer_fn 可以返回 SystemAnswer、SQL 字符串、字典或 AgentResult。"""
    if isinstance(value, SystemAnswer):
        return value
    if isinstance(value, str):
        return SystemAnswer(sql=value)
    if isinstance(value, dict):
        return SystemAnswer(
            sql=str(value.get("sql") or ""),
            steps=int(value.get("steps") or 0),
            input_tokens=int(value.get("input_tokens") or 0),
            output_tokens=int(value.get("output_tokens") or 0),
        )
    return SystemAnswer(sql=str(getattr(value, "sql", "") or ""),
                        steps=int(getattr(value, "steps", 0) or 0))


def evaluate(questions: list[dict[str, Any]], answer_fn: Callable[[dict], Any], *,
             config: str, execute: Callable[[str, str], ToolResult] | None = None) -> dict:
    """逐题执行标准 SQL 和系统 SQL，返回总体和按难度分的执行正确率。"""
    execute = execute or run_query
    details: list[dict[str, Any]] = []
    by_difficulty: dict[str, dict[str, Any]] = {}
    correct = 0
    input_tokens = 0
    output_tokens = 0
    steps_total = 0
    failed = 0
    elapsed_ms = 0.0

    for item in questions:
        start = time.perf_counter()
        answer = _as_answer(answer_fn(item))
        ms = (time.perf_counter() - start) * 1000
        gold = execute(item["db_id"], item["sql"])
        actual = execute(item["db_id"], answer.sql)
        right = bool(gold.ok and actual.ok and results_equal(actual.rows, gold.rows))
        difficulty = item.get("difficulty") or "unknown"
        bucket = by_difficulty.setdefault(difficulty, {"total": 0, "correct": 0})
        bucket["total"] += 1
        bucket["correct"] += int(right)
        correct += int(right)
        steps_total += answer.steps
        input_tokens += answer.input_tokens
        output_tokens += answer.output_tokens
        failed += int(not actual.ok)
        elapsed_ms += ms
        details.append({
            "id": item.get("id"),
            "difficulty": difficulty,
            "question": item["question"],
            "correct": right,
            "sql": answer.sql,
            "gold_sql": item["sql"],
            "steps": answer.steps,
            "input_tokens": answer.input_tokens,
            "output_tokens": answer.output_tokens,
            "ms": round(ms, 3),
            "error": actual.error,
        })

    total = len(questions)
    for bucket in by_difficulty.values():
        bucket["accuracy"] = bucket["correct"] / bucket["total"] if bucket["total"] else 0.0
    usage = llm.Usage(input_tokens=input_tokens, output_tokens=output_tokens)
    return {
        "config": config,
        "total": total,
        "correct": correct,
        "accuracy": correct / total if total else 0.0,
        "avg_steps": steps_total / total if total else 0.0,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_cny": llm.estimate_cost_cny(usage),
        "ms_per_question": elapsed_ms / total if total else 0.0,
        "failed_queries": failed,
        "by_difficulty": by_difficulty,
        "questions": details,
    }


def paired_report(baseline: dict, agent: dict) -> dict:
    """同一批题上基线和 Agent 的差值。"""
    base_cost = baseline.get("cost_cny") or 0.0
    agent_cost = agent.get("cost_cny") or 0.0
    return {
        "n": agent.get("total", 0),
        "baseline_accuracy": baseline.get("accuracy", 0.0),
        "agent_accuracy": agent.get("accuracy", 0.0),
        "accuracy_difference_percentage_points":
            (agent.get("accuracy", 0.0) - baseline.get("accuracy", 0.0)) * 100,
        "cost_difference_cny": agent_cost - base_cost,
        "cost_ratio": agent_cost / base_cost if base_cost else None,
        "avg_steps_difference": agent.get("avg_steps", 0.0) - baseline.get("avg_steps", 0.0),
    }


def write_metrics(metrics: dict, run_id: str | None = None) -> Path:
    """把一次评测写到 runs/<运行编号>/metrics.json，供对比和复核使用。"""
    run = run_id or new_run_id()
    path = Path(os.environ.get("RUNS_DIR") or ROOT / "runs") / run / "metrics.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"run": run, **metrics}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
