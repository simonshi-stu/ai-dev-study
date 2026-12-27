"""短期消息裁剪和长期示例记忆。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from common import embed
from sqlagent import db

EXAMPLES_PATH = Path(__file__).resolve().parents[1] / "data" / "sqlagent_examples.json"
# 每次调用模型前发给模型的消息预算。模型和接口不同，按实际计费调整。
DEFAULT_MESSAGE_BUDGET_TOKENS = 6000


def message_budget() -> int:
    """从环境变量读消息预算；没设置时用默认值。"""
    raw = os.environ.get("SQLAGENT_MESSAGE_BUDGET_TOKENS", "").strip()
    if not raw:
        return DEFAULT_MESSAGE_BUDGET_TOKENS
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"SQLAGENT_MESSAGE_BUDGET_TOKENS 要是整数，收到 {raw!r}。") from exc


def message_tokens(message: dict[str, Any]) -> int:
    """用本地向量模型的分词器估算完整消息的 token，包含工具调用等字段。"""
    text = json.dumps(message, ensure_ascii=False, sort_keys=True)
    return embed.count_tokens(text)


def message_turns(messages: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """按 user 开始的新轮分组，工具调用和回复留在同一轮。"""
    turns: list[list[dict[str, Any]]] = []
    for message in messages:
        if not turns or message.get("role") == "user":
            turns.append([])
        turns[-1].append(message)
    return turns


def load_examples(path: Path | None = None) -> list[dict]:
    """读取本地人工确认的示例库；未建库时返回空列表。"""
    source = Path(path) if path else EXAMPLES_PATH
    if not source.exists():
        return []
    entries = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError("示例库必须是 JSON 列表。")
    return entries


def schema_ids(messages: list[dict]) -> set[str]:
    """表名和字段信息的调用编号。"""
    return {item["id"] for m in messages for item in m.get("tool_calls") or []
            if item.get("function", {}).get("name") in {"list_tables", "describe_table"}}


def prune_exchanges(messages: list[dict], budget: int) -> list[dict]:
    """先删普通旧调用，再删结构调用。一次请求多个工具时同步更新请求和回复。"""
    protected = schema_ids(messages)
    results = [m for m in messages if m.get("role") == "tool"]
    for result in sorted(results[:-1], key=lambda m: m.get("tool_call_id") in protected):
        if sum(map(message_tokens, messages)) <= budget:
            break
        identifier = result.get("tool_call_id")
        kept = []
        for m in messages:
            if m is result:
                continue
            if m.get("tool_calls"):
                calls = [c for c in m["tool_calls"] if c["id"] != identifier]
                if not calls:
                    continue
                m = {**m, "tool_calls": calls}
            kept.append(m)
        messages = kept
    return messages


def prepare_messages(messages: list[dict[str, Any]],
                     budget_tokens: int | None = None) -> list[dict[str, Any]]:
    """发给模型的消息：超预算才压缩，优先保留表结构。"""
    if budget_tokens is None:
        budget_tokens = message_budget()
    if sum(map(message_tokens, messages)) <= budget_tokens:
        return messages.copy()
    summarized = prune_exchanges(summarize_old_steps(messages), budget_tokens)
    try:
        return trim_messages(summarized, budget_tokens)
    except ValueError as exc:
        if str(exc) != "最新一轮超过预算。":
            raise
        original_error = exc
    latest = next((i for i in range(len(summarized) - 1, -1, -1)
                   if summarized[i].get("role") == "tool"), None)
    if latest is None:
        raise original_error
    if summarized[latest].get("tool_call_id") in schema_ids(summarized):
        return trim_messages([m for m in summarized
                              if not m.get("tool_calls") and m.get("role") != "tool"], budget_tokens)
    content = str(summarized[latest].get("content") or "")
    low, high, best = 0, len(content), None
    while low <= high:
        midpoint = (low + high) // 2
        candidate = list(summarized)
        candidate[latest] = {**candidate[latest], "content": json.dumps(
            {"truncated": True, "preview": content[:midpoint]}, ensure_ascii=False)}
        try:
            prepared = trim_messages(candidate, budget_tokens)
        except ValueError:
            high = midpoint - 1
        else:
            best = prepared
            low = midpoint + 1
    if best is None:
        raise original_error
    return best


def store_example(question: str, sql: str, result: dict, confirmed: bool,
                  path: Path | None = None) -> bool:
    """人工确认后写入示例库；should_store 不通过时不写，已有同一条也不重复写。"""
    if not should_store(question, sql, result, confirmed):
        return False
    target = Path(path) if path else EXAMPLES_PATH
    entries = load_examples(target)
    for entry in entries:
        if entry.get("question") == question and entry.get("sql") == sql:
            return False
    entries.append({"question": question, "sql": sql})
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


# ---------- 旧工具结果的一行摘要 ----------

def call_sql(messages: list[dict[str, Any]]) -> dict[str, str]:
    """工具调用编号到 SQL 参数的映射，用于给旧结果留下可追溯的一行。"""
    mapping: dict[str, str] = {}
    for message in messages:
        for item in message.get("tool_calls") or []:
            function = item.get("function") or {}
            raw = function.get("arguments") or "{}"
            try:
                arguments = json.loads(raw) if isinstance(raw, str) else dict(raw)
            except (TypeError, json.JSONDecodeError, ValueError):
                arguments = {}
            mapping[item.get("id")] = str(arguments.get("sql") or "")
    return mapping


def tool_summary(sql: str, content: str) -> str:
    """旧工具结果的一行摘要：执行的 SQL，加上行数或错误。"""
    prefix = f"历史结果：{sql or '未知 SQL'}，"
    try:
        data = json.loads(content or "")
    except (TypeError, json.JSONDecodeError):
        return prefix + "内容已省略"
    if not isinstance(data, dict):
        return prefix + "内容已省略"
    if data.get("error"):
        return prefix + f"出错：{data['error']}"
    rows = data.get("rows")
    total = data.get("total_rows")
    if total is None:
        total = len(rows) if isinstance(rows, list) else 0
    return prefix + f"共 {total} 行"


def trim_messages(messages: list[dict[str, Any]], budget_tokens: int) -> list[dict[str, Any]]:
    """保留全部 system 与最近完整轮；必要消息超预算时抛 ValueError。"""
    systems = [message for message in messages if message.get("role") == "system"]
    turns = message_turns([message for message in messages if message.get("role") != "system"])
    used = sum(message_tokens(message) for message in systems)
    if used > budget_tokens:
        raise ValueError("系统消息超过预算。")
    kept = []
    for turn in reversed(turns):
        cost = sum(message_tokens(message) for message in turn)
        if used + cost > budget_tokens:
            if not kept:
                raise ValueError("最新一轮超过预算。")
            break
        kept.insert(0, turn)
        used += cost
    return systems + [message for turn in kept for message in turn]


def summarize_old_steps(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """保留表结构和最新工具结果；其他旧工具结果保留编号和一行摘要。"""
    last_tool = next((i for i in range(len(messages) - 1, -1, -1)
                      if messages[i].get("role") == "tool"), None)
    sql_by_call = call_sql(messages)
    protected = schema_ids(messages)
    result = []
    for i, message in enumerate(messages):
        if message.get("role") == "tool" and i != last_tool and message.get("tool_call_id") not in protected:
            sql = sql_by_call.get(message.get("tool_call_id"), "")
            summary = tool_summary(sql, message.get("content"))
            result.append({**message, "content": summary})
        else:
            result.append(message)
    return result


def recall_examples(question: str, k: int = 3) -> list[dict]:
    """按向量点积降序取本地已验证示例；同分保持原顺序。"""
    examples = load_examples()
    if k <= 0 or not examples:
        return []
    vectors = embed.embed([question] + [row["question"] for row in examples])
    query = vectors[0]
    scored = []
    for example, vector in zip(examples, vectors[1:]):
        score = sum(a * b for a, b in zip(query, vector))
        scored.append((score, example))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [example for score, example in scored[:k]]


def should_store(question: str, sql: str, result: dict, confirmed: bool) -> bool:
    """只接受非空问题、只读 SQL、成功且无错误的结果和人工确认。"""
    if not isinstance(question, str) or not question.strip():
        return False
    if not isinstance(sql, str) or not sql.strip():
        return False
    if confirmed is not True or not isinstance(result, dict):
        return False
    if result.get("ok") is not True or result.get("error"):
        return False
    return db.is_select_only(sql)
