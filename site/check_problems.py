"""检查题库：参考答案要全部通过，起始代码不能通过。"""
from concurrent.futures import ThreadPoolExecutor

import runner

ids = sorted(p.stem for p in runner.PROBLEMS.glob("*.md") if p.stem != "README")


def check(i):
    item = runner.load(i)
    good, start = runner.run(i, item["参考答案"]), runner.run(i, item["起始代码"])
    bad = [f"{c['name']}: 得到 {c['got']}，应为 {c['want']}" for c in good["cases"] if not c["ok"]]
    return i, good["ok"] and not start["ok"], bad or good["error"] or ("起始代码也通过了" if start["ok"] else "")


with ThreadPoolExecutor(4) as pool:
    results = list(pool.map(check, ids))
for i, ok, why in results:
    if not ok:
        print("✗", i, why)
print(f"{sum(ok for _, ok, _ in results)}/{len(results)} 道题没问题")
raise SystemExit(not all(ok for _, ok, _ in results))
