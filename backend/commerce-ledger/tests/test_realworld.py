"""v4 真实业务场景：限购、支付回调、部分退款、outbox、限流。"""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import outbox, payments, service
from app.main import create_app
from app.ratelimit import TokenBucketLimiter

KEY = "synthetic-manager-key"
SECRET = "synthetic-webhook-secret"


@pytest.fixture
def env(tmp_path, monkeypatch):
    clock = [1_800_000_000]
    monkeypatch.setattr(payments, "now_epoch", lambda: clock[0])
    provider = payments.FakeProvider()
    app = create_app(tmp_path / "v4.db", KEY, webhook_secret=SECRET, provider=provider,
                     outbox_sink=outbox.InboxConsumer(tmp_path / "inbox.db"))
    with TestClient(app, headers={"X-API-Key": KEY}) as client:
        yield client, app.state.db, provider, clock


def make_product(c, sku="FLASH-001", stock=10, price=1000, limit=None):
    pid = c.post("/products", json={"sku": sku, "name": "合成商品", "price_cents": price}).json()["id"]
    assert c.post(f"/products/{pid}/stock-adjustments", json={
        "delta": stock, "request_key": f"stock-{sku}", "reason": "合成入库"}).status_code == 201
    if limit is not None:
        assert c.put(f"/products/{pid}/purchase-limit", json={"per_customer_limit": limit}).status_code == 200
    return pid


def buy(c, pid, key, quantity=1, customer=None):
    body = {"request_key": key, "items": [{"product_id": pid, "quantity": quantity}]}
    if customer:
        body["customer_id"] = customer
    return c.post("/orders", json=body)


def webhook(c, clock, event, secret=SECRET, timestamp=None):
    body = json.dumps(event).encode()
    timestamp = clock[0] if timestamp is None else timestamp
    return c.post("/payments/webhook", content=body, headers={
        "Content-Type": "application/json", "X-Webhook-Timestamp": str(timestamp),
        "X-Webhook-Signature": payments.sign(secret, timestamp, body)})


def captured(oid, amount, event_id=None):
    return {"event_id": event_id or f"evt-cap-{oid[:12]}", "order_id": oid, "type": "PAYMENT_CAPTURED",
            "amount_cents": amount}


def paid_order(c, clock, pid, key, quantity=1, price=1000):
    oid = buy(c, pid, key, quantity).json()["id"]
    assert webhook(c, clock, captured(oid, price * quantity)).json()["outcome"] == "CAPTURED"
    return oid


def refund(c, oid, key, amount, items=(), reason="合成退款"):
    return c.post(f"/orders/{oid}/refunds", json={"request_key": key, "amount_cents": amount, "reason": reason,
                                                   "items": list(items)})


def healthy(c):
    report = c.get("/integrity").json()
    assert report["healthy"], report
    return report


# ---------------------------------------------------------------- 限购

def test_flash_sale_limit_holds_under_concurrency(env):
    c, db, _, _ = env
    pid = make_product(c, stock=100, limit=2)
    barrier = threading.Barrier(30)

    def attempt(i):
        barrier.wait(timeout=10)
        return buy(c, pid, f"same-buyer-{i:03}", customer="cust-001").status_code

    with ThreadPoolExecutor(30) as pool:
        codes = list(pool.map(attempt, range(30)))
    assert codes.count(201) == 2 and codes.count(409) == 28
    assert c.get(f"/products/{pid}").json()["available"] == 98
    assert buy(c, pid, "other-buyer-01", customer="cust-002").status_code == 201
    healthy(c)


