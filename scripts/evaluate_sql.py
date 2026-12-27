"""执行正确率评测：真的调用 generate_baseline 和 run_agent。

夹具模式（默认）：读 fixtures 里的夹具库和 recordings/fixture_eval.jsonl
里录好的模型回复，离线跑完基线和 Agent，不发网络请求。

真实模式：读 data/bird/ 下的 BIRD Mini-Dev 题库和数据库。不加 --with-model 时只检查
数据在不在、标准 SQL 能不能执行，并打印题数和各难度分布；加 --with-model 才真的调用
模型，需要密钥和预算。

结果写 runs/<运行编号>/metrics.json，供对比和复核使用。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common import llm
from common.trace import Trace, read_trace
from sqlagent import agent as agent_module
from sqlagent import baseline, db, eval as eval_module, memory

FIXTURES = ROOT / "fixtures"
FIXTURE_DB_ID = "sqlagent_fixture"
FIXTURE_QUESTIONS = FIXTURES / "sqlagent_questions.jsonl"
FIXTURE_RECORDINGS = ROOT / "recordings" / "fixture_eval.jsonl"
SPLITS = FIXTURES / "sqlagent_splits.json"
REAL_SPLITS = FIXTURES / "bird_sample.json"
REAL_QUESTIONS = ROOT / "data" / "bird" / "mini_dev_sqlite.jsonl"
REAL_DB_DIR = ROOT / "data" / "bird" / "dev_databases"

CONFIG_BASELINE = "基线（一次生成）"
CONFIG_AGENT = "Agent（手写循环）"


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def fixture_questions() -> list[dict]:
    """夹具里的五道题：编号、库名、难度、问题、标准 SQL。"""
    return load_jsonl(FIXTURE_QUESTIONS)


def real_questions(limit: int | None = None) -> list[dict]:
    """BIRD Mini-Dev 题库，字段名统一成评测用的五个。"""
    rows = []
    for row in load_jsonl(REAL_QUESTIONS):
        evidence = str(row.get("evidence") or "").strip()
        question = row["question"]
        if evidence:
            question += f"\n\nSupplementary evidence: {evidence}"
        rows.append({
            "id": str(row.get("question_id")),
            "db_id": row["db_id"],
            "question": question,
            "evidence": evidence,
            "sql": row.get("SQL") or row.get("sql"),
            "difficulty": str(row.get("difficulty") or "unknown").lower(),
        })
    return rows[:limit] if limit else rows


def load_splits(path: Path | None = None) -> dict:
    """调参题和报告题的固定题号文件。两批题不能重叠。"""
    source = Path(path) if path else SPLITS
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not {"tune", "report"} <= set(data):
        raise ValueError("题号文件要有 tune 和 report 两个列表。")
    def ids(value: object) -> list[str]:
        if isinstance(value, list):
            return [str(item) for item in value]
        if isinstance(value, dict) and set(value) == {"start", "stop", "step"}:
            start, stop, step = value["start"], value["stop"], value["step"]
            if (all(type(item) is int for item in (start, stop, step))
                    and 0 <= start < stop and step > 0):
                return [str(item) for item in range(start, stop, step)]
        raise ValueError("题号必须是列表或固定的整数范围。")

    tune = ids(data["tune"])
    report = ids(data["report"])
    if set(tune) & set(report):
        raise ValueError("调参题和报告题有重叠：" + "、".join(sorted(set(tune) & set(report))))
    return {"tune": tune, "report": report}


def select_questions(questions: list[dict], split: str, path: Path | None = None) -> list[dict]:
    """按题号文件取出这一批题；编号不在文件里时报错，避免在报告题上调参。"""
    if split == "all":
        return questions
    splits = load_splits(path)
    wanted = set(splits[split])
    unknown = wanted - {item["id"] for item in questions}
    if unknown:
        raise ValueError(f"题号文件里的 {'、'.join(sorted(unknown))} 不在这次题库里。")
    return [item for item in questions if item["id"] in wanted]


def usage_of(run_id: str) -> tuple[int, int]:
    """从轨迹里汇总一次运行调用的 token。"""
    input_tokens = 0
    output_tokens = 0
    for record in read_trace(run_id):
        if record.get("kind") != "llm":
            continue
        usage = record.get("usage") or {}
        input_tokens += int(usage.get("input_tokens", 0))
        output_tokens += int(usage.get("output_tokens", 0))
    return input_tokens, output_tokens


def baseline_answer(item: dict) -> eval_module.SystemAnswer:
    """不做工具循环，只生成一次 SQL。"""
    trace = Trace()
    sql = baseline.generate_baseline(item["question"], item["db_id"], trace=trace)
    input_tokens, output_tokens = usage_of(trace.run_id)
    return eval_module.SystemAnswer(sql=sql, steps=1, input_tokens=input_tokens,
                                    output_tokens=output_tokens)


def agent_answer(item: dict, max_steps=None, traces=None) -> eval_module.SystemAnswer:
    """手写工具循环。"""
    result = agent_module.run_agent(item["question"], item["db_id"],
                                    **({"max_steps": max_steps} if max_steps else {}))
    if traces is not None:
        events = read_trace(result.run_id)
        records = [r for r in events if r["kind"] == "llm"]
        submissions = [r for r in events if r["kind"] == "tool" and r["name"] == "submit_sql"]
        submitted = any(r["output"].get("ok") for r in submissions)
        traces[item["id"]] = {"trace_id": result.run_id, "calls": len(records),
                              "fallback": "baseline" if any(r.get("name") == "baseline" for r in records) else None,
                              "submit_called": bool(submissions), "submitted": submitted,
                              "exhausted": result.steps == max_steps and not submitted
                              and len(records) > max_steps}
    input_tokens, output_tokens = usage_of(result.run_id)
    return eval_module.SystemAnswer(sql=result.sql, steps=result.steps,
                                    input_tokens=input_tokens, output_tokens=output_tokens)


SOLVERS = {"baseline": baseline_answer, "agent": agent_answer}


def run_system(system: str, questions: list[dict], *, data: str, max_steps: int = 10) -> dict:
    """跑一个系统的一组题，返回评测指标。"""
    config = CONFIG_BASELINE if system == "baseline" else CONFIG_AGENT
    if data == "real" and system == "agent":
        # Load the tokenizer before evaluate() starts any per-question timer.
        memory.message_tokens({"role": "user", "content": "warmup"})
    traces = {}
    solver = SOLVERS[system]
    if system == "agent":
        config += f" max_steps={max_steps}"
        solver = lambda item: agent_answer(item, max_steps, traces)
    metrics = eval_module.evaluate(questions, solver, config=config)
    if system == "agent":
        metrics["max_steps"] = max_steps
        for row in metrics.get("questions", []):
            row.update(traces[row["id"]])
        metrics["exhausted_count"] = sum(t["exhausted"] for t in traces.values())
        metrics["submit_called_count"] = sum(t["submit_called"] for t in traces.values())
        metrics["submitted_count"] = sum(t["submitted"] for t in traces.values())
        metrics["fallback_count"] = sum(t["fallback"] == "baseline" for t in traces.values())
        metrics["empty_sql_count"] = sum(not r["sql"].strip() for r in metrics.get("questions", []))
        metrics["avg_calls"] = sum(t["calls"] for t in traces.values()) / max(len(traces), 1)
    return {**metrics, "data": data,
            "evidence_used": data == "real",
            "questions_with_evidence": sum(bool(item.get("evidence")) for item in questions)}


def run_pair(questions: list[dict], *, data: str, max_steps: int = 10) -> dict:
    """同一批题上基线和 Agent 各跑一次，放在一次运行里。"""
    baseline_result = run_system("baseline", questions, data=data)
    agent_result = run_system("agent", questions, data=data, max_steps=max_steps)
    return {
        "data": data,
        "total": len(questions),
        "configs": [baseline_result, agent_result],
        "paired": eval_module.paired_report(baseline_result, agent_result),
        "details": {
            "baseline": baseline_result["questions"],
            "agent": agent_result["questions"],
        },
    }


def use_fixture_environment() -> None:
    """夹具模式：只读夹具库，模型回复只用录好的文件。"""
    os.environ["LLM_RECORDINGS_PATH"] = str(FIXTURE_RECORDINGS)
    os.environ.setdefault("LLM_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    db.set_database_dir(FIXTURES)
    # 离线演示不加载分词器，按字符数粗估消息长度。
    memory.message_tokens = lambda message: len(json.dumps(message, ensure_ascii=False)) // 3 + 1


def check_real_data() -> int:
    """真实数据先查文件、再逐条执行标准 SQL；不调用模型。"""
    missing = [path for path in (REAL_QUESTIONS, REAL_DB_DIR) if not path.exists()]
    if missing:
        for path in missing:
            print(f"缺少 {path.relative_to(ROOT)}。先运行 python scripts/download_data.py。")
        return 2
    questions = real_questions()
    distribution = Counter(item["difficulty"] for item in questions)
    print(f"真实题库 {len(questions)} 道：" +
          "、".join(f"{name} {count} 道" for name, count in sorted(distribution.items())))
    broken = 0
    for item in questions:
        path = db.database_path(item["db_id"])
        if not path.is_file():
            print(f"{item['id']}：找不到数据库 {item['db_id']}")
            broken += 1
            continue
        result = eval_module.run_query(item["db_id"], item["sql"])
        if not result.ok:
            print(f"{item['id']}：标准 SQL 执行失败：{result.error}")
            broken += 1
    if broken:
        print(f"{broken} 道题没有通过检查；请检查下载是否完整。")
        return 1
    print("标准 SQL 全部可以执行。加 --with-model 才会调用模型（需要密钥和预算）。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="执行正确率评测：基线或 Agent。")
    parser.add_argument("--data", choices=("fixtures", "real"), default="fixtures")
    parser.add_argument("--system", choices=("baseline", "agent", "both"), default="both")
    parser.add_argument("--split", choices=("all", "tune", "report"), default="all")
    parser.add_argument("--max-steps", type=int, default=10)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--with-model", action="store_true",
                        help="真实数据模式下真的调用模型；需要密钥和预算。")
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args(argv)

    try:
        if args.max_steps < 1:
            raise ValueError("max_steps 必须为正数")
        if args.data == "real" and args.with_model:
            if args.split == "all":
                raise ValueError("真实抽样须选 tune 或 report")
            if args.split == "report" and (args.limit is not None or args.system == "both"):
                raise ValueError("报告题须按单个系统完整运行一次")
        if args.data == "fixtures":
            use_fixture_environment()
            questions = fixture_questions()
            data = "fixtures"
        else:
            if not args.with_model:
                return check_real_data()
            if llm.is_offline():
                print("真实模式要调用模型，但 LLM_OFFLINE=1。去掉离线设置后再运行。",
                      file=sys.stderr)
                return 2
            if not os.environ.get("LLM_API_KEY", "").strip():
                print("真实模式需要 LLM_API_KEY 和预算；这次没有发请求。", file=sys.stderr)
                return 2
            questions = real_questions()
            data = "real"
        questions = select_questions(questions, args.split, REAL_SPLITS if data == "real" else None)
        if args.limit is not None:
            if args.limit <= 0:
                raise ValueError("--limit 必须大于 0。")
            questions = questions[:args.limit]
    except ValueError as exc:
        print(f"题库或题号文件有问题：{exc}", file=sys.stderr)
        return 2

    if data == "real" and args.split == "report":
        # 先独占登记，换运行编号或步数也不能重跑。中断时保留登记。
        lock = ROOT / "runs" / f"bird-sample-report-{args.system}.lock"
        lock.parent.mkdir(exist_ok=True)
        try:
            with lock.open("x", encoding="utf-8") as f:
                json.dump(vars(args), f)
        except FileExistsError:
            print("该系统已登记报告题运行，禁止重复调参。", file=sys.stderr)
            return 2

    if args.system == "both":
        metrics = run_pair(questions, data=data, max_steps=args.max_steps)
    else:
        metrics = run_system(args.system, questions, data=data, max_steps=args.max_steps)
        metrics["total"] = len(questions)

    if data == "real":
        metrics["split"] = args.split
        metrics["seed"] = json.loads(REAL_SPLITS.read_text(encoding="utf-8"))["seed"]
        for row in metrics.get("configs", [metrics]):
            row["config"] = f"{args.split} {row['config']}"
    path = eval_module.write_metrics(metrics, args.run_id)
    summary = metrics.get("paired") or {key: metrics[key] for key in ("total", "accuracy")}
    print(json.dumps(summary, ensure_ascii=False))
    print(f"写到 {path}")
    if data == "fixtures":
        print("夹具结果来自录好的模型回复和夹具库，不是真实模型成绩。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
