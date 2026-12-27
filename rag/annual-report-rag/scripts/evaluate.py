"""评测：检索、生成、判分，把实验表的一行写到 runs/<运行编号>/metrics.json。

--data fixtures（默认）读 fixtures 里的 5 道题和 6 个段落。向量用离线替身编码器，
模型回复和判分结论用夹具里录好的内容，所以不需要密钥，也不发网络请求。

--data real 读 data/ 下的真实年报，默认只跑检索。加 --with-answers 才会运行生成和判分；
这两个步骤需要模型密钥和预算，没有密钥或开着离线模式（LLM_OFFLINE=1）时只写检索指标。

--data real --config all --with-answers 对 18 道题依次运行闭卷和四组叠加配置。
也可用 --config closed-book/dense/hybrid/rerank/filter 单独运行一组；
加 --sample 使用冻结的 50 题，all 还会运行 rerank-short（问句首句、RRF 前 30）。
过滤先于重排序，过滤为空时回退。结果逐题保存参考答案、回答和判分。
实际运行需要先用 scripts/build_index.py 建好本地索引。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common import embed, llm
from finrag import eval_answer, eval_retrieval, generate, index as index_module, pipeline, retrieve
from finrag.eval_answer import evaluate_answers
from finrag.eval_retrieval import evaluate_retrieval, write_metrics
from finrag.index import build_index, search_dense
from finrag.types import Chunk
from scripts import real_data
from scripts.toy_encoder import ToyEncoder

QUESTIONS = ROOT / "fixtures" / "finrag_questions.jsonl"
FIXTURE = ROOT / "fixtures" / "generation.json"
CONFIG = "向量检索"
TOP_K = 5
CONFIG_NAMES = {
    "closed-book": "闭卷基线",
    "dense": "向量检索",
    "hybrid": "向量 + BM25",
    "rerank": "向量 + BM25 + 重排序",
    "filter": "向量 + BM25 + 重排序 + 过滤",
    "rerank-short": "向量 + BM25 + 重排序（问句首句，RRF 前 30）",
}


def product_tools() -> SimpleNamespace:
    """评测用到的函数，全部取自 finrag 包；测试里可以整体换成替身。"""
    return SimpleNamespace(
        dense=index_module.search_dense, bm25=index_module.search_bm25,
        rrf=retrieve.rrf, rerank=retrieve.rerank,
        extract_filter=retrieve.extract_filter, apply_filter=retrieve.apply_filter,
        build_prompt=generate.build_prompt, judge=eval_answer.judge,
        evaluate_retrieval=eval_retrieval.evaluate_retrieval,
        closed_book=pipeline.ask_closed_book,
    )


def first_question(text: str) -> str:
    """只给精排使用首个实际问句，跳过开头的角色设定和结尾的回答要求。"""
    part, mark, _ = text.strip().partition("?")
    if not mark:
        return re.split(r"(?<=\.)\s+", part, maxsplit=1)[0]
    sentence = re.split(r"(?<=\.)\s+", part)[-1]
    if sentence.lower().startswith(("answer the following", "here's the question", "basing your judgment")):
        sentence = re.split(r"[:,]\s+(?=what\b)", sentence, maxsplit=1, flags=re.I)[-1]
    return sentence.strip() + mark


def run_configured(config: str, *, with_answers: bool = False, sample: bool = False) -> dict:
    """执行一个配置或完整消融；仅显式授权时调用生成、判分及过滤模型。"""
    if config not in (*CONFIG_NAMES, "all"):
        raise ValueError(f"未知配置：{config}")
    configs = [config]
    if config == "all":
        configs = [name for name in CONFIG_NAMES if sample or name != "rerank-short"]
    if not with_answers and any(name in ("closed-book", "filter") for name in configs):
        raise ValueError("闭卷、过滤和完整消融需要 --with-answers（会调用模型）。")
    if with_answers and not _can_call_model():
        raise RuntimeError("生成和判分需要密钥和预算；没有执行评测。")
    options = {"sample": True} if sample else {}
    questions, gold = real_data.evaluation_set(**options)
    size = 50 if sample else 18
    if len(questions) != size or len(gold) != size or not all(gold):
        raise ValueError(f"真实评测需要 {size} 道有完整证据的题目，目前有 {len(questions)} 道。")
    if any(not row.get("question") or not row.get("answer") for row in questions):
        raise ValueError("题目和参考答案不能为空。")
    tools = product_tools()
    index = real_data.load_index(**options) if any(name != "closed-book" for name in configs) else None
    results = []
    # 同题的粗排只算一次，各配置仍使用相同候选和完整原问题。
    dense_cache, rrf_cache = {}, {}
    for name in configs:
        rows, rankings = [], []
        for question, pages in zip(questions, gold):
            text = question["question"]
            start = time.perf_counter()
            hits = []
            fallback = False
            filters = None
            if name != "closed-book":
                if text not in dense_cache:
                    dense_cache[text] = tools.dense(index, text, k=30)
                hits = dense_cache[text]
                if name in ("hybrid", "rerank", "filter", "rerank-short"):
                    if text not in rrf_cache:
                        rrf_cache[text] = tools.rrf([hits, tools.bm25(index, text, k=30)])
                    hits = rrf_cache[text]
                if name == "filter":
                    companies = sorted({chunk.company for chunk in index.chunks})
                    filters = tools.extract_filter(text, companies=companies)
                    kept = tools.apply_filter(hits, filters["company"], filters["year"])
                    if kept:
                        hits = kept
                    else:
                        fallback = True
                if name == "rerank-short":
                    hits = tools.rerank(first_question(text), hits[:30], top_n=TOP_K)
                elif name in ("rerank", "filter"):
                    hits = tools.rerank(text, hits, top_n=TOP_K)
                else:
                    hits = hits[:TOP_K]
                rankings.append(hits)
            row = {
                "id": question.get("financebench_id"),
                "question": text,
                "gold_answer": question["answer"],
                "gold_pages": [list(page) for page in sorted(pages)],
            }
            if name != "closed-book":
                row.update({
                    "retrieved": [{"id": hit.chunk.id, "doc": hit.chunk.doc,
                                   "page": hit.chunk.page, "rank": rank}
                                  for rank, hit in enumerate(hits, 1)],
                    "filter": filters,
                    "filter_fallback": fallback,
                })
            if with_answers:
                predicted = (tools.closed_book(text) if name == "closed-book" else
                             llm.chat(tools.build_prompt(text, hits), temperature=0.0).text)
                ms = (time.perf_counter() - start) * 1000
                label = tools.judge(text, question["answer"], predicted)
                row.update({"predicted": predicted, "label": label, "ms": round(ms, 1)})
            rows.append(row)
        result = {"config": CONFIG_NAMES[name], "config_id": name, "total": len(rows)}
        if name != "closed-book":
            result.update(tools.evaluate_retrieval(rankings, gold, config=CONFIG_NAMES[name]))
        if with_answers:
            result.update({
                "accuracy": sum(row["label"] == "correct" for row in rows) / len(rows),
                "refusal_rate": sum(row["label"] == "refuse" for row in rows) / len(rows),
                "ms_per_question": round(sum(row["ms"] for row in rows) / len(rows), 1),
            })
            if name == "closed-book":
                exact = sum(row["predicted"] == row["gold_answer"] for row in rows)
                result.update({"exact_match_correct": exact,
                               "exact_match_accuracy": exact / len(rows)})
        result["rows"] = rows
        results.append(result)
    if config == "all":
        return {"data": "real", "configs": results}
    return {"data": "real", **results[0]}


def _questions() -> list[dict]:
    rows = []
    for line in QUESTIONS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _gold(row: dict) -> set[tuple[str, int]]:
    """一道题的标准证据页。"""
    return {(row["doc_name"], int(item["evidence_page_num"])) for item in row["evidence"]}


def _fake_chat(messages: list[dict[str, str]], cases: list[dict], **kwargs) -> llm.ChatResult:
    """离线替身模型：生成时回夹具里录好的答案，判分时回夹具里的人工标注。"""
    user = messages[-1]["content"]
    if "待判回答：" in user:
        for case in cases:
            if case["gold"] in user and case["answer"] in user:
                return llm.ChatResult(case["human_label"])
        raise AssertionError("夹具里没有这条待判回答。")
    for case in cases:
        if case["question"] in user:
            return llm.ChatResult(case["answer"])
    raise AssertionError("夹具里没有这道题的回复。")


def run_sample() -> dict:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    questions = _questions()
    embed.set_encoder(ToyEncoder())
    original_chat = llm.chat
    llm.chat = lambda messages, **kwargs: _fake_chat(messages, fixture["cases"], **kwargs)
    try:
        index = build_index([Chunk(**row) for row in fixture["chunks"]])
        pipeline.set_index(index)
        # 检索指标单独跑一遍：answer_v1 只返回回答，不返回取回的段落。
        rankings = [search_dense(index, row["question"], k=TOP_K) for row in questions]
        answers = evaluate_answers(questions, pipeline.answer_v1, config=CONFIG)
    finally:
        llm.chat = original_chat
        embed.set_encoder(None)
        pipeline.set_index(None)
    return {
        "data": "fixtures",
        **evaluate_retrieval(rankings, [_gold(row) for row in questions], config=CONFIG),
        **answers,
    }


def _can_call_model() -> bool:
    """有密钥、没有开离线模式时才发模型请求。"""
    if llm.is_offline():          # 顺手把 .env 读进环境变量
        return False
    return bool(os.environ.get("LLM_API_KEY", "").strip())


def run_real(with_answers: bool = False) -> dict:
    """在真实年报上跑检索；只有显式打开 with_answers 才生成和判分。"""
    index = real_data.load_index()
    questions, gold = real_data.evaluation_set()
    rankings = [search_dense(index, row["question"], k=TOP_K) for row in questions]
    metrics = {"data": "real", **evaluate_retrieval(rankings, gold, config=CONFIG)}
    if not with_answers:
        print("这次只跑检索；加 --with-answers 才会生成和判分（需要密钥和预算）。", file=sys.stderr)
        return metrics
    if not _can_call_model():
        print("生成和判分需要密钥和预算，这次只写检索指标。", file=sys.stderr)
        return metrics
    pipeline.set_index(index)
    try:
        answers = evaluate_answers(questions, pipeline.answer_v1, config=CONFIG)
    finally:
        pipeline.set_index(None)
    return {**metrics, **answers}


def main() -> int:
    parser = argparse.ArgumentParser(description="跑一次评测，写出实验表的一行。")
    parser.add_argument("--data", choices=("fixtures", "real"), default="fixtures")
    parser.add_argument("--with-answers", action="store_true",
                        help="真实数据模式下手动打开生成和判分；需要密钥和预算。")
    parser.add_argument("--sample", action="store_true", help="使用冻结的 50 道题及对应索引。")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--config", choices=(*CONFIG_NAMES, "all"), default=None,
                        help="真实数据的闭卷或叠加配置；all 依次运行五组，--sample 时另加精排对照。")
    args = parser.parse_args()
    if args.sample and not args.config:
        parser.error("--sample 须配合 --config 使用。")
    if args.config and args.data != "real":
        parser.error("--config 仅支持 --data real。")
    if args.config:
        try:
            metrics = run_configured(args.config, with_answers=args.with_answers, sample=args.sample)
        except (ValueError, RuntimeError) as exc:
            parser.exit(2, f"评测未完成：{exc}\n")
    else:
        metrics = run_real(args.with_answers) if args.data == "real" else run_sample()
    path = write_metrics(metrics, args.run_id)
    print(json.dumps(metrics, ensure_ascii=False))
    print(f"写到 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
