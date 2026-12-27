"""手写工具调用循环。"""

from __future__ import annotations

from typing import Any

import html
import json
import re
from contextlib import closing

from common import llm
from common.trace import Trace
from sqlagent import baseline, db, memory, tools
from sqlagent.types import AgentResult, ToolContext


def dispatch_tool(name: str, arguments: dict, ctx: ToolContext) -> Any:
    """把模型请求分发到对应的工具。"""
    if name in ("run_sql", "submit_sql"):
        return tools.run_sql(ctx, **arguments)
    if name == "recall_examples":
        return tools.recall_examples(**arguments)
    functions = {
        "list_tables": tools.list_tables,
        "describe_table": tools.describe_table,
        "search_values": tools.search_values,
    }
    if name not in functions:
        raise ValueError(f"未知工具：{name}")
    return functions[name](ctx, **arguments)


AGENT_PROMPT = (
    "使用工具查询数据库。run_sql 仅用于探索，遇到错误先看表结构再修正。"
    "得到答案后必须调用 submit_sql 提交最终 SQL，不要直接回答。"
    + baseline.OUTPUT_RULE
)

SUBMIT_SQL_SPEC = {
    "name": "submit_sql",
    "description": "提交最终只读 SQLite 查询。成功后结束，失败时根据错误修正。",
    "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
}


def model_tools() -> list[dict]:
    """把扁平的工具说明转成模型接口需要的格式。"""
    return [{"type": "function", "function": spec} for spec in [*tools.TOOL_SPECS, SUBMIT_SQL_SPEC]]


def assistant_tool_message(reply: llm.ChatResult) -> dict:
    """把模型返回的工具请求转换为可放入历史的消息。"""
    return {
        "role": "assistant", "content": reply.text or None,
        "tool_calls": [
            {"id": call.id, "type": "function", "function": {
                "name": call.name,
                "arguments": call.raw_arguments or json.dumps(call.arguments, ensure_ascii=False),
            }} for call in reply.tool_calls
        ],
    }


def record_tool_result(trace: Trace, call: llm.ToolCall, message: dict) -> dict:
    """记录一条工具结果并返回解码后的内容。"""
    data = json.loads(message["content"])
    trace.step("tool", call.name, call.arguments, data)
    return data


def completed_calls(messages: list[dict]) -> list[tuple[dict, str]]:
    """将工具请求和回复按编号配对，保留原始结果供再次使用。"""
    results = {m["tool_call_id"]: m["content"] for m in messages if m.get("role") == "tool"}
    history = []
    for message in messages:
        for item in message.get("tool_calls") or []:
            if item["id"] not in results:
                continue
            function = item["function"]
            try:
                arguments = json.loads(function.get("arguments") or "{}")
            except (TypeError, json.JSONDecodeError):
                continue
            history.append(({"name": function["name"], "arguments": arguments}, results[item["id"]]))
    return history


def append_tool_result(messages: list[dict], trace: Trace, call: llm.ToolCall,
                       ctx: ToolContext) -> dict:
    """重复时复用结果，连续第三次起拒绝。每次都用当前请求编号记录回复。"""
    # 模型跨轮复用编号时，给新请求及其回复分配同一个未用编号。
    used = {m.get("tool_call_id") for m in messages if m.get("role") == "tool"}
    if call.id in used:
        request = next(m for m in reversed(messages) if m.get("tool_calls"))
        item = next(c for c in request["tool_calls"] if c["id"] == call.id)
        used.update(c["id"] for c in request["tool_calls"])
        index = len(messages)
        while f"call_local_{index}" in used:
            index += 1
        item["id"] = f"call_local_{index}"
        call = llm.ToolCall(item["id"], call.name, call.arguments, call.raw_arguments)
    current = {"name": call.name, "arguments": call.arguments}
    history = completed_calls(messages)
    previous = [request for request, _ in history]
    if is_repeat(current, previous):
        if previous[-2:] == [current, current]:
            data = {"ok": False, "error": "连续重复调用，请换一种方法", "repeat_rejected": True}
        else:
            for request, content in reversed(history):
                if request == current:
                    data = json.loads(content)
                    if not isinstance(data, dict):
                        data = {"result": data}
                    if not data.get("repeat_rejected"):
                        data["note"] = "结果和上次相同"
                        break
        message = {"role": "tool", "tool_call_id": call.id,
                   "content": json.dumps(data, ensure_ascii=False)}
    else:
        message = execute_tool_call(
            {"id": call.id, "name": call.name, "arguments": call.arguments}, ctx)
    messages.append(message)
    return record_tool_result(trace, call, message)


