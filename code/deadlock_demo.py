"""两个事务加锁顺序相反，造成死锁；再改成固定顺序，死锁消失。

只在练习用的 PostgreSQL 里运行，它会新建并删除 deadlock_demo 表。
    pip install "psycopg[binary]"
    设置环境变量 DEMO_DSN，例如 host=127.0.0.1 user=postgres dbname=test
    python deadlock_demo.py

练习：先删掉 sorted 那一行，猜结果；再自己重写重试部分。
"""
import os
import random
import threading
import time

import psycopg

DSN = os.environ["DEMO_DSN"]

def transfer(name, first, second, fix=False):
    if fix: first, second = sorted((first, second))
    for attempt in range(1, 4):
        try:
            with psycopg.connect(DSN, application_name=name) as c:
                c.execute("UPDATE deadlock_demo SET qty = qty - 1 WHERE id = %s", (first,))
                print(f"{name} 锁住 {first}，想要 {second}")
                time.sleep(1)
                c.execute("UPDATE deadlock_demo SET qty = qty + 1 WHERE id = %s", (second,))
            print(f"{name} 第 {attempt} 次成功"); return
        except psycopg.errors.DeadlockDetected as e:
            print(f"{name} 死锁，被数据库取消：{e.sqlstate}")
            time.sleep(random.uniform(0.1, 0.5) * attempt)

def watch():
    time.sleep(1.4)
    with psycopg.connect(DSN) as c:
        for r in c.execute("""SELECT w.application_name, b.application_name, w.query
            FROM pg_stat_activity w
            CROSS JOIN LATERAL unnest(pg_blocking_pids(w.pid)) AS p(pid)
            JOIN pg_stat_activity b ON b.pid = p.pid"""):
            print(f"[监控] {r[0]} 正在等 {r[1]}：{r[2][:28]}")

with psycopg.connect(DSN) as c:
    c.execute("DROP TABLE IF EXISTS deadlock_demo")
    c.execute("CREATE TABLE deadlock_demo(id int PRIMARY KEY, qty int)")
    c.execute("INSERT INTO deadlock_demo VALUES (1, 100), (2, 100)")
for fix in (False, True):
    print("--- 按固定顺序加锁" if fix else "--- 顺序相反")
    ts = [threading.Thread(target=transfer, args=a) for a in (("A", 1, 2, fix), ("B", 2, 1, fix))] + [threading.Thread(target=watch)]
    [t.start() for t in ts]; [t.join() for t in ts]
with psycopg.connect(DSN) as c:
    c.execute("DROP TABLE deadlock_demo")
