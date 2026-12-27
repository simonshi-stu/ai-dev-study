"""在 25 道调参题上逐项对比切块、问题改写、过滤顺序和取回段数，再在 25 道报告题上只跑一次。

    python scripts/tune.py --data real            # 只跑检索，不调用模型
    python scripts/tune.py --data real --report   # 生成并判分，需要密钥

先运行 scripts/evaluate.py --data real --config all --with-answers --sample --run-id sample50，
调参会复用其中模型抽取的公司和年份。
"""
import argparse
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import random
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import evaluate as ev
from finrag.types import Hit, Index
from common import cache

SPLIT = ROOT / "fixtures/financebench_splits.json"
RUNS = ROOT / "runs"
SEED = 20261214


def split_ids(ids):
    pool = sorted(ids)
    if len(pool) != 50 or len(set(pool)) != 50:
        raise ValueError("固定样本应有 50 个不同题号")
    random.Random(SEED).shuffle(pool)
    return dict(seed=SEED, tune=sorted(pool[:25]), report=sorted(pool[25:]))


@dataclass(frozen=True)
class Setting:
    k: int = 5
    query: str = "原文"
    before: bool = False
    size: int = 400

    def label(self):
        order = "先筛" if self.before else "后筛"
        return f"{self.size}/{80 if self.size == 600 else 50} · {self.query} · {order} · {self.k} 段"


BASE = Setting()
FACTORS = dict(k=[10, 15], query=["首句", "去套话"], before=[True], size=[250, 600])


def rewrite(text, mode):
    if mode == "原文":
        return text
    if mode == "首句":
        return ev.first_question(text)
    # 删除作答格式、身份和资料来源句。保留公式、单位、条件及后续业务问题。
    text = re.sub(r"^(?:using |by drawing |answer the following |basing your |as a financial )"
                  r"[^?]*?[:,]\s*(?=what\b|how\b)", "", text, flags=re.I)
    text = re.sub(r"(?<=[?.])\s*(?:(?:give|provide) a (?:response|solution) to the question|"
                  r"base your judgment|please utilize information|address the question by|"
                  r"calculate what was asked|round your answer|please base your answer)"
                  r"[^.?]*(?:\.|$)", " ", text, flags=re.I)
    return " ".join(text.split()) or text


def inputs(part):
    rows, _ = ev.real_data.evaluation_set(sample=True)
    split = json.loads(SPLIT.read_text(encoding="utf8"))
    if split != split_ids([r["financebench_id"] for r in rows]):
        raise ValueError("题号与冻结划分不符")
    saved = json.loads((RUNS / "sample50/metrics.json").read_text(encoding="utf8"))
    filters = next(c for c in saved["configs"] if c["config_id"] == "filter")
    conditions = {r["id"]: r["filter"] for r in filters["rows"]}
    by_id = {r["financebench_id"]: r for r in rows}
    return [(by_id[i], conditions[i]) for i in split[part]]


def subset(index, filters):
    positions = [i for i, chunk in enumerate(index.chunks)
                 if all(v is None or getattr(chunk, key) == v for key, v in filters.items())]
    if not positions:
        return index, True
    return Index([index.chunks[i] for i in positions], [index.dense[i] for i in positions]), False


def retrieve(index, text, filters, setting, tools):
    query = rewrite(text, setting.query)
    fallback = False
    if setting.before:
        index, fallback = subset(index, filters)
    hits = tools.rrf([tools.dense(index, query, k=30), tools.bm25(index, query, k=30)])
    if not setting.before:
        kept = tools.apply_filter(hits, filters["company"], filters["year"])
        fallback = not kept
        hits = kept or hits
    return tools.rerank(query, hits, top_n=15), fallback


def metrics(rows):
    ranks = [row["rank"] for row in rows]
    n = len(rows)
    return {"total": n, **{f"hit@{k}": sum(bool(r and r <= k) for r in ranks) / n
                           for k in (1, 5, 10)},
            "mrr": sum(1/r for r in ranks if r) / n}


def score(row):
    return tuple(row[k] for k in ("hit@5", "mrr", "hit@10", "hit@1"))


def load(size):
    if size == 400:
        return ev.real_data.load_index(sample=True)
    return ev.index_module.load_index(ev.index_module.index_path(f"variant_{size}"))


