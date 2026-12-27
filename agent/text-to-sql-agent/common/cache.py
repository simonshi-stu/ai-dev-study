"""模型调用的缓存。

两层：
1. 本地缓存 `.cache/llm.sqlite`：每次真实调用的回复都存进来，同一请求第二次直接读。
   同一个文件里另有一张表记录每次真实调用的估算花费，用来执行花费上限。
2. 录好的回复 `recordings/llm.jsonl`：随仓库提交，只读。没有密钥的人靠它看回放、跑测试。

缓存键分两种：
- 本地缓存用 cache_key()：模型名、消息、工具、参数的 SHA-256。换了模型就是另一次请求。
- 录好的回复用 recording_key()：只算消息、工具、参数，不含模型名。
  这样换了 LLM_MODEL，录好的回复照样能用。
参数在算键前都经过 normalize_params()，0 和 0.0、0 和 False 算出同一个键。
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CACHE_PATH = ROOT / ".cache" / "llm.sqlite"
DEFAULT_RECORDINGS_PATH = ROOT / "recordings" / "llm.jsonl"

# chat() 的默认参数。手写的回复没写某个参数时用这里的值补上。
DEFAULT_PARAMS = {"temperature": 0.0, "json_mode": False}


def cache_path() -> Path:
    """本地缓存文件的位置。环境变量 LLM_CACHE_PATH 可以改，测试用。"""
    return Path(os.environ.get("LLM_CACHE_PATH") or DEFAULT_CACHE_PATH)


def recordings_path() -> Path:
    """录好的回复文件的位置。环境变量 LLM_RECORDINGS_PATH 可以改，测试用。"""
    return Path(os.environ.get("LLM_RECORDINGS_PATH") or DEFAULT_RECORDINGS_PATH)


def normalize_params(params: dict | None) -> dict:
    """补齐缺的参数，并统一类型：temperature 转成 float，json_mode 转成 bool。"""
    merged = {**DEFAULT_PARAMS, **(params or {})}
    merged["temperature"] = float(merged["temperature"])
    merged["json_mode"] = bool(merged["json_mode"])
    return merged


def _sha256(payload: dict) -> str:
    # sort_keys 保证字典的键顺序不影响结果；ensure_ascii=False 让中文按原样参与计算
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _request_key(model: str, messages: list[dict], tools: list[dict] | None = None,
                 params: dict | None = None) -> str:
    """chat() 用的缓存键，和 cache_key() 相同。"""
    return _sha256({"model": model, "messages": messages,
                    "tools": tools or [], "params": params or {}})


def cache_key(model: str, messages: list[dict], tools: list[dict] | None = None,
              params: dict | None = None) -> str:
    """本地缓存的键：模型名、消息、工具、参数的 SHA-256。算法和 chat() 内部用的 _request_key 相同。"""
    return _sha256({"model": model, "messages": messages,
                    "tools": tools or [], "params": params or {}})


def recording_key(messages: list[dict], tools: list[dict] | None = None,
                  params: dict | None = None) -> str:
    """录好的回复的键：消息、工具、参数的 SHA-256，不含模型名。参数先补齐默认值。"""
    return _sha256({"messages": messages, "tools": tools or [],
                    "params": normalize_params(params)})


# ---------- 本地 SQLite 缓存 ----------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS responses (
    key        TEXT PRIMARY KEY,
    model      TEXT NOT NULL,
    response   TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS spend (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    key        TEXT NOT NULL,
    model      TEXT NOT NULL,
    cost_cny   REAL NOT NULL,
    created_at REAL NOT NULL
);
"""


def _connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path) if path else cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(_SCHEMA)
    return conn


