"""判题：把学员代码和测试放进一个独立的 Python 进程里运行。

代码就在你自己的电脑上执行，没有安全隔离，所以只运行你自己写的或看过的代码。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBLEMS = ROOT / "practice"
SCRATCH = ROOT / ".tmp"
TIMEOUT = 10
MARK = "@@RESULT@@"

HARNESS = r'''
import contextlib, io, json, sys, traceback
MARK = "@@RESULT@@"
real = sys.stdout


def plain(v):
    """numpy 的数组和数字换成普通的列表和数字，方便比较和显示。"""
    if hasattr(v, "tolist"):
        return plain(v.tolist())
    if isinstance(v, (list, tuple)):
        return type(v)(plain(x) for x in v) if type(v) in (list, tuple) else [plain(x) for x in v]
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    return v


def same(a, b):
    num = (int, float)
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, num) and isinstance(b, num):
        return a == b if isinstance(a, int) and isinstance(b, int) else abs(a - b) <= 1e-4 * max(1, abs(b))
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(same, a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in b)
    return a == b


def short(v):
    s = repr(v)
    return s if len(s) <= 300 else s[:300] + "…"


def where(e):
    """只留学员代码里的那一行。"""
    line = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == "你的代码"]
    return f"{type(e).__name__}: {e}" + (f"（第 {line[-1]} 行）" if line else "")


def emit(kind, **data):
    real.write(MARK + json.dumps({"kind": kind, **data}, ensure_ascii=False) + "\n")
    real.flush()


def check(name, fn, want, judge):
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            got = plain(fn())
        ok, shown = judge(got)
    except Exception as e:
        ok, shown = judge(e)
    emit("case", name=name, ok=bool(ok), got=shown, want=want, out=out.getvalue()[:2000])


def case(name, fn, want):
    want = plain(want)
    check(name, fn, short(want), lambda got: (False, where(got)) if isinstance(got, Exception) else (same(got, want), short(got)))


def raises(name, error, fn):
    check(name, fn, f"抛出 {error.__name__}", lambda got: (isinstance(got, error), where(got) if isinstance(got, Exception) else short(got)))


job = json.load(sys.stdin)
space = {"__name__": "answer", "case": case, "raises": raises}
try:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(job["code"], "你的代码", "exec"), space)
    if out.getvalue():
        emit("print", text=out.getvalue()[:2000])
except SyntaxError as e:
    emit("error", text=f"{type(e).__name__}: {e.msg}（第 {e.lineno} 行）")
    sys.exit()
except Exception as e:
    emit("error", text=where(e))
    sys.exit()
space.update(case=case, raises=raises)
try:
    exec(compile(job["tests"], "测试", "exec"), space)
except Exception as e:
    emit("error", text=where(e))
    sys.exit()
emit("done")
'''


def load(problem_id: str) -> dict:
    """读一道题。编号只能是小写字母、数字和短横线，避免读到别的文件。"""
    path = PROBLEMS / f"{problem_id}.md"
    if not re.fullmatch(r"[a-z0-9-]+", problem_id) or not path.is_file():
        raise KeyError(problem_id)
    return parse(path.read_text(encoding="utf-8"))


def parse(text: str) -> dict:
    head, body = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S).groups()
    item = dict(line.split(": ", 1) for line in head.splitlines())
    parts = re.split(r"^## (提示|起始代码|测试|参考答案)\n", body, flags=re.M)
    item["题目"] = parts[0].strip()
    for name, value in zip(parts[1::2], parts[2::2]):
        code = re.fullmatch(r"```python\n(.*?)\n?```", value.strip(), re.S)
        item[name] = code.group(1) if code else value.strip()
    return item


def run(problem_id: str, code: str) -> dict:
    tests = load(problem_id)["测试"]
    SCRATCH.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not re.search("KEY|TOKEN|SECRET|PASSWORD", k, re.I)}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", TEMP=str(SCRATCH), TMP=str(SCRATCH))
    with tempfile.TemporaryDirectory(dir=SCRATCH, ignore_cleanup_errors=True) as box:
        env.update(TEMP=box, TMP=box)
        try:
            p = subprocess.run([sys.executable, "-X", "utf8", "-c", HARNESS], input=json.dumps({"code": code, "tests": tests}),
                               capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=box, env=env, timeout=TIMEOUT)
            stdout, stderr, slow = p.stdout, p.stderr, False
        except subprocess.TimeoutExpired as e:
            stdout, stderr, slow = (e.stdout or b"").decode("utf-8", "replace"), "", True
    rows = [json.loads(line[len(MARK):]) for line in stdout.splitlines() if line.startswith(MARK)]
    cases = [r for r in rows if r["kind"] == "case"]
    error = next((r["text"] for r in rows if r["kind"] == "error"), "")
    if slow:
        error = f"运行超过 {TIMEOUT} 秒，已经停下。检查循环有没有结束条件。"
    elif not error and not any(r["kind"] == "done" for r in rows):
        error = "程序中途退出。" + stderr[-500:]
    if "No module named 'numpy'" in error:
        error = "这道题要用 numpy。先在终端运行：py -m pip install numpy"
    return {"ok": not error and bool(cases) and all(c["ok"] for c in cases), "error": error, "cases": cases,
            "print": "".join(r["text"] for r in rows if r["kind"] == "print")}
