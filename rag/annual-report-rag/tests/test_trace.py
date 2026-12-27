import json
from dataclasses import dataclass

import pytest

from common import trace
from common.llm import Usage


def test_steps_are_numbered_and_written_as_lines(tmp_path):
    t = trace.Trace(root=tmp_path)
    t.step("retrieve", "search_dense", {"query": "营收"}, {"hits": 5}, ms=12.4)
    t.step("tool", "run_sql", {"sql": "SELECT 1"}, {"rows": [[1]]}, ms=41,
           usage={"input_tokens": 3, "output_tokens": 0})
    lines = t.path.read_text(encoding="utf-8").splitlines()
    assert t.path == tmp_path / t.run_id / "trace.jsonl"
    assert len(lines) == 2
    second = json.loads(lines[1])
    assert second == {"step": 2, "kind": "tool", "name": "run_sql",
                      "input": {"sql": "SELECT 1"}, "output": {"rows": [[1]]},
                      "ms": 41, "usage": {"input_tokens": 3, "output_tokens": 0}}
    assert json.loads(lines[0])["ms"] == 12


def test_chinese_is_kept_readable(tmp_path):
    t = trace.Trace(root=tmp_path)
    t.step("note", "说明", "检索结果为空")
    assert "检索结果为空" in t.path.read_text(encoding="utf-8")


def test_unknown_kind_is_rejected(tmp_path):
    t = trace.Trace(root=tmp_path)
    with pytest.raises(ValueError, match="kind"):
        t.step("search", "x")
    assert t.count == 0


def test_usage_dataclass_and_missing_usage(tmp_path):
    t = trace.Trace(root=tmp_path)
    a = t.step("llm", "chat", usage=Usage(120, 30))
    b = t.step("final", "answer")
    assert a["usage"] == {"input_tokens": 120, "output_tokens": 30}
    assert b["usage"] == {"input_tokens": 0, "output_tokens": 0}


def test_objects_that_are_not_json_still_get_written(tmp_path):
    @dataclass
    class Hit:
        doc: str
        score: float

    t = trace.Trace(root=tmp_path)
    rec = t.step("retrieve", "search", output=[Hit("AAPL_2022", 0.9), {1, 2}])
    assert rec["output"][0] == {"doc": "AAPL_2022", "score": 0.9}
    assert isinstance(rec["output"][1], str)


def test_timed_records_duration_and_output(tmp_path):
    t = trace.Trace(root=tmp_path)
    with t.timed("tool", "run_sql", {"sql": "SELECT 1"}) as box:
        box["output"] = {"ok": True}
        box["usage"] = Usage(1, 2)
    (rec,) = trace.read_trace(t.path)
    assert rec["output"] == {"ok": True}
    assert rec["usage"] == {"input_tokens": 1, "output_tokens": 2}
    assert rec["ms"] >= 0


def test_timed_still_records_when_the_step_fails(tmp_path):
    t = trace.Trace(root=tmp_path)
    with pytest.raises(ZeroDivisionError):
        with t.timed("tool", "boom"):
            1 / 0
    assert trace.read_trace(t.path)[0]["name"] == "boom"


def test_read_by_run_id_under_runs_dir():
    t = trace.Trace(run_id="fixed-run")
    t.step("note", "a")
    assert trace.runs_dir() in t.path.parents
    assert [r["name"] for r in trace.read_trace("fixed-run")] == ["a"]


def test_run_ids_are_unique():
    assert len({trace.new_run_id() for _ in range(50)}) == 50
