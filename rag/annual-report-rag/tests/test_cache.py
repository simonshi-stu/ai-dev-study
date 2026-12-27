import json

import pytest

from common import cache

MSGS = [{"role": "user", "content": "苹果 2022 年营收是多少？"}]


def test_key_is_stable_and_ignores_dict_order():
    a = cache.cache_key("m", [{"role": "user", "content": "hi"}], None, {"temperature": 0, "json_mode": False})
    b = cache.cache_key("m", [{"content": "hi", "role": "user"}], [], {"json_mode": False, "temperature": 0})
    assert a == b
    assert len(a) == 64


@pytest.mark.parametrize("change", ["model", "messages", "tools", "params"])
def test_key_changes_with_every_part(change):
    base = dict(model="m", messages=MSGS, tools=None, params={"temperature": 0.0})
    other = dict(base)
    other[change] = {
        "model": "m2",
        "messages": [{"role": "user", "content": "苹果 2021 年营收是多少？"}],
        "tools": [{"type": "function", "function": {"name": "f"}}],
        "params": {"temperature": 0.7},
    }[change]
    assert cache.cache_key(**base) != cache.cache_key(**other)


def test_put_then_get_and_miss():
    assert cache.get("nope") is None
    cache.put("k1", {"text": "你好", "usage": {"input_tokens": 3, "output_tokens": 1}}, model="m")
    assert cache.get("k1") == {"text": "你好", "usage": {"input_tokens": 3, "output_tokens": 1}}
    cache.put("k1", {"text": "覆盖"}, model="m")
    assert cache.get("k1") == {"text": "覆盖"}


def test_spend_adds_up():
    assert cache.total_spend() == 0.0
    cache.add_spend("k1", "m", 0.25)
    cache.add_spend("k2", "m", 0.5)
    assert cache.total_spend() == pytest.approx(0.75)


def test_recordings_accept_key_or_request(tmp_path):
    # 录好的回复改用不含模型名的 recording_key 匹配
    key = cache.recording_key(MSGS, None, {"temperature": 0.0, "json_mode": False})
    path = tmp_path / "rec.jsonl"
    path.write_text(
        "// 注释行\n"
        "\n"
        + json.dumps({"key": "abc", "response": {"text": "按键"}}, ensure_ascii=False) + "\n"
        + cache.recording_line("m", MSGS, None, {"temperature": 0.0, "json_mode": False},
                               {"text": "按请求"}) + "\n",
        encoding="utf-8",
    )
    table = cache.load_recordings(path)
    assert table["abc"] == {"text": "按键"}
    assert table[key] == {"text": "按请求"}
    assert cache.get_recording(key, path) == {"text": "按请求"}


def test_recordings_missing_file_is_empty(tmp_path):
    assert cache.load_recordings(tmp_path / "none.jsonl") == {}


def test_recordings_bad_line_names_the_line(tmp_path):
    path = tmp_path / "rec.jsonl"
    path.write_text('{"key": "a", "response": {}}\n{坏的\n', encoding="utf-8")
    with pytest.raises(ValueError, match="第 2 行"):
        cache.load_recordings(path)


def test_recordings_without_response_is_an_error(tmp_path):
    path = tmp_path / "rec.jsonl"
    path.write_text('{"key": "a"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="response"):
        cache.load_recordings(path)


def test_recordings_are_parsed_once_until_the_file_changes(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    path = tmp_path / "rec.jsonl"
    path.write_text(json.dumps({"key": "a", "response": {"text": "旧"}}) + "\n", encoding="utf-8")
    opened = []
    real_open = Path.open

    def counting_open(self, *args, **kwargs):
        mode = args[0] if args else kwargs.get("mode", "r")
        if self == path and "r" in mode:          # 只数读文件，不数测试自己写文件
            opened.append(1)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counting_open)
    assert cache.get_recording("a", path) == {"text": "旧"}
    assert cache.get_recording("a", path) == {"text": "旧"}
    assert cache.get_recording("missing", path) is None
    assert len(opened) == 1

    path.write_text(json.dumps({"key": "a", "response": {"text": "新"}}) + "\n", encoding="utf-8")
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
    assert cache.get_recording("a", path) == {"text": "新"}
    assert len(opened) == 2
