"""索引存盘和读盘的离线检查。"""

from __future__ import annotations

import json

import pytest

from finrag import index as index_module
from finrag.types import Chunk, Index


def _index() -> Index:
    chunks = [
        Chunk("NOVA_2024_10K.pdf-p1-c0", "NOVA_2024_10K.pdf", "NOVA", 2024, 1, "Revenue 120"),
        Chunk("NOVA_2024_10K.pdf-p2-c0", "NOVA_2024_10K.pdf", "NOVA", 2024, 2, "Net income 12"),
    ]
    return Index(chunks=chunks, dense=[[0.6, 0.8], [0.8, 0.6]])


def test_index_path_is_under_data_index() -> None:
    path = index_module.index_path("financebench")
    assert path.name == "financebench.json"
    assert path.parent == index_module.ROOT / "data" / "index"


def test_save_then_load_round_trips(tmp_path) -> None:
    target = tmp_path / "nested" / "index.json"
    written = index_module.save_index(_index(), target)
    assert written == target

    loaded = index_module.load_index(target)

    assert loaded.chunks == _index().chunks
    assert loaded.dense == _index().dense


def test_load_missing_file_explains_what_to_do(tmp_path) -> None:
    with pytest.raises(FileNotFoundError, match="先运行"):
        index_module.load_index(tmp_path / "missing.json")


def test_load_rejects_another_index_version(tmp_path) -> None:
    target = index_module.save_index(_index(), tmp_path / "index.json")
    payload = json.loads(target.read_text(encoding="utf-8"))
    payload["version"] = index_module.INDEX_VERSION + 1
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="索引版本"):
        index_module.load_index(target)
