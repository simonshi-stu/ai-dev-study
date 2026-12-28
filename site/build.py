"""读一遍笔记、知识卡、项目和编程题，生成网站目录 site/catalog.js 和搜索数据 site/search.js。

想加内容，改下面的 TRACKS。每一章写明从哪个文件来、怎么切成一课一课：
  whole("路径")            整个文件是一课
  split("路径", 3)         每个三级标题是一课；没有三级标题的二级标题自己成一课
  qa("路径", 3)            同上，但先藏起答案，让人先自己想
  project("路径", 说明)     项目说明
"""
import hashlib
import html
import json
import re
import sys
from pathlib import Path

import runner

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent


def whole(*paths):
    return [("read", p, 0) for p in paths]


def split(path, level):
    return [("read", path, level)]


def qa(path, level, group=None):
    return [("qa", path, level, group)]


def project(*paths):
    return [("project", p, 0) for p in paths]


L = "backend/commerce-ledger/docs/"
TRACKS = [
    dict(id="number-systems", group="打底子", name="底层进位制", desc="补码、溢出，1000 位的整数怎么加减乘。", chapters=[
        ("整数怎么存、怎么算", whole("number-systems/01-整数在电脑里怎么存.md", "number-systems/02-大整数加减乘.md", "number-systems/03-divmod.md")),
    ]),
    dict(id="ml", group="打底子", name="机器学习", desc="常用模型、指标、统计和线性代数，都有图和手算。", chapters=[
        ("监督学习", split("ml/notes/01-监督学习.md", 3)),
        ("评估指标", split("ml/notes/02-评估指标.md", 3)),
        ("聚类和降维", split("ml/notes/03-聚类和降维.md", 3)),
        ("统计、线性代数和信息论", split("ml/notes/04-统计-线性代数和信息论.md", 3)),
        ("专题", whole("ml/notes/09-L1和L2为什么不同.md", "ml/notes/11-怎么选方法和验证.md", "ml/notes/13-可逆-对称-正交矩阵.md")),
        ("手写代码：逐行讲解", split("ml/notes/07-手写代码.md", 3)),
        ("面试问答", qa("ml/notes/08-面试问答.md", 3, "第五组")),
    ]),
    dict(id="llm", group="打底子", name="深度学习与大模型", desc="神经网络、Transformer、训练和部署。", chapters=[
        ("神经网络", split("ml/notes/05-神经网络.md", 3)),
        ("Transformer 和大模型", split("ml/notes/06-Transformer和大模型.md", 3)),
        ("专题", whole("ml/notes/12-注意力手算-QKV和形状.md", "ml/notes/10-优化器-RMSprop-Adagrad-Adam.md")),
        ("面试问答：大模型", qa("ml/notes/08-面试问答.md", 3, "第三组")),
        ("面试问答：训练、推理和部署", qa("ml/notes/08-面试问答.md", 3, "第四组")),
    ]),
    dict(id="rag", group="做 AI 应用", name="RAG", desc="切块、检索、重排、评测，最后看一个年报问答项目。", chapters=[
        ("RAG 怎么工作", split("rag/notes/01-RAG怎么工作.md", 3)),
        ("面试问答", qa("rag/notes/02-面试问答.md", 3)),
        ("能运行的项目", project("rag/annual-report-rag/README.md")),
    ]),
    dict(id="agent", group="做 AI 应用", name="Agent", desc="循环、工具、MCP、记忆和评测，配四个项目。", chapters=[
        ("Agent 怎么工作", split("agent/notes/01-Agent怎么工作.md", 3)),
        ("什么算 Agent，怎么学", whole("agent/notes/03-什么算Agent和学习路线.md")),
        ("面试问答", qa("agent/notes/02-面试问答.md", 3)),
        ("能运行的项目", project("agent/text-to-sql-agent/README.md", "agent/order-ops-agent/README.md", "agent/agent-evolution/README.md", "agent/grounded-support-agent/README.md")),
    ]),
    dict(id="safety", group="做 AI 应用", name="数据安全和预防", desc="防止数据泄露、分数虚高、死锁和误操作。", chapters=[
        ("四个预防办法", whole("safety/01-用Agent时怎么防止数据泄露.md", "safety/02-怎么划分数据集.md", "safety/03-数据库死锁.md", "safety/04-Agent怎么安全访问老数据库.md")),
    ]),
    dict(id="backend", group="做后端", name="后端与数据库", desc="接口、事务、幂等、网络和手写题，配三个项目。", chapters=[
        ("下单和订房的六个问题", split("backend/notes/01-下单和订房的六个问题.md", 2)),
        ("服务器和接口", whole("backend/notes/02-RESTful和服务器怎么运行代码.md")),
        ("手写题：讲解", split("backend/notes/04-四道手写题.md", 2)),
        ("笔试输入", whole("backend/notes/05-笔试怎么读复杂输入.md")),
        ("面试问答：计算机基础", qa("backend/notes/03-计算机基础问答.md", 3)),
        ("项目：商品、库存与订单后端", project("backend/commerce-ledger/README.md", L + "03-learning.md", L + "02-design.md", L + "06-code-walkthrough.md", L + "10-order-code-map.md", L + "08-reconciliation-learning.md", L + "13-reservation-stage.md", L + "11-migrations-and-local-running.md", L + "13-backup-and-recovery.md", L + "18-ledger-semantics.md", L + "20-recovery-schema-contract.md", L + "21-real-world-scenarios.md", L + "15-interview-guide.md")),
        ("项目：酒店分房", project("backend/hotel-reservation-lab/README.md", "backend/hotel-reservation-lab/docs/REAL-WORLD-OPERATIONS.md", "backend/hotel-reservation-lab/docs/POLICY-REPLAY.md")),
        ("项目：数据库学习实验室", project("backend/database-learning-lab/README.md", "backend/database-learning-lab/COURSE.md")),
    ]),
    dict(id="data-lake", group="做后端", name="数据湖", desc="分层、去重、迟到数据、发布和退回。", chapters=[
        ("数据湖怎么工作", split("data-lake/notes/01-数据湖怎么工作.md", 3)),
        ("能运行的项目", project("data-lake/order-refund-lakehouse/README.md", "data-lake/order-refund-lakehouse/docs/RUNBOOK.md")),
    ]),
    dict(id="cards", group="备考", name="AI 机考知识卡", desc="140 张卡，按考点分类，每张都有自测。", chapters="cards"),
]
CARD_ORDER = ["dl-basics", "architectures", "llm-engineering", "optimization", "classic-ml", "evaluation", "linear-algebra", "probability", "numerical"]


