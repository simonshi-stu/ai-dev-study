import json

import pytest

from common import cache, llm
from common.llm import ChatResult, ToolCall, Usage

MSGS = [{"role": "system", "content": "只回答数字。"},
        {"role": "user", "content": "1 加 1 等于几？"}]


class FakeBackend:
    """记录被调用了几次，按顺序返回准备好的回复。"""

    def __init__(self, *results):
        self.results = list(results) or [ChatResult(text="2", usage=Usage(100, 10))]
        self.calls = []

    def complete(self, **kwargs):
        self.calls.append(kwargs)
        r = self.results[min(len(self.calls), len(self.results)) - 1]
        return ChatResult(text=r.text, tool_calls=list(r.tool_calls), usage=r.usage)


class ExplodingBackend:
    def complete(self, **kwargs):
        raise AssertionError("不该发真实请求")


@pytest.fixture
def online(monkeypatch):
    monkeypatch.setenv("LLM_OFFLINE", "0")


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setenv("LLM_OFFLINE", "1")


def key_for(messages=MSGS, *, model=llm.DEFAULT_MODEL, tools=None, temperature=0.0, json_mode=False):
    return cache.cache_key(model, messages, tools, {"temperature": temperature, "json_mode": json_mode})


def write_recording(messages, response, **kw):
    path = cache.recordings_path()
    model = kw.get("model", llm.DEFAULT_MODEL)
    line = cache.recording_line(model, messages, kw.get("tools"),
                                {"temperature": 0.0, "json_mode": False}, response)
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---------- 离线 ----------

def test_offline_miss_raises_clear_error_without_calling_backend(offline):
    llm.set_backend(ExplodingBackend())
    with pytest.raises(llm.OfflineCacheMiss) as info:
        llm.chat(MSGS)
    msg = str(info.value)
    assert "LLM_OFFLINE=1" in msg
    assert "llm.jsonl" in msg
    assert "没有发网络请求" in msg


def test_offline_reads_local_cache(offline):
    llm.set_backend(ExplodingBackend())
    cache.put(key_for(), {"text": "2", "tool_calls": [], "usage": {"input_tokens": 5, "output_tokens": 1}})
    r = llm.chat(MSGS)
    assert r.text == "2"
    assert r.cached is True
    assert r.usage == Usage(5, 1)


def test_offline_reads_recordings(offline):
    llm.set_backend(ExplodingBackend())
    write_recording(MSGS, {"text": "录好的 2"})
    r = llm.chat(MSGS)
    assert r.text == "录好的 2"
    assert r.cached is True


def test_local_cache_wins_over_recordings(offline):
    write_recording(MSGS, {"text": "录好的"})
    cache.put(key_for(), {"text": "本地的"})
    assert llm.chat(MSGS).text == "本地的"


def test_offline_is_default_off_but_env_1_turns_it_on(monkeypatch):
    monkeypatch.delenv("LLM_OFFLINE", raising=False)
    assert llm.is_offline() is False
    monkeypatch.setenv("LLM_OFFLINE", "1")
    assert llm.is_offline() is True


# ---------- 真实调用路径（用假后端） ----------

def test_miss_calls_backend_once_then_cache(online):
    fake = FakeBackend()
    llm.set_backend(fake)
    first = llm.chat(MSGS)
    second = llm.chat(MSGS)
    assert first.text == second.text == "2"
    assert first.cached is False
    assert second.cached is True
    assert len(fake.calls) == 1
    assert fake.calls[0]["model"] == llm.DEFAULT_MODEL
    assert fake.calls[0]["temperature"] == 0.0


def test_every_parameter_is_part_of_the_key(online):
    fake = FakeBackend()
    llm.set_backend(fake)
    llm.chat(MSGS)
    llm.chat(MSGS, temperature=0.7)
    llm.chat(MSGS, json_mode=True)
    llm.chat(MSGS, model="other-model")
    llm.chat(MSGS, tools=[{"type": "function", "function": {"name": "f", "parameters": {}}}])
    assert len(fake.calls) == 5


def test_model_comes_from_env(online, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "my-model")
    fake = FakeBackend()
    llm.set_backend(fake)
    llm.chat(MSGS)
    assert fake.calls[0]["model"] == "my-model"


def test_tool_calls_survive_the_cache(online):
    call = ToolCall(id="call_1", name="run_sql", arguments={"sql": "SELECT 1"},
                    raw_arguments='{"sql": "SELECT 1"}')
    llm.set_backend(FakeBackend(ChatResult(text="", tool_calls=[call], usage=Usage(10, 5))))
    llm.chat(MSGS)
    again = llm.chat(MSGS)
    assert again.cached is True
    assert again.tool_calls == [call]


# ---------- 花费上限 ----------

def test_spend_is_recorded_with_prices(online, monkeypatch):
    monkeypatch.setenv("LLM_PRICE_INPUT_CNY_PER_M", "2")
    monkeypatch.setenv("LLM_PRICE_OUTPUT_CNY_PER_M", "8")
    llm.set_backend(FakeBackend(ChatResult(text="x", usage=Usage(1_000_000, 500_000))))
    llm.chat(MSGS)
    assert cache.total_spend() == pytest.approx(2 + 4)
    llm.chat(MSGS)                      # 命中缓存，不再计费
    assert cache.total_spend() == pytest.approx(6)


