"""不用 Agent 的一次生成基线。"""

from __future__ import annotations

from common import llm
from sqlagent import db


OUTPUT_RULE = "最终 SQL 只返回题目问的列，不带核对用的列。问多少、最高或平均时只返回一个值。"


def extract_sql(text: str) -> str:
    """从模型回复里取出 SQL，允许回复外面包着代码块。"""
    cleaned = text.strip()
    if "```" not in cleaned:
        return cleaned
    block = cleaned.partition("```")[2].partition("```")[0].strip()
    lines = block.splitlines()
    keywords = ("SELECT", "WITH", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "PRAGMA")
    first = lines[0].upper() if lines else ""
    starts_sql = any(first.startswith(word) and (len(first) == len(word) or not (first[len(word)].isalnum() or first[len(word)] == "_")) for word in keywords)
    if lines and not any(char.isspace() for char in lines[0]) and not starts_sql:
        lines = lines[1:]
    return "\n".join(lines).strip()


def generate_baseline(question: str, db_id: str, *, trace=None) -> str:
    """把表结构和问题发给模型，只生成一次 SQL。给了 trace 时把这次调用记进轨迹。"""
    conn = db.open_readonly(db.database_path(db_id))
    try:
        schema = db.schema_text(conn)
    finally:
        conn.close()
    messages = [
        {"role": "system", "content": "你是 SQL 助手。只输出一条只读 SELECT。" + OUTPUT_RULE},
        {"role": "user", "content": f"表结构：\n{schema}\n问题：{question}"},
    ]
    reply = llm.chat(messages, temperature=0.0)
    if trace is not None:
        trace.step("llm", "baseline", messages, reply.to_dict(), usage=reply.usage)
    return extract_sql(reply.text)
