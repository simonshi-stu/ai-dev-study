"""排查 Agent 效果：消息被压缩的位置、重复调用、错题归类、配对对比。"""


def first_token_drop(events):
    """找出发给模型的消息第一次比上一次请求变少的那一步。"""
    previous = None
    call = 0
    for event in events:
        if event["kind"] != "llm":
            continue
        call += 1
        tokens = event["sent_messages"]["estimated_tokens"]
        if previous is not None and tokens < previous:
            return {"call": call, "before": previous, "after": tokens}
        previous = tokens
    return None


def repeat_cost(events):
    """数出重复的工具调用，以及被拒后改查 sqlite_master 的步数。"""
    seen = []
    counts = {"repeats": 0, "detour": 0}
    rejected = False
    for event in events:
        if event["kind"] != "tool":
            continue
        call = (event["name"], event["input"])
        if call in seen:
            counts["repeats"] += 1
        seen.append(call)
        output = event["output"]
        if isinstance(output, dict) and "重复调用" in str(output.get("error", "")):
            rejected = True
        elif rejected and event["name"] == "run_sql" and "sqlite_master" in event["input"].get("sql", "").lower():
            counts["detour"] += 1
    return counts


def wrong_answer_kinds(rows):
    """把错题分成空 SQL、能执行但列数不对、能执行但逻辑不对三类。"""
    counts = {"empty": 0, "columns": 0, "logic": 0}
    for row in rows:
        if row["correct"]:
            continue
        if not row["sql"].strip():
            counts["empty"] += 1
        elif row["columns"] is None:
            continue
        elif row["columns"] != row["gold_columns"]:
            counts["columns"] += 1
        else:
            counts["logic"] += 1
    return counts


def paired_gain(baseline, agent, baseline_cost, agent_cost):
    """同一批题上两组的交叉表，以及每多对一题多花的钱。"""
    table = {"both": 0, "baseline_only": 0, "agent_only": 0, "neither": 0}
    for qid in baseline:
        if qid not in agent:
            continue
        if baseline[qid] and agent[qid]:
            table["both"] += 1
        elif baseline[qid]:
            table["baseline_only"] += 1
        elif agent[qid]:
            table["agent_only"] += 1
        else:
            table["neither"] += 1
    gain = table["agent_only"] - table["baseline_only"]
    table["cost_per_extra"] = round((agent_cost - baseline_cost) / gain, 4) if gain > 0 else None
    return table
