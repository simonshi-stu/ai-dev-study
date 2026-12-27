"""下载 FinanceBench 的题目和年报 PDF（CC BY-NC 4.0，数据不进仓库）。

    python scripts/download_data.py            # 前 10 份年报
    python scripts/download_data.py --sample   # 固定的 50 题及所需的 40 份年报

已经存在的文件会跳过。不需要模型密钥。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / ".cache" / "financebench"
DATA = ROOT / "data"
PDFS = DATA / "pdfs"
SOURCE = "https://github.com/patronus-ai/financebench.git"
QUESTIONS = "financebench_open_source.jsonl"
DOCUMENTS = "financebench_document_information.jsonl"


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(DATASET), *args], check=check,
                          capture_output=True)


def _clone() -> None:
    if (DATASET / ".git").is_dir():
        return
    DATASET.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", SOURCE, str(DATASET)],
        check=True,
    )


def _read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _pick_documents(rows: list[dict], count: int) -> list[str]:
    """按题目出现的先后取前 count 份不重复的文档。"""
    names: list[str] = []
    for row in rows:
        name = row["doc_name"]
        if name not in names:
            names.append(name)
        if len(names) == count:
            break
    return names


def sample_rows(rows: list[dict]) -> list[dict]:
    """按冻结的题号顺序选题，缺题、重号时停止。"""
    fixture = ROOT / "fixtures/financebench_sample.json"
    ids = json.loads(fixture.read_text(encoding="utf-8"))["ids"]
    by_id = {row["financebench_id"]: row for row in rows}
    if len(set(ids)) != 50 or len(ids) != 50 or len(rows) != len(by_id) or set(ids) - by_id.keys():
        raise ValueError("FinanceBench 题库与固定 50 题不一致。")
    selected = [by_id[key] for key in ids]
    if any(not row["evidence"] for row in selected):
        raise ValueError("固定样本缺少证据。")
    return selected


def sample_pdf(name: str) -> Path:
    """复用已有文件，新增 PDF 单独存放，保持原实验可复现。"""
    existing = PDFS / f"{name}.pdf"
    if existing.is_file() and existing.stat().st_size:
        return existing
    return PDFS / "sample" / f"{name}.pdf"


def _fetch_pdf(name: str, *, sample: bool = False) -> Path:
    """取一份 PDF。已经存在且非空时直接返回。"""
    target = sample_pdf(name) if sample else PDFS / f"{name}.pdf"
    if target.is_file() and target.stat().st_size > 0:
        return target
    for candidate in (f"pdfs/{name}.pdf", f"pdfs/{name}"):
        result = _git("show", f"HEAD:{candidate}", check=False)
        if result.returncode == 0 and result.stdout:
            target.write_bytes(result.stdout)
            return target
    raise FileNotFoundError(f"仓库里找不到 {name} 的 PDF。")


def download_financebench(count: int, *, sample: bool = False) -> None:
    _clone()
    _git("sparse-checkout", "set", "data")

    rows = _read_jsonl(DATASET / "data" / QUESTIONS)
    if sample:
        selected = sample_rows(rows)
        names = sorted({item["doc_name"] for row in selected for item in row["evidence"]})
        (PDFS / "sample").mkdir(parents=True, exist_ok=True)
        for name in names:
            path = _fetch_pdf(name, sample=True)
            print(f"{name}: {path.stat().st_size} 字节 -> {path.relative_to(ROOT)}", flush=True)
        _write_jsonl(DATA / "financebench_sample_questions.jsonl", selected)
        print(f"FinanceBench 固定样本：{len(names)} 份文件，{len(selected)} 道题。")
        return
    names = _pick_documents(rows, count)
    DATA.mkdir(parents=True, exist_ok=True)
    PDFS.mkdir(parents=True, exist_ok=True)

    _write_jsonl(DATA / "financebench_questions.jsonl",
                 [row for row in rows if row["doc_name"] in set(names)])
    documents = _read_jsonl(DATASET / "data" / DOCUMENTS)
    _write_jsonl(DATA / "financebench_document_information.jsonl",
                 [row for row in documents if row["doc_name"] in set(names)])

    for name in names:
        path = _fetch_pdf(name)
        print(f"{name}: {path.stat().st_size} 字节 -> {path.relative_to(ROOT)}")

    questions = sum(1 for row in rows if row["doc_name"] in set(names))
    print(f"FinanceBench 完成：{len(names)} 份文档，{questions} 道题。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="下载 FinanceBench 题目和年报 PDF。")
    parser.add_argument("count", nargs="?", type=int, default=10, help="下载几份文档，默认 10。")
    parser.add_argument("--sample", action="store_true", help="只下载固定 50 题所需的文件。")
    args = parser.parse_args(argv)
    if args.count <= 0:
        print("份数要大于 0。", file=sys.stderr)
        return 2
    download_financebench(args.count, sample=args.sample)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