def record_final(trace: Trace, reply: llm.ChatResult | None, sql: str, rows: list[dict]) -> None:
    """记录最终回复或步数用完时的结果。"""
    finished = reply is not None and not reply.tool_calls
    trace.step("final", "answer" if finished else "step_limit", None,
               {"text": reply.text if finished else "", "sql": sql, "rows": rows})


def ask_model(trace: Trace, messages: list[dict], *, use_tools: bool) -> llm.ChatResult:
    """记录每次实际发送的消息条数及用量，包括两次收尾机会。"""
    prepared = memory.prepare_messages(messages)
    reply = llm.chat(prepared, tools=model_tools() if use_tools else None)
    trace.step("llm", "chat" if use_tools else "final_sql", messages, reply.to_dict(),
               usage=reply.usage, sent_messages={
                   "count": len(prepared),
                   "estimated_tokens": sum(memory.message_tokens(m) for m in prepared),
               })
    return reply


def final_query(text: str) -> str:
    """先解代码块，再剥掉说明、工具调用标记或 JSON 参数。"""
    # 先限定到 sql 参数，避免从别的参数（例如问题原文）误取 SELECT。
    if re.search(r"<(?:[｜|]+DSML|tool_call\b|parameter\b)", text, re.I):
        field = re.search(
            r"""<(?:[｜|]+DSML[｜|]+\s+)?parameter\b[^>]*\bname=["']sql["'][^>]*>(.*?)</(?:[｜|]+DSML[｜|]+\s+)?parameter>""",
            text, re.I | re.S)
        if field:
            text = html.unescape(field.group(1))
        else:
            block = re.search(r"<tool_call>(.*?)</tool_call>", text, re.I | re.S)
            if not block:
                return ""
            text = block.group(1)
    sql = baseline.extract_sql(text).strip()
    try:
        obj = json.loads(sql)
    except ValueError:
        obj = None
    if isinstance(obj, dict):
        params = obj.get("arguments", obj.get("parameters", obj))
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except ValueError:
                return ""
        if not isinstance(params, dict) or not isinstance(params.get("sql"), str):
            return ""
        sql = params["sql"].strip()
    start = re.search(r"(?i)\b(?:SELECT|WITH)\b", sql)
    if not start:
        return ""
    sql = sql[start.start():]
    sql = re.split(r"</(?:[｜|]+DSML|parameter|sql|tool_call)|\n\s*\n(?:说明|解释|Explanation)", sql,
                   maxsplit=1, flags=re.I)[0]
    return sql.strip()


