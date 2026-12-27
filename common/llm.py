"""模型接口。整个项目只通过这里的 chat() 调用大模型。

一次 chat() 的顺序：
1. 查本地缓存 `.cache/llm.sqlite`，键里含模型名。
2. 查录好的回复 `recordings/llm.jsonl`，键里不含模型名，换了模型也能读到。
3. 都没有时：
   - LLM_OFFLINE=1，抛出 OfflineCacheMiss，不发网络请求；
   - 累计估算花费已到 LLM_BUDGET_CNY，抛出 BudgetExceeded；
   - 否则发真实请求，结果写进本地缓存，并记下估算花费。

默认用 OpenAI 兼容接口调用 DeepSeek，地址、密钥、模型名从 .env 读取。
接别的模型时写一个新的 Backend，用 set_backend() 换上。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from common import cache

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_BUDGET_CNY = 20.0
# 估算用的单价，元 / 百万 token。只用于花费上限，可在 .env 里改。
DEFAULT_PRICE_INPUT = 2.0
DEFAULT_PRICE_OUTPUT = 8.0


# ---------- 返回值 ----------

@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict            # 解析后的参数；解析失败时是空字典
    raw_arguments: str = ""    # 模型原样给出的参数字符串


@dataclass
class ChatResult:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    cached: bool = False

    def to_dict(self) -> dict:
        """存进缓存的格式。不含 cached，它取决于这一次是从哪里读到的。"""
        d = asdict(self)
        d.pop("cached")
        return d

    @classmethod
    def from_dict(cls, d: dict, *, cached: bool) -> "ChatResult":
        calls = [ToolCall(**c) for c in d.get("tool_calls") or []]
        usage = Usage(**(d.get("usage") or {}))
        return cls(text=d.get("text") or "", tool_calls=calls, usage=usage, cached=cached)


# ---------- 错误 ----------

class LLMError(RuntimeError):
    """模型调用相关的错误。"""


class OfflineCacheMiss(LLMError):
    """离线模式下缓存里没有这次请求。"""


class BudgetExceeded(LLMError):
    """累计估算花费已到上限。"""


class MissingApiKey(LLMError):
    """需要真实调用但没有密钥。"""


# ---------- 配置 ----------

_dotenv_loaded = False


def _load_dotenv() -> None:
    """读一次项目根目录的 .env。已经存在的环境变量优先。"""
    global _dotenv_loaded
    if _dotenv_loaded:
        return
    _dotenv_loaded = True
    env_file = ROOT / ".env"
    if env_file.is_file():
        from dotenv import load_dotenv
        load_dotenv(env_file, override=False)


def _env_float(name: str, default: float) -> float:
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    try:
        return float(value)
    except ValueError as e:
        raise LLMError(f".env 里的 {name}={value!r} 不是数字。改成数字后再运行。") from e


def is_offline() -> bool:
    _load_dotenv()
    return os.environ.get("LLM_OFFLINE", "").strip() == "1"


def default_model() -> str:
    _load_dotenv()
    return os.environ.get("LLM_MODEL", "").strip() or DEFAULT_MODEL


def budget_cny() -> float:
    _load_dotenv()
    return _env_float("LLM_BUDGET_CNY", DEFAULT_BUDGET_CNY)


def estimate_cost_cny(usage: Usage) -> float:
    """按单价估算一次调用的花费，单位元。"""
    _load_dotenv()
    p_in = _env_float("LLM_PRICE_INPUT_CNY_PER_M", DEFAULT_PRICE_INPUT)
    p_out = _env_float("LLM_PRICE_OUTPUT_CNY_PER_M", DEFAULT_PRICE_OUTPUT)
    return (usage.input_tokens * p_in + usage.output_tokens * p_out) / 1_000_000


def configured_output_limit() -> int | None:
    """Optional explicit completion limit, also included in cache keys."""
    _load_dotenv()
    raw = os.environ.get("LLM_MAX_OUTPUT_TOKENS", "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise LLMError("LLM_MAX_OUTPUT_TOKENS must be a positive integer.") from exc
    if value <= 0:
        raise LLMError("LLM_MAX_OUTPUT_TOKENS must be a positive integer.")
    return value


def reserve_cost_cny(messages: list[dict], tools: list[dict] | None,
                     output_limit: int) -> float:
    """Conservative request estimate: UTF-8 bytes plus framing and capped output."""
    payload = json.dumps({"messages": messages, "tools": tools or []}, ensure_ascii=False)
    input_bound = len(payload.encode("utf-8")) + 256 * (len(messages) + len(tools or []) + 1)
    return estimate_cost_cny(Usage(input_bound, output_limit))


# ---------- 适配层 ----------

class Backend(Protocol):
    def complete(self, *, model: str, messages: list[dict], tools: list[dict] | None,
                 temperature: float, json_mode: bool) -> ChatResult: ...


class OpenAICompatBackend:
    """OpenAI 兼容接口。DeepSeek 用这个。"""

    def complete(self, *, model, messages, tools, temperature, json_mode) -> ChatResult:
        _load_dotenv()
        api_key = os.environ.get("LLM_API_KEY", "").strip()
        if not api_key:
            raise MissingApiKey(
                "没有找到模型密钥。把 .env.example 复制为 .env 并填入 LLM_API_KEY，然后重新运行。")
        from openai import OpenAI

        client = OpenAI(api_key=api_key,
                        base_url=os.environ.get("LLM_BASE_URL", "").strip() or DEFAULT_BASE_URL,
                        max_retries=0)
        kwargs: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
        output_limit = configured_output_limit()
        if output_limit is not None:
            kwargs["max_tokens"] = output_limit
        if tools:
            kwargs["tools"] = tools
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions.create(**kwargs)
        msg = resp.choices[0].message
        calls = []
        for c in msg.tool_calls or []:
            raw = c.function.arguments or ""
            try:
                args = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                args = {}
            calls.append(ToolCall(id=c.id, name=c.function.name, arguments=args, raw_arguments=raw))
        usage = Usage(
            input_tokens=getattr(resp.usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(resp.usage, "completion_tokens", 0) or 0,
        )
        return ChatResult(text=msg.content or "", tool_calls=calls, usage=usage)


_backend: Backend | None = None


def set_backend(backend: Backend | None) -> None:
    """换掉真实调用用的后端。传 None 恢复默认。"""
    global _backend
    _backend = backend


def get_backend() -> Backend:
    return _backend or OpenAICompatBackend()


# ---------- 对外接口 ----------

def build_messages(system: str, question: str, history: list[dict] | None = None) -> list[dict]:
    """组装一次对话的 messages：先放 system，再接历史，最后放这一轮的 user 问题。"""
    messages = [{"role": "system", "content": system}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": question})
    return messages


def chat(messages: list[dict], *, tools: list[dict] | None = None, model: str | None = None,
         temperature: float = 0.0, json_mode: bool = False) -> ChatResult:
    """调用模型，返回 ChatResult(text, tool_calls, usage, cached)。"""
    model = model or default_model()
    # 先统一类型：temperature=0 和 0.0、json_mode=0 和 False 要算出同一个键
    temperature = float(temperature)
    json_mode = bool(json_mode)
    params = cache.normalize_params({"temperature": temperature, "json_mode": json_mode})
    output_limit = configured_output_limit()
    if output_limit is not None:
        params["max_tokens"] = output_limit
    key = cache._request_key(model, messages, tools, params)

    hit = cache.get(key)
    if hit is not None:
        return ChatResult.from_dict(hit, cached=True)

    recorded = cache.get_recording(cache.recording_key(messages, tools, params))
    if recorded is not None:
        return ChatResult.from_dict(recorded, cached=True)

    if is_offline():
        raise OfflineCacheMiss(
            f"离线模式（LLM_OFFLINE=1）下没有找到这次请求的缓存，没有发网络请求。"
            f"模型 {model}，缓存键 {key[:12]}。"
            f"本地缓存 {cache.cache_path()} 和录好的回复 {cache.recordings_path()} 里都没有。"
            f"要么把这次请求的回复写进 llm.jsonl，要么去掉 LLM_OFFLINE=1 并配置好 .env 再运行。")

    limit = budget_cny()
    spent = cache.total_spend()
    if spent >= limit:
        raise BudgetExceeded(
            f"累计估算花费 {spent:.2f} 元，已到上限 {limit:.2f} 元，这次没有发请求。"
            f"确认要继续时，调高 .env 里的 LLM_BUDGET_CNY。")

    guard = os.environ.get("LLM_BUDGET_GUARD_FRACTION", "").strip()
    if guard:
        fraction = _env_float("LLM_BUDGET_GUARD_FRACTION", 1.0)
        if not 0 < fraction <= 1 or output_limit is None:
            raise LLMError("Budget guard requires a fraction in (0, 1] and LLM_MAX_OUTPUT_TOKENS.")
        reserve = reserve_cost_cny(messages, tools, output_limit)
        if spent + reserve > limit * fraction:
            raise BudgetExceeded(
                f"累计估算花费 {spent:.6f} 元，加本次预估 {reserve:.6f} 元将超过预算保护线；没有发请求。")

    result = get_backend().complete(model=model, messages=messages, tools=tools,
                                    temperature=temperature, json_mode=json_mode)
    result.cached = False
    cache.put(key, result.to_dict(), model=model)
    cache.add_spend(key, model, estimate_cost_cny(result.usage))
    return result


def parse_json_reply(text: str) -> dict:
    """从模型回复里取出 JSON 对象。回复前后可能有多余的话；找不到时抛出 ValueError。"""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("回复里没有找到 JSON 对象。")
    return json.loads(text[start:end + 1])