def evaluate(setting, dataset, index, tools, part, answers=False):
    rows = []
    for i, (item, conditions) in enumerate(dataset, 1):
        text = item["question"]
        qid = item["financebench_id"]
        # 同样的候选可复用，改变返回段数只截断最终排序。缓存不含答案或证据。
        key = json.dumps([part, qid, text, conditions, setting.size, setting.before,
                          rewrite(text, setting.query), len(index.chunks)], sort_keys=True)
        path = ROOT / ".cache/tune" / (hashlib.sha256(key.encode()).hexdigest()+".json")
        if path.exists():
            result = json.loads(path.read_text(encoding="utf8"))
            by_id = {c.id: c for c in index.chunks}
            hits = [Hit(by_id[cid], value, j)
                    for j, (cid, value) in enumerate(result["hits"], 1)]
            fallback = result["fallback"]
        else:
            hits, fallback = retrieve(index, text, conditions, setting, tools)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(dict(hits=[(h.chunk.id, float(h.score)) for h in hits],
                                            fallback=fallback)), encoding="utf8")
        hits = hits[:setting.k]
        pages = ev.real_data.gold_pages(item)
        rank = next((j for j,h in enumerate(hits,1) if (h.chunk.doc,h.chunk.page) in pages), None)
        row = dict(id=qid, rank=rank, fallback=fallback, retrieved=[
            dict(doc=h.chunk.doc, page=h.chunk.page, id=h.chunk.id) for h in hits])
        if answers:
            before = cache.total_spend()
            prediction = ev.llm.chat(tools.build_prompt(text, hits), temperature=0.0).text
            row.update(predicted=prediction, label=tools.judge(text, item["answer"], prediction))
            row["cost_cny"] = round(cache.total_spend() - before, 6)
        rows.append(row)
        if i % 5 == 0:
            print(setting.label(), i, cache.total_spend() if answers else "", flush=True)
    result = dict(config=f"{part} · {setting.label()}", settings=asdict(setting),
                  rows=rows, **metrics(rows))
    if answers:
        result.update(accuracy=sum(r["label"]=="correct" for r in rows)/len(rows),
                      refusal_rate=sum(r["label"]=="refuse" for r in rows)/len(rows))
    return result


def tune(dataset, tools):
    results = {}
    current = None
    index = None

    def run(setting):
        nonlocal current, index
        if setting not in results:
            if current != setting.size:
                index = None
                index = load(setting.size)
                current = setting.size
            results[setting] = evaluate(setting, dataset, index, tools, "tune")
            print(setting.label(), metrics(results[setting]["rows"]), flush=True)
        return results[setting]

    run(BASE)
    combined = {}
    for key, values in FACTORS.items():
        options = [BASE] + [replace(BASE, **{key: value}) for value in values]
        winner = max(options, key=lambda option: score(run(option)))
        combined[key] = getattr(winner, key)
    run(Setting(**combined))
    winner = max((s for s in results if s != BASE), key=lambda s: score(results[s]))
    return dict(data="real", seed=SEED, configs=list(results.values()), selected=asdict(winner))


def once(root, settings):
    folder = root / "report"
    folder.mkdir(exist_ok=True, parents=True)
    with (folder / "selection.json").open("x", encoding="utf8") as f:
        json.dump([asdict(s) for s in settings], f, ensure_ascii=False, indent=2)


def report(tools):
    from dotenv import dotenv_values

    winner = json.loads((RUNS / "tune/metrics.json").read_text(encoding="utf8"))
    settings = [BASE, Setting(**winner["selected"])]
    if winner["seed"] != SEED or settings[1] == BASE:
        raise ValueError("需要先完成固定划分的调参实验")
    env = dotenv_values(ROOT / ".env", interpolate=False)
    if not env.get("LLM_API_KEY") or os.environ.get("LLM_OFFLINE") == "1":
        raise RuntimeError("报告模式需要 .env 密钥及在线授权")
    os.environ.update({k: v for k, v in env.items() if k.startswith("LLM_") and v})
    start = cache.total_spend()
    limit = min(12, start + 1.2)
    if start >= limit:
        raise RuntimeError("预算已用完")
    os.environ.update(LLM_BUDGET_CNY="12", LLM_BUDGET_GUARD_FRACTION=str(limit / 12),
                      LLM_MAX_OUTPUT_TOKENS="1024", LLM_OFFLINE="0")
    dataset = inputs("report")
    once(RUNS, settings)
    configs = []
    for setting in settings:
        before = cache.total_spend()
        row = evaluate(setting, dataset, load(setting.size), tools, "report", answers=True)
        row["cost_cny"] = round(cache.total_spend() - before, 6)
        configs.append(row)
        ev.write_metrics(dict(data="real", seed=SEED, configs=configs), "report")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", choices=["real"], required=True)
    parser.add_argument("--report", action="store_true", help="一次性生成和判分，限额 1.2 元")
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    tools = ev.product_tools()
    if args.report:
        try:
            report(tools)
        except Exception as error:
            # 不在日志中显示第三方请求正文或凭据。
            raise SystemExit(f"报告已停止（{type(error).__name__}），请先核对登记和账本。") from None
    else:
        os.environ["LLM_OFFLINE"] = "1"
        results = tune(inputs("tune"), tools)
        print(ev.write_metrics(results, "tune"))


if __name__ == "__main__":
    main()
