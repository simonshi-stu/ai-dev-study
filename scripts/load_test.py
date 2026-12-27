"""本机压测：真实启动服务，用多线程模拟高峰流量，最后核对数据有没有错。

场景：
1. 秒杀：库存很少、每人限购 2 件，几百个顾客同时抢，部分顾客双击提交（同一幂等键并发两次）；
2. 重试风暴：同一个下单请求被网关和客户端反复重试几百次；
3. 回调风暴：支付渠道把同一个回调重复推送几百次，同时还混进"顾客重复付款"的回调；
4. 刷接口：一个调用方疯狂请求，验证限流只挡它、不影响其他顾客。

客户端遇到 429/503 会按 Retry-After 加随机抖动、用原幂等键重试，这也是真实客户端该有的行为。
只用合成数据和临时数据库，结束后自动关闭服务。

    python -m scripts.load_test                    # 默认规模
    python -m scripts.load_test --customers 600 --concurrency 96
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import random
import socket
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

import httpx

from app.payments import sign

API_KEY = "load-test-local-key"
WEBHOOK_SECRET = "load-test-webhook-secret"


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.latencies = []
        self.statuses = Counter()
        self.retries = 0

    def add(self, seconds, status):
        with self.lock:
            self.latencies.append(seconds)
            self.statuses[status] += 1

    def summary(self, elapsed):
        values = sorted(self.latencies)

        def pct(p):
            return round(values[min(len(values) - 1, int(p * len(values)))] * 1000, 1) if values else None

        return {"requests": len(values), "seconds": round(elapsed, 2),
                "throughput_rps": round(len(values) / elapsed, 1) if elapsed else None,
                "p50_ms": pct(0.50), "p95_ms": pct(0.95), "p99_ms": pct(0.99),
                "mean_ms": round(statistics.mean(values) * 1000, 1) if values else None,
                "status_counts": dict(sorted(self.statuses.items())), "client_retries": self.retries}


def send(client, recorder, method, path, *, max_attempts=12, **kwargs):
    """发请求；429/503 时按 Retry-After 加抖动退避，用同样的请求体重试。"""
    delay = 0.05
    for attempt in range(max_attempts):
        started = time.perf_counter()
        response = client.request(method, path, **kwargs)
        recorder.add(time.perf_counter() - started, response.status_code)
        if response.status_code not in (429, 503) or attempt == max_attempts - 1:
            return response
        with recorder.lock:
            recorder.retries += 1
        hinted = float(response.headers.get("Retry-After", "0") or 0)
        time.sleep(min(hinted, 2.0) * random.uniform(0.2, 0.6) + random.uniform(0, delay))
        delay = min(delay * 2, 1.0)
    return response


def start_server(folder, rate_limit, inflight):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    environment = os.environ.copy()
    environment.update({"COMMERCE_DB": str(Path(folder) / "load.db"), "COMMERCE_API_KEY": API_KEY,
                        "COMMERCE_WEBHOOK_SECRET": WEBHOOK_SECRET, "COMMERCE_RATE_LIMIT": rate_limit,
                        "COMMERCE_MAX_INFLIGHT_WRITES": str(inflight)})
    environment.pop("COMMERCE_READ_API_KEY", None)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "127.0.0.1",
         "--port", str(port), "--no-access-log", "--log-level", "warning"],
        cwd=Path(__file__).resolve().parent.parent, env=environment,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 20
    while True:
        try:
            if httpx.get(base + "/health", headers={"X-API-Key": API_KEY}, timeout=1,
                         trust_env=False).status_code == 200:
                return process, base
        except httpx.TransportError:
            pass
        if process.poll() is not None or time.monotonic() >= deadline:
            process.kill()
            raise RuntimeError("服务没有启动成功")
        time.sleep(0.1)


def make_client(base, pool_size):
    limits = httpx.Limits(max_connections=pool_size, max_keepalive_connections=pool_size)
    return httpx.Client(base_url=base, headers={"X-API-Key": API_KEY}, timeout=30, limits=limits, trust_env=False)


def setup_product(client, sku, stock, price, limit=None):
    pid = client.post("/products", json={"sku": sku, "name": "合成压测商品", "price_cents": price}).json()["id"]
    client.post(f"/products/{pid}/stock-adjustments",
                json={"delta": stock, "request_key": f"load-stock-{sku}", "reason": "压测入库"})
    if limit:
        client.put(f"/products/{pid}/purchase-limit", json={"per_customer_limit": limit})
    return pid


def flash_sale(client, args, rng):
    recorder = Recorder()
    pid = setup_product(client, "LOAD-FLASH", args.stock, 1999, limit=2)
    plans = []
    for i in range(args.customers):
        customer = f"cust-{i:05}"
        for n in range(rng.choice([1, 1, 2, 3])):  # 有人只下一单，有人连下几单想多买
            body = {"request_key": f"flash-{i:05}-{n}", "customer_id": customer,
                    "items": [{"product_id": pid, "quantity": rng.choice([1, 1, 2])}]}
            plans.append(body)
            if rng.random() < 0.2:
                plans.append(body)  # 双击：同一个请求并发再发一次
    rng.shuffle(plans)

    def run(body):
        headers = {"X-Client-Id": body["customer_id"]}
        return body, send(client, recorder, "POST", "/orders", json=body, headers=headers)

    started = time.perf_counter()
    with ThreadPoolExecutor(args.concurrency) as pool:
        results = list(pool.map(run, plans))
    elapsed = time.perf_counter() - started

    by_key, unique = {}, {}
    for body, response in results:
        if response.status_code == 201:
            order_id = response.json()["id"]
            assert by_key.setdefault(body["request_key"], order_id) == order_id, "同一幂等键返回了两个不同订单"
            unique[body["request_key"]] = (body["customer_id"], body["items"][0]["quantity"])
    sold = args.stock - client.get(f"/products/{pid}").json()["available"]
    per_customer = Counter()
    for customer, quantity in unique.values():
        per_customer[customer] += quantity
    assert sold == sum(q for _, q in unique.values()), "库存扣减量与成功订单数量对不上"
    assert sold <= args.stock, "超卖"
    assert max(per_customer.values(), default=0) <= 2, "有顾客买超了限购"
    rejected = Counter(r.json()["error"]["code"] for _, r in results if r.status_code == 409)
    return {"scenario": "秒杀限购", "plans": len(plans), "orders_created": len(unique), "units_sold": sold,
            "stock": args.stock, "max_units_per_customer": max(per_customer.values(), default=0),
            "rejections": dict(rejected), **recorder.summary(elapsed)}


def retry_storm(client, args):
    recorder = Recorder()
    pid = setup_product(client, "LOAD-RETRY", 10, 500)
    body = {"request_key": "storm-same-key-001", "items": [{"product_id": pid, "quantity": 1}]}

    def run(i):
        return send(client, recorder, "POST", "/orders", json=body, headers={"X-Client-Id": f"gateway-{i % 50}"})

    started = time.perf_counter()
    with ThreadPoolExecutor(args.concurrency) as pool:
        responses = list(pool.map(run, range(args.storm)))
    elapsed = time.perf_counter() - started
    ids = {r.json()["id"] for r in responses if r.status_code == 201}
    available = client.get(f"/products/{pid}").json()["available"]
    assert len(ids) == 1, "同一个请求被重复下单"
    assert available == 9, "重复请求重复扣了库存"
    return {"scenario": "重试风暴", "same_request_sent": args.storm, "distinct_orders": len(ids),
            "stock_deducted": 10 - available, **recorder.summary(elapsed)}


def webhook_storm(client, args):
    recorder = Recorder()
    pid = setup_product(client, "LOAD-PAY", 10, 1500)
    order = client.post("/orders", json={"request_key": "webhook-storm-order",
                                         "items": [{"product_id": pid, "quantity": 2}]}).json()
    events = [{"event_id": "evt-storm-main", "order_id": order["id"], "type": "PAYMENT_CAPTURED",
               "amount_cents": 3000}] * args.storm
    events += [{"event_id": f"evt-double-{i:03}", "order_id": order["id"], "type": "PAYMENT_CAPTURED",
                "amount_cents": 3000} for i in range(20)]
    events += [{"event_id": "evt-late-failure", "order_id": order["id"], "type": "PAYMENT_FAILED",
                "amount_cents": 3000}] * 20
    random.Random(args.seed).shuffle(events)

    def run(numbered):
        i, event = numbered
        body = json.dumps(event).encode()
        timestamp = int(time.time())
        headers = {"Content-Type": "application/json", "X-Webhook-Timestamp": str(timestamp),
                   "X-Webhook-Signature": sign(WEBHOOK_SECRET, timestamp, body),
                   "X-Client-Id": f"provider-node-{i % 30}"}  # 渠道回调来自多台机器，各有各的配额
        return event, send(client, recorder, "POST", "/payments/webhook", content=body, headers=headers)

    started = time.perf_counter()
    with ThreadPoolExecutor(args.concurrency) as pool:
        results = list(pool.map(run, enumerate(events)))
    elapsed = time.perf_counter() - started
    outcomes = Counter()
    by_event = {}
    for event, response in results:
        assert response.status_code == 200, response.text
        outcome = response.json()["outcome"]
        assert by_event.setdefault(event["event_id"], outcome) == outcome, "同一回调得到不同处理结果"
    outcomes.update(by_event.values())
    payment = client.get(f"/orders/{order['id']}/payment").json()
    assert payment["captured_cents"] == 3000
    assert outcomes["CAPTURED"] + outcomes["DUPLICATE_CAPTURE"] == 21
    return {"scenario": "回调风暴", "callbacks_sent": len(events), "distinct_events": len(by_event),
            "outcomes": dict(outcomes), "captured_cents": payment["captured_cents"], **recorder.summary(elapsed)}


def noisy_client(client, args):
    recorder, polite = Recorder(), Recorder()
    started = time.perf_counter()

    def noisy(_):
        response = client.get("/products", headers={"X-Client-Id": "noisy-bot"})
        recorder.add(0, response.status_code)

    with ThreadPoolExecutor(16) as pool:
        list(pool.map(noisy, range(300)))
        polite_codes = []
        for i in range(10):
            t = time.perf_counter()
            code = client.get("/products", headers={"X-Client-Id": f"polite-{i}"}).status_code
            polite.add(time.perf_counter() - t, code)
            polite_codes.append(code)
    elapsed = time.perf_counter() - started
    assert recorder.statuses[429] > 0, "刷接口的调用方没有被限流"
    assert polite_codes == [200] * 10, "正常顾客被误伤"
    return {"scenario": "刷接口限流", "noisy_requests": 300, "noisy_status_counts": dict(recorder.statuses),
            "polite_status_counts": dict(polite.statuses), "seconds": round(elapsed, 2)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--customers", type=int, default=300)
    parser.add_argument("--stock", type=int, default=120)
    parser.add_argument("--storm", type=int, default=500)
    parser.add_argument("--concurrency", type=int, default=64)
    parser.add_argument("--inflight", type=int, default=24, help="服务端写请求并发上限")
    parser.add_argument("--rate-limit", default="20/10", help="每个调用方的令牌桶：容量/每秒补充")
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--output", help="把结果另存为 JSON 文件")
    args = parser.parse_args(argv)
    rng = random.Random(args.seed)
    with TemporaryDirectory(prefix="commerce-load-") as folder:
        process, base = start_server(folder, args.rate_limit, args.inflight)
        try:
            with make_client(base, args.concurrency) as client:
                results = [flash_sale(client, args, rng), retry_storm(client, args), webhook_storm(client, args),
                           noisy_client(client, args)]
                audit = client.get("/integrity").json()
                assert audit["healthy"], audit
                before = client.get("/outbox/stats").json()
                while client.get("/outbox/stats").json()["pending"]:  # 高峰过后把待发事件投递完
                    assert client.post("/outbox/dispatch", params={"limit": 100},
                                       headers={"X-Client-Id": "outbox-worker"}).status_code == 200
                after = client.get("/outbox/stats").json()
                assert after["delivered"] == before["pending"] + before["delivered"] and after["dead"] == 0
                outbox = {"pending_after_peak": before["pending"], **after}
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
    report = {"settings": {k: v for k, v in vars(args).items() if k != "output"},
              "python": sys.version.split()[0], "platform": sys.platform,
              "scenarios": results, "integrity_healthy": audit["healthy"], "outbox": outbox}
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print("\n压测通过：没有超卖、没有超限购、同一请求只生成一个订单、同一回调只入账一次、对账健康。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