def test_limit_rejects_whole_order_and_cancel_returns_quota(env):
    c, _, _, _ = env
    limited = make_product(c, "LIMITED-01", limit=2)
    normal = make_product(c, "NORMAL-01")
    body = {"request_key": "mixed-order-01", "customer_id": "cust-010",
            "items": [{"product_id": normal, "quantity": 1}, {"product_id": limited, "quantity": 3}]}
    response = c.post("/orders", json=body)
    assert response.json()["error"]["code"] == "PURCHASE_LIMIT_EXCEEDED"
    assert c.get(f"/products/{normal}").json()["available"] == 10  # 整单回滚
    first = buy(c, limited, "limit-first-01", 2, "cust-010").json()["id"]
    assert buy(c, limited, "limit-second-1", 1, "cust-010").status_code == 409
    assert c.post(f"/orders/{first}/cancel").status_code == 200
    assert buy(c, limited, "limit-third-01", 2, "cust-010").status_code == 201
    healthy(c)


def test_limited_product_needs_customer_and_cannot_use_reservations(env):
    c, _, _, _ = env
    pid = make_product(c, limit=1)
    assert buy(c, pid, "anonymous-0001").json()["error"]["code"] == "CUSTOMER_REQUIRED"
    hold = c.post("/reservations", json={"request_key": "hold-limited", "product_id": pid, "quantity": 1})
    assert hold.json()["error"]["code"] == "LIMITED_PRODUCT_REQUIRES_ORDER"


def test_same_key_different_customer_is_conflict(env):
    c, _, _, _ = env
    pid = make_product(c)
    assert buy(c, pid, "shared-key-001", customer="cust-a01").status_code == 201
    assert buy(c, pid, "shared-key-001", customer="cust-b01").json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_integrity_detects_tampered_purchase_counter(env):
    c, db, _, _ = env
    pid = make_product(c, limit=5)
    buy(c, pid, "counter-order1", 2, "cust-020")
    with db.connection() as conn:
        conn.execute("UPDATE customer_product_purchases SET quantity=0")
    report = c.get("/integrity").json()
    assert not report["healthy"] and report["business_mismatches"][0]["check"] == "PURCHASE_COUNTER"


# ---------------------------------------------------------------- 支付回调

def test_webhook_authentication(env):
    c, _, _, clock = env
    pid = make_product(c)
    oid = buy(c, pid, "webhook-auth-1").json()["id"]
    event = captured(oid, 1000)
    assert webhook(c, clock, event, secret="wrong-secret").json()["error"]["code"] == "BAD_SIGNATURE"
    old = clock[0] - payments.WEBHOOK_TOLERANCE_SECONDS - 1
    assert webhook(c, clock, event, timestamp=old).json()["error"]["code"] == "STALE_WEBHOOK"
    # 回调不需要 API Key，靠签名认证
    body = json.dumps(event).encode()
    with TestClient(c.app) as anonymous:
        response = anonymous.post("/payments/webhook", content=body, headers={
            "Content-Type": "application/json", "X-Webhook-Timestamp": str(clock[0]),
            "X-Webhook-Signature": payments.sign(SECRET, clock[0], body)})
    assert response.status_code == 200 and response.json()["outcome"] == "CAPTURED"


def test_webhook_disabled_without_secret(tmp_path):
    app = create_app(tmp_path / "nosecret.db", KEY, webhook_secret="")
    with TestClient(app) as client:
        assert client.post("/payments/webhook", content=b"{}").json()["error"]["code"] == "WEBHOOK_DISABLED"


def test_duplicate_and_out_of_order_webhooks(env):
    c, db, _, clock = env
    pid = make_product(c)
    oid = buy(c, pid, "webhook-order1").json()["id"]
    first = webhook(c, clock, captured(oid, 1000, "evt-capture-01")).json()
    assert webhook(c, clock, captured(oid, 1000, "evt-capture-01")).json() == first
    changed = captured(oid, 999, "evt-capture-01")
    assert webhook(c, clock, changed).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    late_failure = {"event_id": "evt-failed-001", "order_id": oid, "type": "PAYMENT_FAILED", "amount_cents": 1000}
    assert webhook(c, clock, late_failure).json()["outcome"] == "STALE_FAILURE"
    second = webhook(c, clock, captured(oid, 1000, "evt-capture-02")).json()
    assert second["outcome"] == "DUPLICATE_CAPTURE"
    payment = c.get(f"/orders/{oid}/payment").json()
    assert payment["captured_cents"] == 1000 and payment["captured_event_id"] == "evt-capture-01"
    with db.connection() as conn:
        types = {r[0] for r in conn.execute("SELECT event_type FROM outbox_events")}
    assert {"order.placed", "payment.captured", "payment.refund_required"} <= types


