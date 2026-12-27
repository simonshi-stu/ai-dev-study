"""进程内限流和过载保护。

- 令牌桶：每个调用方（X-Client-Id，没有就用来源地址）一只桶，按固定速率补充；
  桶空了返回 429 和 Retry-After，防止单个调用方刷接口挤占其他人。
- 写请求并发上限：同时在处理的写请求超过上限就直接 503，而不是让请求排队到超时。
  SQLite 同一时刻只有一个写者，排太长的队只会让每个请求都超时。

只在单进程里生效；多实例部署要换成 Redis 等共享存储（见 docs/21-real-world-scenarios.md）。
"""
from dataclasses import dataclass
import math
import os
from threading import BoundedSemaphore, Lock
import time


@dataclass
class _Bucket:
    tokens: float
    updated: float


class TokenBucketLimiter:
    def __init__(self, capacity, refill_per_second, clock=time.monotonic, max_clients=10000):
        if capacity < 1 or refill_per_second <= 0:
            raise ValueError("capacity must be >= 1 and refill_per_second > 0")
        self.capacity, self.rate, self.clock = float(capacity), float(refill_per_second), clock
        self.max_clients = max_clients
        self._buckets = {}
        self._lock = Lock()

    def acquire(self, client):
        """拿到令牌返回 0；拿不到返回建议等待的秒数。"""
        with self._lock:
            now = self.clock()
            bucket = self._buckets.get(client)
            if bucket is None:
                if len(self._buckets) >= self.max_clients:
                    # 调用方标识可以伪造，表不能无限长；满了就清掉已经回满的桶。
                    full = [k for k, b in self._buckets.items()
                            if b.tokens + (now - b.updated) * self.rate >= self.capacity]
                    for key in full:
                        del self._buckets[key]
                bucket = self._buckets[client] = _Bucket(self.capacity, now)
            bucket.tokens = min(self.capacity, bucket.tokens + (now - bucket.updated) * self.rate)
            bucket.updated = now
            if bucket.tokens >= 1:
                bucket.tokens -= 1
                return 0
            return max(1, math.ceil((1 - bucket.tokens) / self.rate))


class InflightLimiter:
    def __init__(self, limit):
        if limit < 1:
            raise ValueError("limit must be >= 1")
        self._semaphore = BoundedSemaphore(limit)

    def try_enter(self):
        return self._semaphore.acquire(blocking=False)

    def leave(self):
        self._semaphore.release()


def parse_rate(text):
    """"容量/每秒补充"，例如 "20/10"。空字符串表示不限流。"""
    if not text:
        return None
    capacity, _, rate = text.partition("/")
    return int(capacity), float(rate or capacity)


def from_environment():
    rate = parse_rate(os.environ.get("COMMERCE_RATE_LIMIT", ""))
    inflight = os.environ.get("COMMERCE_MAX_INFLIGHT_WRITES", "")
    return rate, int(inflight) if inflight else None
