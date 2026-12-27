"""事务性 outbox 的投递端。

业务事务只负责把事件写进 outbox_events；这里负责把事件送给下游（通知、仓库、积分……）。
保证的是"至少投递一次"：
- 多个投递进程同时跑，用租约领取，同一时刻一条事件只有一个进程在送；
- 进程送到一半崩溃，租约过期后别的进程接手，所以下游可能收到重复事件；
- 下游按 event_id 去重（见 InboxConsumer），合起来才是"效果上只处理一次"；
- 下游一直失败就指数退避重试，超过次数进入 DEAD，等人工处理，不会无限重试拖垮系统。
"""
import argparse
import json
import random
import sqlite3
import time
from uuid import uuid4

from .db import Database

LEASE_SECONDS = 30
MAX_ATTEMPTS = 6
BASE_BACKOFF_SECONDS = 2
MAX_BACKOFF_SECONDS = 300


def now_epoch():
    return int(time.time())


def backoff_seconds(attempts, rng=random):
    """第 n 次失败后等待 base*2^(n-1)，封顶，再乘 0.5～1 的随机系数，避免所有失败事件同时重试。"""
    ceiling = min(MAX_BACKOFF_SECONDS, BASE_BACKOFF_SECONDS * 2 ** max(0, attempts - 1))
    return max(1, int(ceiling * rng.uniform(0.5, 1.0)))


def claim(db, worker, limit, now=None):
    """领取一批到期事件。lease_owner 是本次领取的唯一令牌，后面写结果时要核对。"""
    now = now_epoch() if now is None else now
    token = f"{worker}:{uuid4().hex}"
    with db.transaction() as c:
        c.execute(
            "UPDATE outbox_events SET lease_owner=?,lease_until=? WHERE id IN ("
            " SELECT id FROM outbox_events WHERE status='PENDING' AND next_attempt_at<=? AND lease_until<=?"
            " ORDER BY next_attempt_at,id LIMIT ?)",
            (token, now + LEASE_SECONDS, now, now, limit))
        rows = [dict(r) for r in c.execute(
            "SELECT id,event_id,event_type,aggregate_id,payload_json,attempts FROM outbox_events "
            "WHERE lease_owner=? AND status='PENDING' ORDER BY id", (token,))]
    return token, rows


def _settle(db, token, event_id, delivered, error=None, now=None):
    """只有租约仍属于自己才写结果。租约被别人接手后，迟到的旧进程不能覆盖新状态。"""
    now = now_epoch() if now is None else now
    with db.transaction() as c:
        row = c.execute("SELECT attempts FROM outbox_events WHERE event_id=? AND lease_owner=? AND status='PENDING'",
                        (event_id, token)).fetchone()
        if row is None:
            return "LOST_LEASE"
        if delivered:
            c.execute("UPDATE outbox_events SET status='DELIVERED',attempts=attempts+1,lease_owner=NULL,lease_until=0,"
                      "last_error=NULL,delivered_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE event_id=?", (event_id,))
            return "DELIVERED"
        attempts = row["attempts"] + 1
        if attempts >= MAX_ATTEMPTS:
            c.execute("UPDATE outbox_events SET status='DEAD',attempts=?,lease_owner=NULL,lease_until=0,last_error=? "
                      "WHERE event_id=?", (attempts, error[:200], event_id))
            return "DEAD"
        c.execute("UPDATE outbox_events SET attempts=?,next_attempt_at=?,lease_owner=NULL,lease_until=0,last_error=? "
                  "WHERE event_id=?", (attempts, now + backoff_seconds(attempts), error[:200], event_id))
        return "RETRY"


def dispatch(db, sink, worker="worker", limit=50, now=None):
    """领取一批并逐条投递。sink(event) 抛异常即视为失败。"""
    token, rows = claim(db, worker, limit, now)
    result = {"claimed": len(rows), "delivered": 0, "retried": 0, "dead": 0}
    for row in rows:
        event = {"event_id": row["event_id"], "event_type": row["event_type"],
                 "aggregate_id": row["aggregate_id"], "payload": json.loads(row["payload_json"])}
        try:
            sink(event)
        except Exception as exc:  # 下游任何失败都只影响这一条
            outcome = _settle(db, token, row["event_id"], False, type(exc).__name__ + ": " + str(exc), now)
        else:
            outcome = _settle(db, token, row["event_id"], True, now=now)
        key = {"DELIVERED": "delivered", "RETRY": "retried", "DEAD": "dead"}.get(outcome)
        if key:
            result[key] += 1
    return result


def stats(db):
    with db.connection() as c:
        counts = dict(c.execute("SELECT status,COUNT(*) FROM outbox_events GROUP BY status").fetchall())
    return {"pending": counts.get("PENDING", 0), "delivered": counts.get("DELIVERED", 0), "dead": counts.get("DEAD", 0)}


def requeue_dead(db, event_id):
    """人工修好下游后，把一条 DEAD 事件放回队列。"""
    with db.transaction() as c:
        changed = c.execute("UPDATE outbox_events SET status='PENDING',attempts=0,next_attempt_at=0,last_error=NULL "
                            "WHERE event_id=? AND status='DEAD'", (event_id,)).rowcount
    return changed == 1


class InboxConsumer:
    """下游服务的示例：用自己的库记录处理过的 event_id，重复事件直接跳过。

    "记录 event_id" 和 "执行业务效果" 在同一个事务里，所以处理到一半崩溃也不会只做一半。
    """

    def __init__(self, path):
        self.db = Database(path)
        with self.db.connection() as c:
            c.execute("CREATE TABLE IF NOT EXISTS processed_events(event_id TEXT PRIMARY KEY, event_type TEXT NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS effects(id INTEGER PRIMARY KEY, event_id TEXT NOT NULL, aggregate_id TEXT NOT NULL)")
        self.duplicates = 0

    def __call__(self, event):
        with self.db.transaction() as c:
            try:
                c.execute("INSERT INTO processed_events VALUES(?,?)", (event["event_id"], event["event_type"]))
            except sqlite3.IntegrityError:
                self.duplicates += 1
                return
            c.execute("INSERT INTO effects(event_id,aggregate_id) VALUES(?,?)", (event["event_id"], event["aggregate_id"]))

    def effect_count(self):
        with self.db.connection() as c:
            return c.execute("SELECT COUNT(*) FROM effects").fetchone()[0]


def main(argv=None):
    parser = argparse.ArgumentParser(description="投递 outbox 事件到本地示例下游（JSON Lines 文件）")
    parser.add_argument("--database", required=True)
    parser.add_argument("--inbox", required=True, help="示例下游自己的 SQLite 文件")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args(argv)
    result = dispatch(Database(args.database), InboxConsumer(args.inbox), worker="cli", limit=args.limit)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