def test_amount_mismatch_and_unknown_order(env):
    c, _, _, clock = env
    pid = make_product(c)
    oid = buy(c, pid, "mismatch-order").json()["id"]
    assert webhook(c, clock, captured(oid, 1)).json()["outcome"] == "AMOUNT_MISMATCH"
    assert c.get(f"/orders/{oid}/payment").status_code == 404
    assert webhook(c, clock, captured("no-such-order", 1000)).status_code == 404


def test_same_webhook_delivered_concurrently_creates_one_payment(env):
    c, db, _, clock = env
    pid = make_product(c)
    oid = buy(c, pid, "storm-order-01").json()["id"]
    event = captured(oid, 1000, "evt-storm-0001")
    with ThreadPoolExecutor(20) as pool:
        outcomes = list(pool.map(lambda _: webhook(c, clock, event).json()["outcome"], range(20)))
    assert outcomes == ["CAPTURED"] * 20
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM order_payments").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM payment_events").fetchone()[0] == 1


def test_cancel_and_capture_race_always_ends_consistent(env):
    c, _, _, clock = env
    pid = make_product(c, stock=40)
    for round_no in range(10):
        oid = buy(c, pid, f"race-order-{round_no:03}").json()["id"]
        barrier = threading.Barrier(2)

        def cancel():
            barrier.wait(timeout=10)
            return c.post(f"/orders/{oid}/cancel").status_code

        def pay():
            barrier.wait(timeout=10)
            return webhook(c, clock, captured(oid, 1000, f"evt-race-{round_no:04}")).json()["outcome"]

        with ThreadPoolExecutor(2) as pool:
            cancel_future, pay_future = pool.submit(cancel), pool.submit(pay)
            cancel_code, outcome = cancel_future.result(), pay_future.result()
        # 先取消后到账：钱记为待退；先到账后取消：取消被拒。两种都不能丢钱。
        assert (cancel_code, outcome) in {(200, "CAPTURED_AFTER_CANCEL"), (409, "CAPTURED")}
        status = c.get(f"/orders/{oid}/payment").json()["status"]
        assert status == ("REFUND_REQUIRED" if cancel_code == 200 else "CAPTURED")
    healthy(c)


def test_paid_order_cannot_be_cancelled_until_fully_refunded(env):
    c, _, provider, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "paid-cancel-01")
    assert c.post(f"/orders/{oid}/cancel").json()["error"]["code"] == "PAID_ORDER_REQUIRES_REFUND"
    assert refund(c, oid, "full-refund-01", 1000).json()["status"] == "SUCCEEDED"
    assert c.post(f"/orders/{oid}/cancel").status_code == 200
    assert c.get(f"/products/{pid}").json()["available"] == 10
    assert provider.total_refunded(oid) == 1000
    healthy(c)


def test_money_captured_after_cancel_can_be_refunded(env):
    c, _, provider, clock = env
    pid = make_product(c)
    oid = buy(c, pid, "late-capture-1").json()["id"]
    c.post(f"/orders/{oid}/cancel")
    assert webhook(c, clock, captured(oid, 1000)).json()["outcome"] == "CAPTURED_AFTER_CANCEL"
    with_items = refund(c, oid, "late-refund-01", 1000, [{"product_id": pid, "quantity": 1}])
    assert with_items.json()["error"]["code"] == "RETURN_REQUIRES_FULFILLED"
    assert refund(c, oid, "late-refund-02", 1000).json()["status"] == "SUCCEEDED"
    assert provider.total_refunded(oid) == 1000
    healthy(c)


