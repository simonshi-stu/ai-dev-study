"""从 data/pdfs 建立年报索引，写到 data/index/。

    python scripts/build_index.py            # 已下载的全部年报
    python scripts/build_index.py --sample   # 评测用的固定 50 题对应的 40 份年报

只解析 PDF、切块和算向量，不需要密钥。第一次运行会下载向量模型。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from finrag import index as index_module  # noqa: E402
from scripts import real_data  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="建立年报索引。")
    parser.add_argument("--sample", action="store_true", help="只建固定 50 题的索引。")
    args = parser.parse_args()
    index = real_data.load_index(rebuild=True, sample=args.sample)
    path = index_module.index_path(real_data.SAMPLE_INDEX if args.sample else real_data.INDEX_NAME)
    print(f"索引已写入 {path}：{len({chunk.doc for chunk in index.chunks})} 份文档，{len(index.chunks)} 个文本块。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