def test_budget_blocks_new_real_calls(online, monkeypatch):
    monkeypatch.setenv("LLM_BUDGET_CNY", "1")
    fake = FakeBackend(ChatResult(text="贵", usage=Usage(1_000_000, 0)))   # 默认单价下 2 元
    llm.set_backend(fake)
    llm.chat(MSGS)                                                       # 花费前是 0，可以发
    with pytest.raises(llm.BudgetExceeded) as info:
        llm.chat([{"role": "user", "content": "另一个问题"}])
    assert "LLM_BUDGET_CNY" in str(info.value)
    assert len(fake.calls) == 1


def test_budget_does_not_block_cache_hits(online, monkeypatch):
    monkeypatch.setenv("LLM_BUDGET_CNY", "0")
    llm.set_backend(ExplodingBackend())
    cache.put(key_for(), {"text": "缓存"})
    assert llm.chat(MSGS).text == "缓存"


def test_conservative_guard_blocks_before_backend(online, monkeypatch):
    monkeypatch.setenv("LLM_BUDGET_CNY", "0.000001")
    monkeypatch.setenv("LLM_BUDGET_GUARD_FRACTION", "0.8")
    monkeypatch.setenv("LLM_MAX_OUTPUT_TOKENS", "1024")
    fake = FakeBackend()
    llm.set_backend(fake)
    with pytest.raises(llm.BudgetExceeded, match="没有发请求"):
        llm.chat(MSGS)
    assert not fake.calls
    assert cache.total_spend() == 0


def test_output_limit_is_in_cache_key_and_cache_works_at_guard(online, monkeypatch):
    monkeypatch.setenv("LLM_MAX_OUTPUT_TOKENS", "512")
    fake = FakeBackend()
    llm.set_backend(fake)
    llm.chat(MSGS)
    monkeypatch.setenv("LLM_BUDGET_CNY", "0")
    monkeypatch.setenv("LLM_BUDGET_GUARD_FRACTION", "0.8")
    assert llm.chat(MSGS).cached
    monkeypatch.setenv("LLM_MAX_OUTPUT_TOKENS", "1024")
    with pytest.raises(llm.BudgetExceeded):
        llm.chat(MSGS)
    assert len(fake.calls) == 1


def test_default_budget_is_20(monkeypatch):
    assert llm.budget_cny() == 20.0


def test_bad_budget_value_is_explained(online, monkeypatch):
    monkeypatch.setenv("LLM_BUDGET_CNY", "二十")
    llm.set_backend(ExplodingBackend())
    with pytest.raises(llm.LLMError, match="LLM_BUDGET_CNY"):
        llm.chat(MSGS)


# ---------- 默认后端 ----------

def test_network_is_blocked_in_tests():
    import socket
    from tests.conftest import NetworkBlocked
    with pytest.raises(NetworkBlocked):
        socket.create_connection(("127.0.0.1", 80), timeout=1)


def test_offline_with_a_key_still_sends_nothing(offline, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-test")
    with pytest.raises(llm.OfflineCacheMiss):
        llm.chat(MSGS)
    assert cache.total_spend() == 0.0

def test_default_backend_without_key_explains_what_to_do(online):
    with pytest.raises(llm.MissingApiKey, match=".env.example"):
        llm.chat(MSGS)
    assert cache.total_spend() == 0.0



def test_int_temperature_and_falsy_json_mode_share_the_cache(online):
    fake = FakeBackend()
    llm.set_backend(fake)
    llm.chat(MSGS, temperature=0)
    again = llm.chat(MSGS, temperature=0.0, json_mode=0)
    assert again.cached is True
    assert len(fake.calls) == 1


def test_recordings_match_whatever_model_is_configured(offline, monkeypatch):
    write_recording(MSGS, {"text": "录好的"}, model="deepseek-chat")
    monkeypatch.setenv("LLM_MODEL", "another-model")
    r = llm.chat(MSGS)
    assert r.text == "录好的"
    assert r.cached is True


def test_local_cache_still_depends_on_the_model(offline, monkeypatch):
    cache.put(key_for(model="model-a"), {"text": "A 的回复"})
    with pytest.raises(llm.OfflineCacheMiss):
        llm.chat(MSGS, model="model-b")
    assert llm.chat(MSGS, model="model-a").text == "A 的回复"


@pytest.mark.parametrize("params", [None, {}, {"temperature": 0}, {"json_mode": False}])
def test_handwritten_recording_without_full_params_matches_defaults(offline, params):
    item = {"messages": MSGS, "response": {"text": "手写的"}}
    if params is not None:
        item["params"] = params
    cache.recordings_path().write_text(json.dumps(item, ensure_ascii=False) + "\n", encoding="utf-8")
    assert llm.chat(MSGS).text == "手写的"


def test_partial_params_keep_the_values_that_were_written(offline):
    item = {"messages": MSGS, "params": {"json_mode": True}, "response": {"text": "JSON 模式"}}
    cache.recordings_path().write_text(json.dumps(item, ensure_ascii=False) + "\n", encoding="utf-8")
    assert llm.chat(MSGS, json_mode=True).text == "JSON 模式"
    with pytest.raises(llm.OfflineCacheMiss):
        llm.chat(MSGS)