# ---------------------------------------------------------------- 部分退款

def test_partial_refunds_never_exceed_captured_under_concurrency(env):
    c, _, provider, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "partial-order1", quantity=3)  # 3000 分
    barrier = threading.Barrier(10)

    def attempt(i):
        barrier.wait(timeout=10)
        return refund(c, oid, f"partial-{i:03}-key", 1000).status_code

    with ThreadPoolExecutor(10) as pool:
        codes = list(pool.map(attempt, range(10)))
    assert codes.count(200) == 3 and codes.count(409) == 7
    assert c.get(f"/orders/{oid}/payment").json()["refunded_cents"] == 3000
    assert provider.total_refunded(oid) == 3000
    healthy(c)


def test_refund_retry_is_idempotent(env):
    c, _, provider, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "retry-order-01")
    first = refund(c, oid, "refund-retry-1", 400).json()
    assert refund(c, oid, "refund-retry-1", 400).json() == first
    assert refund(c, oid, "refund-retry-1", 500).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert provider.calls == 1


def test_return_with_restock_only_after_fulfilment(env):
    c, _, _, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "return-order-1", quantity=2)
    item = [{"product_id": pid, "quantity": 1}]
    assert refund(c, oid, "return-early-1", 1000, item).json()["error"]["code"] == "RETURN_REQUIRES_FULFILLED"
    c.post(f"/orders/{oid}/fulfill")
    assert refund(c, oid, "return-ok-0001", 1000, item).json()["status"] == "SUCCEEDED"
    assert c.get(f"/products/{pid}").json()["available"] == 9
    too_many = refund(c, oid, "return-many-01", 500, [{"product_id": pid, "quantity": 2}])
    assert too_many.json()["error"]["code"] == "RETURN_QUANTITY_EXCEEDED"
    movements = c.get(f"/products/{pid}/movements").json()
    assert [m["kind"] for m in movements][-1] == "RETURN"
    healthy(c)


def test_timeout_after_provider_applied_resumes_without_double_refund(env):
    c, _, provider, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "timeout-order1")
    provider.failures = ["timeout_after"]
    pending = refund(c, oid, "timeout-refund", 600)
    assert pending.status_code == 202 and pending.json()["status"] == "PENDING"
    assert provider.total_refunded(oid) == 600  # 钱其实已经退了
    done = refund(c, oid, "timeout-refund", 600)
    assert done.status_code == 200 and done.json()["status"] == "SUCCEEDED" and done.json()["attempts"] == 2
    assert provider.total_refunded(oid) == 600  # 渠道按幂等键只退一次
    healthy(c)


def test_timeout_before_provider_then_retry_refunds_once(env):
    c, _, provider, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "timeout-order2")
    provider.failures = ["timeout_before"]
    assert refund(c, oid, "timeout-before", 600).status_code == 202
    assert provider.total_refunded(oid) == 0
    assert refund(c, oid, "timeout-before", 600).json()["status"] == "SUCCEEDED"
    assert provider.total_refunded(oid) == 600


def test_declined_refund_releases_reserved_amount(env):
    c, _, provider, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "decline-order1")
    provider.failures = ["decline"]
    failed = refund(c, oid, "decline-refund", 1000).json()
    assert failed["status"] == "FAILED" and failed["failure_code"] == "PROVIDER_DECLINED"
    assert c.get(f"/orders/{oid}/payment").json()["refunded_cents"] == 0
    assert refund(c, oid, "decline-retry1", 1000).json()["status"] == "SUCCEEDED"
    healthy(c)


def test_duplicate_request_while_processing_gets_in_progress(env):
    c, _, provider, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "progress-order")
    provider.delay = 0.5
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(refund, c, oid, "slow-refund-01", 700)
        time.sleep(0.15)
        second = pool.submit(refund, c, oid, "slow-refund-01", 700).result()
        first = first.result()
    assert first.json()["status"] == "SUCCEEDED"
    assert second.status_code == 409 and second.json()["error"]["code"] == "REFUND_IN_PROGRESS"
    assert int(second.headers["Retry-After"]) >= 1
    assert provider.calls == 1