def short_id(*parts):
    """编号由文件和标题算出来，前面插入新内容时，旧的学习进度不会错位。"""
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:8]


def headings(lines):
    fence = False
    for n, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"(#{1,3}) +(.+?)\s*$", line)
        if m:
            yield n, len(m[1]), m[2]


def clean(title):
    title = re.sub(r"[`*]", "", title)
    title = re.sub(r"^(题 \d+：|\d+ *[·.、：]? +|\d+：)", "", title)
    return re.sub(r"。$", "", title).strip()


def plain(text):
    text = re.sub(r"!\[[^]]*\]\([^)]*\)|<[^>]+>", " ", text)
    text = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"[\s#*`|>-]+", " ", text).strip()


def lessons(spec):
    """把一个文件切成课。start、end 是行号，网页按行号取内容。"""
    kind, path, level = spec[:3]
    group = spec[3] if len(spec) > 3 else None
    lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
    heads = list(headings(lines))
    if not level:
        title = next((t for _, lv, t in heads if lv == 1), Path(path).stem)
        return [dict(id=short_id(path), title=clean(title), type=kind, src=path, start=0, end=len(lines), skip=[n for n, lv, _ in heads if lv == 1][:1])]
    marks, section = [], None
    for i, (n, lv, title) in enumerate(heads):
        if lv < level:
            section = title if lv == 2 else section
            following = heads[i + 1][1] if i + 1 < len(heads) else 0
            if lv == 1 or following == level:
                continue                      # 只是一组的名字，不单独成课
        if lv <= level:
            marks.append((n, title, section))
    drop = {n for n, lv, _ in heads if lv < level}
    out, begin = [], 0
    for i, (n, title, section) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(lines)
        while end > n and i + 1 < len(marks) and any(k in drop for k in range(n + 1, end)):
            end = min(k for k in drop if n < k)   # 下一组的名字和开场白归下一课
        if group is None or (section or "").startswith(group):
            skip = [k for k in range(begin, end) if k in drop or k == n]
            out.append(dict(id=short_id(path, title), title=clean(title), type=kind, src=path, start=begin, end=end, skip=skip))
        begin = end
    return out


