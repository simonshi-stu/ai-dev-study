"""所有测试共用的设置。

- 默认禁止网络连接：任何测试想连网都会立刻失败，用来证明离线也能通过。
  只有标了 real_model 的测试放行（它默认跳过）。
- 模型缓存、录好的回复、运行记录都指到临时目录，不碰项目里的真实文件。
- 不读项目里的 .env，测试结果不受本机配置影响。
"""

from __future__ import annotations

import socket

import pytest

from common import embed, llm


class NetworkBlocked(RuntimeError):
    pass


_connect = socket.socket.connect


def _refuse(*args, **kwargs):
    raise NetworkBlocked("测试里不允许网络连接。")


def _loopback_only(self, address):
    """Windows 的事件循环要连本机回环地址，其余一律拒绝。"""
    if isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1"):
        return _connect(self, address)
    _refuse()


@pytest.fixture(autouse=True)
def no_network(request, monkeypatch):
    if request.node.get_closest_marker("real_model"):
        yield
        return
    monkeypatch.setattr(socket.socket, "connect", _loopback_only)
    monkeypatch.setattr(socket.socket, "connect_ex", _refuse)
    monkeypatch.setattr(socket, "create_connection", _refuse)
    monkeypatch.setattr(socket, "getaddrinfo", _refuse)
    yield


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_CACHE_PATH", str(tmp_path / "llm.sqlite"))
    monkeypatch.setenv("LLM_RECORDINGS_PATH", str(tmp_path / "llm.jsonl"))
    monkeypatch.setenv("RUNS_DIR", str(tmp_path / "runs"))
    for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_BUDGET_CNY",
                 "LLM_PRICE_INPUT_CNY_PER_M", "LLM_PRICE_OUTPUT_CNY_PER_M"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "_dotenv_loaded", True)
    llm.set_backend(None)
    embed.set_encoder(None)
    yield
    llm.set_backend(None)
    embed.set_encoder(None)