def test_crashed_refund_is_recovered_after_lease_expires(env):
    c, db, provider, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "crash-order-01")
    from app.schemas import RefundCreate
    # 模拟：第一个事务提交后、调用渠道前进程崩溃
    refund_id, _, _ = payments._start_refund(db, oid, RefundCreate(
        request_key="crash-refund-1", amount_cents=500, reason="合成退款"))
    assert c.post("/refunds/recover").json()["checked"] == 0  # 租约未过期，不抢
    clock[0] += payments.REFUND_LEASE_SECONDS + 1
    assert c.post("/refunds/recover").json() == {"checked": 1, "succeeded": 1, "failed": 0, "still_pending": 0}
    assert c.get(f"/refunds/{refund_id}").json()["status"] == "SUCCEEDED"
    assert provider.total_refunded(oid) == 500
    healthy(c)


def test_refund_history_is_protected(env):
    c, db, _, clock = env
    pid = make_product(c)
    oid = paid_order(c, clock, pid, "guard-order-01")
    rid = refund(c, oid, "guard-refund-1", 100).json()["id"]
    import sqlite3
    with db.connection() as conn:
        for sql in ["UPDATE refunds SET status='PENDING' WHERE id=?", "UPDATE refunds SET amount_cents=1 WHERE id=?"]:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql, (rid,))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM payment_events")


# ---------------------------------------------------------------- outbox

def test_outbox_rolls_back_with_failed_business_transaction(env):
    c, db, _, _ = env
    pid = make_product(c, stock=1)
    buy(c, pid, "outbox-ok-0001")
    assert buy(c, pid, "outbox-fail-01").status_code == 409
    with db.connection() as conn:
        rows = conn.execute("SELECT event_type FROM outbox_events").fetchall()
    assert [r[0] for r in rows] == ["order.placed"]


def test_outbox_delivers_at_least_once_and_consumer_dedups(env, tmp_path):
    c, db, _, _ = env
    pid = make_product(c)
    for i in range(5):
        buy(c, pid, f"outbox-order-{i:02}")
    consumer = outbox.InboxConsumer(tmp_path / "consumer.db")
    assert outbox.dispatch(db, consumer)["delivered"] == 5
    with db.connection() as conn:  # 模拟"送到了但标记 DELIVERED 前崩溃"：再送一遍
        events = conn.execute("SELECT event_id,event_type,aggregate_id,payload_json FROM outbox_events").fetchall()
    for e in events:
        consumer({"event_id": e[0], "event_type": e[1], "aggregate_id": e[2], "payload": json.loads(e[3])})
    assert consumer.duplicates == 5 and consumer.effect_count() == 5


def test_parallel_workers_never_claim_the_same_event(env):
    c, db, _, _ = env
    pid = make_product(c, stock=100)
    for i in range(40):
        buy(c, pid, f"parallel-evt-{i:02}")
    seen, lock = [], threading.Lock()

    def sink(event):
        with lock:
            seen.append(event["event_id"])

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda w: outbox.dispatch(db, sink, worker=f"w{w}", limit=15), range(4)))
    assert len(seen) == len(set(seen)) == 40
    assert outbox.stats(db) == {"pending": 0, "delivered": 40, "dead": 0}