def finish_query(trace: Trace, messages: list[dict], conn, db_id: str, last_sql: str):
    """未正式交卷时关闭工具。首次失败后把候选和具体错误一并反馈。"""
    prompt = "请给出最终 SQL。工具已不可用，只输出一条 SQL。使用只读 SQLite 查询，不要解释，不要输出工具标记。" + baseline.OUTPUT_RULE
    feedback = ""
    for _ in range(2):
        outgoing = [{"role": "system", "content": prompt + feedback}, *messages[1:]]
        reply = ask_model(trace, outgoing, use_tools=False)
        sql = final_query(reply.text)
        if sql:
            result = db.run_readonly(conn, sql)
            trace.step("tool", "run_sql", {"sql": sql}, vars(result))
            if result.ok:
                return reply, sql, result.rows, None
            error = result.error
        else:
            error = "未提取到 SQL"
        feedback = f"\n上次输出：{reply.text[:1200]}\n错误：{error}。请修正后只输出 SQL。"
    if sql and last_sql:
        return None
    # 没提取到 SQL，或没有可回退的成功查询。只发一次独立基线请求。
    candidate = baseline.generate_baseline(messages[1]["content"], db_id, trace=trace)
    sql = final_query(candidate)
    result = db.run_readonly(conn, sql)
    trace.step("tool", "run_sql", {"sql": sql, "fallback": "baseline"}, vars(result))
    if result.ok:
        return llm.ChatResult(candidate), sql, result.rows, "baseline"
    return None


def execute_tool_call(call: dict[str, Any], ctx: ToolContext) -> dict:
    """执行一条模型工具调用，返回 role=tool 的消息。"""
    try:
        result = dispatch_tool(call["name"], call["arguments"], ctx)
    except Exception as exc:
        result = {"error": str(exc)}
    return {"role": "tool", "tool_call_id": call["id"],
            "content": json.dumps(result, ensure_ascii=False)}


def run_agent(question: str, db_id: str, max_steps: int = 10) -> AgentResult:
    """最多探索 max_steps 轮，提交成功即结束。未提交时最多收尾两次，取不到 SQL 或没有可用查询时再用一次基线。"""
    trace = Trace()
    messages = [{"role": "system", "content": AGENT_PROMPT}, {"role": "user", "content": question}]
    last_sql, last_rows = "", []
    steps = 0
    with closing(db.open_readonly(db.database_path(db_id))) as conn:
        ctx = ToolContext(conn, db_id)
        for steps in range(1, max_steps + 1):
            outgoing = messages
            if steps == max_steps - 1:
                reminder = "还剩两步，请给出最终 SQL 并用 submit_sql 交卷。"
                outgoing = [{"role": "system", "content": AGENT_PROMPT + reminder}, *messages[1:]]
            reply = ask_model(trace, outgoing, use_tools=True)
            if not reply.tool_calls:
                break
            messages.append(assistant_tool_message(reply))
            for call in reply.tool_calls:
                data = append_tool_result(messages, trace, call, ctx)
                if call.name in ("run_sql", "submit_sql") and data.get("ok"):
                    last_sql, last_rows = call.arguments["sql"], data["rows"]
                    if call.name == "submit_sql":
                        record_final(trace, llm.ChatResult(reply.text), last_sql, last_rows)
                        return AgentResult(last_sql, last_rows, steps, trace.run_id)
        if steps:
            final = finish_query(trace, messages, conn, db_id, last_sql)
            if final:
                reply, sql, rows, fallback = final
                record_final(trace, reply, sql, rows)
                return AgentResult(sql, rows, steps, trace.run_id, fallback=fallback)
    record_final(trace, None, last_sql, last_rows)
    return max_steps_answer(last_sql, last_rows, steps, trace.run_id)


def is_repeat(call: dict[str, Any], previous_calls: list[dict[str, Any]]) -> bool:
    """检测历史命中。循环负责复用结果和限制连续重复次数。"""
    return any(call == previous for previous in previous_calls)


def max_steps_answer(last_sql: str, last_rows: list[dict], steps: int,
                     run_id: str) -> AgentResult:
    """步数用完时，用最后一条能跑通的 SQL 返回结果。"""
    if not last_sql:
        return AgentResult(
            sql="",
            rows=[],
            steps=steps,
            run_id=run_id,
            finished=False,
            reason="步数用完，还没有执行成功的查询，未完成。",
        )
    return AgentResult(
        sql=last_sql,
        rows=last_rows,
        steps=steps,
        run_id=run_id,
        finished=False,
        reason="步数用完，返回最后一次成功查询的结果。",
    )
