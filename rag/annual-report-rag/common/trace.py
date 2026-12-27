"""运行轨迹。每一步写一行 JSON 到 runs/<运行编号>/trace.jsonl。

一行的样子：
    {"step": 3, "kind": "tool", "name": "run_sql", "input": {...}, "output": {...},
     "ms": 41, "usage": {"input_tokens": 0, "output_tokens": 0}}

失败分析和花费统计都读这份记录。
Agent 的模型步骤可附带 sent_messages：count 是发送的消息条数，
estimated_tokens 用消息预算的分词方法估算，不含工具定义，和接口返回的 usage 分开。
"""

from __future__ import annotations

import json
import os
import secrets
import time
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent
KINDS = ("retrieve", "rerank", "llm", "tool", "final", "note")


def runs_dir() -> Path:
    """轨迹的根目录。环境变量 RUNS_DIR 可以改，测试用。"""
    return Path(os.environ.get("RUNS_DIR") or ROOT / "runs")


def new_run_id() -> str:
    """运行编号：时间加 6 位随机字符，例如 20261203-142530-a1b2c3。"""
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _usage_dict(usage: Any) -> dict:
    if usage is None:
        return {"input_tokens": 0, "output_tokens": 0}
    if is_dataclass(usage):
        usage = asdict(usage)
    return {"input_tokens": int(usage.get("input_tokens", 0)),
            "output_tokens": int(usage.get("output_tokens", 0))}


def _jsonable(value: Any) -> Any:
    """dataclass 转成字典；其他认不出的对象转成字符串。"""
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    return str(value)


class Trace:
    """一次运行的轨迹。

        t = Trace()
        t.step("retrieve", "search_dense", {"query": q}, {"hits": 5}, ms=12)
        print(t.run_id, t.path)
    """

    def __init__(self, run_id: str | None = None, root: Path | None = None):
        self.run_id = run_id or new_run_id()
        self.dir = Path(root or runs_dir()) / self.run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "trace.jsonl"
        self.count = 0

    def step(self, kind: str, name: str, input: Any = None, output: Any = None, *,
             ms: float | None = None, usage: Any = None,
             sent_messages: dict | None = None) -> dict:
        """记一步，返回写入的那一行；sent_messages 是模型消息的数量和估算 token 数。"""
        if kind not in KINDS:
            raise ValueError(f"kind 只能是 {', '.join(KINDS)} 之一，收到的是 {kind!r}。")
        self.count += 1
        record = {
            "step": self.count,
            "kind": kind,
            "name": name,
            "input": input,
            "output": output,
            "ms": round(ms) if ms is not None else 0,
            "usage": _usage_dict(usage),
        }
        if sent_messages is not None:
            record["sent_messages"] = sent_messages
        line = json.dumps(record, ensure_ascii=False, default=_jsonable)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        return json.loads(line)

    @contextmanager
    def timed(self, kind: str, name: str, input: Any = None) -> Iterator[dict]:
        """计时记一步。在 with 里把结果放进 box["output"]，需要时放 box["usage"]。

            with t.timed("tool", "run_sql", {"sql": sql}) as box:
                box["output"] = run(sql)
        """
        box: dict = {"output": None, "usage": None}
        start = time.perf_counter()
        try:
            yield box
        finally:
            ms = (time.perf_counter() - start) * 1000
            self.step(kind, name, input, box["output"], ms=ms, usage=box["usage"])


def read_trace(path_or_run_id: str | Path, root: Path | None = None) -> list[dict]:
    """读一份轨迹。参数可以是文件路径，也可以是运行编号。"""
    p = Path(path_or_run_id)
    if not p.is_file():
        p = Path(root or runs_dir()) / str(path_or_run_id) / "trace.jsonl"
    with p.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