def test_failing_consumer_backs_off_then_goes_dead_and_can_be_requeued(env):
    c, db, _, _ = env
    pid = make_product(c)
    buy(c, pid, "dead-letter-01")

    def broken(event):
        raise ConnectionError("downstream unavailable")

    now = 1_000
    for attempt in range(1, outbox.MAX_ATTEMPTS + 1):
        result = outbox.dispatch(db, broken, now=now)
        assert result["claimed"] == 1
        with db.connection() as conn:
            row = conn.execute("SELECT * FROM outbox_events").fetchone()
        if attempt < outbox.MAX_ATTEMPTS:
            assert result["retried"] == 1 and row["next_attempt_at"] > now
            assert outbox.dispatch(db, broken, now=now)["claimed"] == 0  # 退避期内不重试
            now = row["next_attempt_at"]
        else:
            assert result["dead"] == 1 and row["status"] == "DEAD" and "ConnectionError" in row["last_error"]
    assert c.post(f"/outbox/{row['event_id']}/requeue").status_code == 200
    assert c.post("/outbox/dispatch").json()["delivered"] == 1


def test_stale_worker_cannot_overwrite_after_lease_taken_over(env):
    c, db, _, _ = env
    pid = make_product(c)
    buy(c, pid, "lease-order-01")
    token_a, rows = outbox.claim(db, "slow-a", 10, now=100)
    assert len(rows) == 1
    later = 100 + outbox.LEASE_SECONDS + 1
    assert outbox.dispatch(db, lambda e: None, worker="fast-b", now=later)["delivered"] == 1
    assert outbox._settle(db, token_a, rows[0]["event_id"], False, "late", now=later) == "LOST_LEASE"
    assert outbox.stats(db)["delivered"] == 1


def test_backoff_grows_and_is_capped():
    import random
    rng = random.Random(7)
    waits = [outbox.backoff_seconds(n, rng) for n in range(1, 12)]
    assert waits[0] <= 2 and max(waits) <= outbox.MAX_BACKOFF_SECONDS
    assert waits[5] > waits[0]


# ---------------------------------------------------------------- 限流与过载

def test_token_bucket_refills_over_time():
    now = [0.0]
    limiter = TokenBucketLimiter(3, 1, clock=lambda: now[0])
    assert [limiter.acquire("a") for _ in range(4)] == [0, 0, 0, 1]
    assert limiter.acquire("b") == 0  # 不同调用方互不影响
    now[0] = 1.0
    assert limiter.acquire("a") == 0


def test_http_rate_limit_isolates_noisy_client(tmp_path):
    app = create_app(tmp_path / "rl.db", KEY, rate_limit=(5, 0.01))
    with TestClient(app, headers={"X-API-Key": KEY}) as client:
        noisy = [client.get("/products", headers={"X-Client-Id": "noisy"}).status_code for _ in range(8)]
        assert noisy[:5] == [200] * 5 and noisy[5:] == [429] * 3
        limited = client.get("/products", headers={"X-Client-Id": "noisy"})
        assert limited.json()["error"]["code"] == "RATE_LIMITED" and int(limited.headers["Retry-After"]) >= 1
        assert client.get("/products", headers={"X-Client-Id": "polite"}).status_code == 200
        assert client.get("/health", headers={"X-Client-Id": "noisy"}).status_code == 200


def test_write_bulkhead_sheds_load(tmp_path):
    app = create_app(tmp_path / "bulkhead.db", KEY, max_inflight_writes=1)
    with TestClient(app, headers={"X-API-Key": KEY}) as client:
        pid = make_product(client)
        started, release = threading.Event(), threading.Event()
        original = service.place_order

        def slow(db, data):
            started.set()
            release.wait(timeout=10)
            return original(db, data)

        service.place_order = slow
        try:
            with ThreadPoolExecutor(1) as pool:
                first = pool.submit(buy, client, pid, "bulkhead-slow1")
                assert started.wait(timeout=10)
                shed = buy(client, pid, "bulkhead-shed1")
                assert shed.status_code == 503 and shed.json()["error"]["code"] == "OVERLOADED"
                assert client.get("/products").status_code == 200  # 读请求不受写并发上限影响
                release.set()
                assert first.result().status_code == 201
        finally:
            service.place_order = original
        assert buy(client, pid, "bulkhead-shed1").status_code == 201  # 原键重试成功
