"""下载 BIRD Mini-Dev 的题目和 SQLite 数据库（CC BY-SA 4.0，数据不进仓库）。

    python scripts/download_data.py

压缩包约 801 MB，支持断点续传；已经存在的文件会跳过。不需要模型密钥。
"""

from __future__ import annotations

import shutil
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
BIRD_REPO = "birdsql/bird_mini_dev"
BIRD_QUESTIONS = "data/mini_dev_sqlite.jsonl"
BIRD_ZIP = "https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip"
BIRD_REQUIRED_BYTES = 3 * 1024 ** 3


def _download_bird_questions(target: Path) -> None:
    from huggingface_hub import hf_hub_download

    target.parent.mkdir(parents=True, exist_ok=True)
    downloaded = hf_hub_download(
        repo_id=BIRD_REPO,
        filename=BIRD_QUESTIONS,
        repo_type="dataset",
        local_dir=target.parent,
    )
    source = Path(downloaded)
    if source.resolve() != target.resolve():
        shutil.copy2(source, target)


def _require_free_space(path: Path, needed: int) -> None:
    free = shutil.disk_usage(path).free
    if free < needed:
        raise RuntimeError(
            f"磁盘剩余 {free / 1024 ** 3:.1f} GiB，至少需要 {needed / 1024 ** 3:.1f} GiB。"
        )


def _download_bird_archive(archive: Path) -> None:
    if archive.is_file() and zipfile.is_zipfile(archive):
        return
    part = archive.with_suffix(archive.suffix + ".part")
    existing = part.stat().st_size if part.is_file() else 0
    headers = {"Range": f"bytes={existing}-"} if existing else {}
    request = urllib.request.Request(BIRD_ZIP, headers=headers)
    try:
        response = urllib.request.urlopen(request)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and part.is_file() and zipfile.is_zipfile(part):
            part.replace(archive)
            return
        raise
    with response:
        resume = bool(existing and response.status == 206)
        mode = "ab" if resume else "wb"
        if existing and not resume:
            print("服务器不支持断点续传，重新下载压缩包。")
        with part.open(mode) as output:
            shutil.copyfileobj(response, output)
    if not zipfile.is_zipfile(part):
        raise RuntimeError(f"下载不完整，已保留 {part}，下次会继续下载。")
    part.replace(archive)


def _download_bird_databases(target_dir: Path) -> None:
    cache = ROOT / ".cache" / "bird"
    cache.mkdir(parents=True, exist_ok=True)
    print("BIRD 压缩包约 801 MB，下载和解压共需约 3 GiB 可用空间。")
    _require_free_space(cache, BIRD_REQUIRED_BYTES)
    archive = cache / "minidev.zip"
    _download_bird_archive(archive)
    if not zipfile.is_zipfile(archive):
        raise RuntimeError(f"{archive} 不是完整的 ZIP 文件，请删除后重试。")
    target_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        unpacked = sum(member.file_size for member in bundle.infolist()
                       if member.filename.endswith(".sqlite"))
        _require_free_space(cache, unpacked + 100 * 1024 ** 2)
        for member in bundle.infolist():
            if not member.filename.endswith(".sqlite"):
                continue
            db_id = Path(member.filename).parent.name
            target = target_dir / db_id / f"{db_id}.sqlite"
            if target.is_file() and target.stat().st_size > 0:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
            print(f"{db_id}: {target.stat().st_size} 字节 -> {target.relative_to(ROOT)}")


def download_bird() -> None:
    bird_dir = DATA / "bird"
    _download_bird_questions(bird_dir / "mini_dev_sqlite.jsonl")
    _download_bird_databases(bird_dir / "dev_databases")
    print("BIRD Mini-Dev 完成。")


if __name__ == "__main__":
    download_bird()