def get(key: str, path: Path | None = None) -> dict | None:
    """读本地缓存。没有就返回 None。"""
    conn = _connect(path)
    try:
        row = conn.execute("SELECT response FROM responses WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    return json.loads(row[0]) if row else None


def put(key: str, response: dict, *, model: str = "", path: Path | None = None) -> None:
    """写本地缓存。同一个键再写一次会覆盖。"""
    conn = _connect(path)
    try:
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO responses (key, model, response, created_at) VALUES (?, ?, ?, ?)",
                (key, model, json.dumps(response, ensure_ascii=False), time.time()),
            )
    finally:
        conn.close()


def add_spend(key: str, model: str, cost_cny: float, path: Path | None = None) -> None:
    """记一笔真实调用的估算花费。"""
    conn = _connect(path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO spend (key, model, cost_cny, created_at) VALUES (?, ?, ?, ?)",
                (key, model, float(cost_cny), time.time()),
            )
    finally:
        conn.close()


def total_spend(path: Path | None = None) -> float:
    """到目前为止真实调用的估算花费合计，单位元。"""
    conn = _connect(path)
    try:
        (total,) = conn.execute("SELECT COALESCE(SUM(cost_cny), 0) FROM spend").fetchone()
    finally:
        conn.close()
    return float(total)


# ---------- 录好的回复（只读） ----------

# 解析结果按文件缓存：{绝对路径: (修改时间, 文件大小, 解析结果)}。文件变了才重读。
_recordings_memo: dict[str, tuple[int, int, dict[str, dict]]] = {}


def load_recordings(path: Path | None = None) -> dict[str, dict]:
    """读 llm.jsonl，返回 {录制键: 回复}。录制键见 recording_key()，不含模型名。

    每行一个 JSON 对象，有两种写法：
    - 给请求内容，由这里算键。手写假回复用这种：
      {"messages": [...], "tools": [...], "params": {...}, "response": {...}}
      tools 和 params 可以省略。params 没写或只写了一部分时，按 chat() 的默认值
      （temperature 0.0、json_mode false）补齐再算键。
      可以另写一个 "model" 字段记下是哪个模型录的，它不参与匹配。
    - 直接给键：{"key": "<recording_key() 的结果>", "response": {...}}

    所以不管 .env 里的 LLM_MODEL 设成什么，同样的消息、工具和参数都能读到同一条回复。
    空行和以 // 开头的行跳过。
    解析结果按文件路径和修改时间缓存，文件没变时不重读。
    """
    path = Path(path) if path else recordings_path()
    memo_key = str(path.resolve())
    try:
        st = path.stat()
    except FileNotFoundError:
        _recordings_memo.pop(memo_key, None)
        return {}
    cached = _recordings_memo.get(memo_key)
    if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]
    table = _parse_recordings(path)
    _recordings_memo[memo_key] = (st.st_mtime_ns, st.st_size, table)
    return table


def _parse_recordings(path: Path) -> dict[str, dict]:
    table: dict[str, dict] = {}
    with path.open(encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            line = line.strip()
            if not line or line.startswith("//"):
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"{path} 第 {lineno} 行不是合法的 JSON：{e.msg}") from e
            if "response" not in item:
                raise ValueError(f"{path} 第 {lineno} 行缺少 response 字段。")
            if "key" in item:
                key = item["key"]
            elif "messages" in item:
                key = recording_key(item["messages"], item.get("tools"), item.get("params"))
            else:
                raise ValueError(f"{path} 第 {lineno} 行既没有 key 也没有 messages，无法匹配请求。")
            table[key] = item["response"]
    return table


def get_recording(key: str, path: Path | None = None) -> dict | None:
    """按录制键找录好的回复。没有就返回 None。"""
    return load_recordings(path).get(key)


def recording_line(model: str, messages: list[dict], tools: list[dict] | None,
                   params: dict | None, response: dict) -> str:
    """生成 llm.jsonl 里的一行（按请求内容写），给录制脚本和手写假回复用。

    model 只作记录，不参与匹配。params 写成补齐后的完整形式。
    """
    item = {"model": model, "messages": messages, "tools": tools or [],
            "params": normalize_params(params), "response": response}
    return json.dumps(item, ensure_ascii=False)