def cards():
    base = ROOT / "exam-notes/q1"
    names = {i: re.search(r"<h1[^>]*>\s*([^<]+)", (base / f"category/{i}.html").read_text(encoding="utf-8"))[1].strip() for i in CARD_ORDER}
    seen = set()
    for cat in CARD_ORDER:
        page = (base / f"category/{cat}.html").read_text(encoding="utf-8")
        items = []
        for slug, title in re.findall(r'<li class="tile" data-card="([^"]+)">.*?<b>(.*?)</b>', page, re.S):
            if slug not in seen and (base / f"cards/{slug}.html").is_file():
                seen.add(slug)
                items.append(dict(id="card-" + slug, title=html.unescape(re.sub(r"<[^>]+>", "", title)).strip(), type="card", src=f"exam-notes/q1/cards/{slug}.html"))
        yield dict(name=names[cat], items=items)
    missing = {p.stem for p in (base / "cards").glob("*.html")} - seen - {"index"}
    if missing:
        raise SystemExit(f"这些知识卡没有分类：{sorted(missing)}")


def build():
    tracks, search, by_track, by_file = [], {}, {}, {}
    for t in TRACKS:
        if t["chapters"] == "cards":
            chapters = list(cards())
        else:
            chapters = [dict(name=name, items=[x for s in specs for x in lessons(s)]) for name, specs in t["chapters"]]
        for c in chapters:
            for x in c["items"]:
                by_file.setdefault(x["src"], []).append(x)
                if x["type"] != "card":
                    lines = (ROOT / x["src"]).read_text(encoding="utf-8").splitlines()
                    search[x["id"]] = plain("\n".join(lines[x["start"]:x["end"]]))
        tracks.append({**t, "chapters": chapters})
        by_track[t["id"]] = tracks[-1]

    index = re.search(r"window\.SEARCH_INDEX=(\[.*\]);?\s*$", (ROOT / "exam-notes/assets/search-index.js").read_text(encoding="utf-8"), re.S)
    for row in json.loads(index[1]):
        slug = re.fullmatch(r"q1/cards/(.+)\.html", row["u"])
        if slug:
            search["card-" + slug[1]] = f"{row['g']} {row['x']}"

    order = {"简单": 0, "中等": 1, "困难": 2}
    problems = []
    for path in sorted(runner.PROBLEMS.glob("*.md")):
        if path.stem == "README":
            continue
        p = runner.load(path.stem)
        src, _, key = p["read"].partition("#")
        found = [x for x in by_file.get(src, []) if key.lower() in x["title"].lower()]
        if not found:
            raise SystemExit(f"{path.name}：找不到讲解 {p['read']}")
        item = dict(id="p-" + path.stem, title=p["title"], type="code", level=p["level"], src=f"practice/{path.name}", read=found[0]["id"], track=p["track"])
        found[0].setdefault("practice", []).append(item["id"])
        problems.append(item)
        search[item["id"]] = plain(p["题目"])
    for t in tracks:
        mine = sorted((p for p in problems if p["track"] == t["id"]), key=lambda p: order[p["level"]])
        if mine:
            t["chapters"].append(dict(name="编程题", items=mine))

    ids = [x["id"] for t in tracks for c in t["chapters"] for x in c["items"]]
    twice = {i for i in ids if ids.count(i) > 1}
    if twice:
        raise SystemExit(f"编号重复：{twice}")
    dump = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return {"catalog.js": f"window.CATALOG={dump(tracks)};\n", "search.js": f"window.SEARCH={dump(search)};\n"}


def write():
    """有变化才写文件，返回变了哪些。"""
    changed = []
    for name, text in build().items():
        path = OUT / name
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8", newline="\n")
            changed.append(name)
    return changed


if __name__ == "__main__":
    if "--check" in sys.argv:
        old = [n for n, text in build().items() if (OUT / n).read_text(encoding="utf-8") != text]
        raise SystemExit(f"目录不是最新的，请运行 python site/build.py：{old}" if old else 0)
    changed = write()
    print("更新了 " + "、".join(changed) if changed else "目录已经是最新的")
