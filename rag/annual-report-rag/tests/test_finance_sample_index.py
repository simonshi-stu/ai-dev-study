"""固定样本只读取指定证据，保留文档名、季度年份和完整公司名。"""

import json
from pathlib import Path

import pytest

from finrag.types import Page
from scripts import download_data, real_data


def test_select_and_index_only_sample(tmp_path, monkeypatch):
    fixture = Path(__file__).resolve().parents[1].joinpath("fixtures/financebench_sample.json")
    ids = json.loads(fixture.read_text(encoding="utf-8"))["ids"]
    names = ["NOVA_2023Q2_10Q", "NORTH_WIND_2022_10K"]
    rows = [{"financebench_id": key, "evidence": [
        {"doc_name": names[i % 2], "evidence_page_num": 7}]} for i, key in enumerate(ids)]
    with pytest.raises(ValueError):
        download_data.sample_rows(rows[:-1])
    with pytest.raises(ValueError):
        download_data.sample_rows(rows + [rows[0]])
    rows.append({"financebench_id": "other", "evidence": [{"doc_name": "OTHER_2022_10K"}]})
    selected = download_data.sample_rows(rows[::-1])
    assert [r["financebench_id"] for r in selected] == ids
    questions = tmp_path / "sample.jsonl"
    download_data._write_jsonl(questions, selected)
    monkeypatch.setattr(real_data, "SAMPLE_QUESTIONS", questions)
    monkeypatch.setattr(download_data, "PDFS", tmp_path)
    monkeypatch.setattr(real_data.index_module, "INDEX_DIR", tmp_path)
    (tmp_path / f"{names[0]}.pdf").write_bytes(b"pilot")
    (tmp_path / "sample").mkdir()
    with pytest.raises(FileNotFoundError):
        real_data.load_index(sample=True)
    (tmp_path / "sample" / f"{names[1]}.pdf").write_bytes(b"extra")
    (tmp_path / "OTHER_2022_10K.pdf").write_bytes(b"ignored")

    monkeypatch.setattr(real_data.parse_module, "parse_pdf", lambda p: [Page(p.name, 7, "text")])
    monkeypatch.setattr(real_data.chunk_module, "split_tokens", lambda text, *args: [text])
    monkeypatch.setattr(real_data.index_module.embed, "embed", lambda texts: [[1.0] for _ in texts])
    result = real_data.load_index(sample=True)
    assert real_data.load_index(sample=True) == result
    assert sorted((c.company, c.year) for c in result.chunks) == [("NORTH_WIND", 2022), ("NOVA", 2023)]
    assert {c.id for c in result.chunks} == {f"{name}.pdf-p7-c0" for name in names}
    _, gold = real_data.evaluation_set(sample=True)
    assert len(gold) == 50
    assert all((c.doc, c.page) in set.union(*gold) for c in result.chunks)
    assert real_data.gold_company_year(gold[0]) == ("NOVA", 2023)
    assert not (tmp_path / "financebench.json").exists()
