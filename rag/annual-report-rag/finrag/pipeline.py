"""把检索和生成串成问答流程。"""

from __future__ import annotations

from common import llm, trace
from finrag.generate import build_prompt, parse_citations
from finrag.index import search_bm25, search_dense
from finrag.retrieve import apply_filter, extract_filter, rerank, rrf
from finrag.types import Answer, Index

# generate.py 的提示词要求模型在资料不够时回答这句话，流程靠它判断有没有拒答。
REFUSAL_MARK = "资料中没有足够信息"

REWRITE_SYSTEM = (
    "你在帮一个财报问答系统改写用户的问题。"
    "结合对话历史，把这一轮的问题补成一句完整的问题，保留原意，不要回答问题。"
    '只输出一个 JSON 对象，格式是 {"question": "改写后的完整问题"}。'
    "对话历史为空时原样返回这一轮的问题。"
)

# 调参选出的取回段数，见 results/tune_25.json。
TOP_N = 15

_index: Index | None = None


def set_index(index: Index | None) -> None:
    """换掉流程用的索引。传 None 表示还没有索引。"""
    global _index
    _index = index


def get_index() -> Index:
    """返回流程用的索引。没有设置时抛出 RuntimeError。"""
    if _index is None:
        raise RuntimeError(
            "还没有索引。先运行 python scripts/build_index.py 建索引，"
            "或者在代码里调用 pipeline.set_index()。")
    return _index


def ask_closed_book(question: str) -> str:
    """不检索资料，直接让模型回答问题。"""
    messages = [
        {"role": "system", "content": "你是财报助手。不知道时就说不知道。"},
        {"role": "user", "content": question},
    ]
    return llm.chat(messages, temperature=0.0).text


def answer_v1(question: str) -> Answer:
    """第一版问答流程：向量检索、拼提示词、调用模型、解析引用，返回 Answer。"""
    hits = search_dense(get_index(), question, k=5)
    messages = build_prompt(question, hits)
    text = llm.chat(messages, temperature=0.0).text
    valid = {(hit.chunk.doc, hit.chunk.page) for hit in hits}
    return Answer(
        text=text,
        citations=parse_citations(text, valid),
        refused=REFUSAL_MARK in text,
        run_id=trace.new_run_id(),
    )


def answer(question: str, history: list[dict[str, str]] | None = None, *,
           use_filter: bool = True, use_bm25: bool = True,
           use_rerank: bool = True, top_n: int = TOP_N) -> Answer:
    """完整流程：改写追问、向量和 BM25 融合、按元数据过滤、重排序、生成、解析引用。"""
    query = rewrite_question(question, trim_history(history or []))
    index = get_index()
    run_id = trace.new_run_id()
    log = trace.Trace(run_id)
    rankings = [search_dense(index, query, k=30)]
    if use_bm25:
        rankings.append(search_bm25(index, query, k=30))
    hits = rrf(rankings)
    retrieved = hits
    log.step("retrieve", "hybrid", {"query": query},
             {"hits": [hit.chunk.id for hit in retrieved]})
    fallback = False
    if use_filter:
        companies = sorted({chunk.company for chunk in index.chunks})
        filters = extract_filter(query, companies=companies)
        kept = apply_filter(hits, filters["company"], filters["year"])
        if kept:
            hits = kept
        else:
            fallback = True
    if use_rerank:
        hits = rerank(query, hits, top_n=top_n)
    else:
        hits = hits[:top_n]
    log.step("rerank", "rerank", {"candidates": len(retrieved)},
             {"hits": [hit.chunk.id for hit in hits]})
    messages = build_prompt(query, hits)
    reply = llm.chat(messages, temperature=0.0)
    log.step("llm", "chat", {"messages": len(messages)}, {"text": reply.text},
             usage=reply.usage)
    valid = {(hit.chunk.doc, hit.chunk.page) for hit in hits}
    result = Answer(text=reply.text, citations=parse_citations(reply.text, valid),
                    refused=REFUSAL_MARK in reply.text, run_id=run_id,
                    filter_fallback=fallback)
    log.step("final", "answer", {"question": question},
             {"citations": result.citations, "refused": result.refused,
              "filter_fallback": fallback})
    return result


def rewrite_question(question: str, history: list[dict[str, str]]) -> str:
    """结合对话历史，把追问改写成完整问题。没有历史时原样返回，不调用模型。"""
    if not history:
        return question
    messages = [{"role": "system", "content": REWRITE_SYSTEM}]
    messages.extend(history)
    messages.append({"role": "user", "content": question})
    reply = llm.chat(messages, temperature=0.0, json_mode=True)
    try:
        data = llm.parse_json_reply(reply.text)
    except ValueError:
        return question
    rewritten = str(data.get("question") or "").strip()
    return rewritten or question


def trim_history(
    history: list[dict[str, str]],
    max_turns: int = 3,
) -> list[dict[str, str]]:
    """只保留最近 max_turns 轮对话。"""
    if max_turns <= 0:
        return []
    return history[-max_turns * 2:]
