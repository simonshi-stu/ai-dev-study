"""支付回调与部分退款。

真实支付里最容易出事的几件事：
- 回调会重复到达，也会乱序到达（失败通知比成功通知晚到）；
- 订单已经取消了，钱才到账；
- 退款要调用外部渠道。调用期间进程可能崩溃，响应可能超时但钱其实已经退了；
- 同一个退款请求在"处理中"时又被重试。

这里的支付渠道是本地模拟的，不发任何网络请求。
"""
import hashlib
import hmac
from threading import Lock
import time
from uuid import uuid4

from .service import BusinessError, canonical, emit, order_detail

REFUND_LEASE_SECONDS = 30
WEBHOOK_TOLERANCE_SECONDS = 300


def now_epoch():
    return int(time.time())


# ---------------------------------------------------------------- 回调签名

def sign(secret, timestamp, body):
    message = f"{timestamp}.".encode() + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify_signature(secret, timestamp, signature, body, now=None):
    """校验 HMAC 签名和时间戳，挡住伪造回调和很久以前截获的旧回调。"""
    if not secret:
        raise BusinessError(503, "WEBHOOK_DISABLED", "未配置 COMMERCE_WEBHOOK_SECRET，拒绝处理支付回调")
    try:
        sent_at = int(timestamp or "")
    except ValueError:
        raise BusinessError(401, "BAD_SIGNATURE", "回调签名无效") from None
    current = now_epoch() if now is None else now
    if abs(current - sent_at) > WEBHOOK_TOLERANCE_SECONDS:
        raise BusinessError(401, "STALE_WEBHOOK", "回调时间戳超出允许范围")
    expected = sign(secret, sent_at, body)
    if not hmac.compare_digest(expected, signature or ""):
        raise BusinessError(401, "BAD_SIGNATURE", "回调签名无效")


# ---------------------------------------------------------------- 支付回调

def handle_webhook(db, event):
    payload_hash = hashlib.sha256(canonical(event.model_dump()).encode()).hexdigest()
    with db.transaction() as c:
        old = c.execute("SELECT * FROM payment_events WHERE event_id=?", (event.event_id,)).fetchone()
        if old is not None:
            if old["payload_hash"] != payload_hash:
                raise BusinessError(409, "IDEMPOTENCY_CONFLICT", "同一回调事件编号对应不同内容")
            return dict(old)  # 重复投递：原样返回第一次的处理结果
        order = c.execute("SELECT id,status,total_cents FROM orders WHERE id=?", (event.order_id,)).fetchone()
        if order is None:
            # 返回 404 让渠道稍后重试；不落库，因为外键要求订单存在。
            raise BusinessError(404, "ORDER_NOT_FOUND", "订单不存在")
        payment = c.execute("SELECT * FROM order_payments WHERE order_id=?", (event.order_id,)).fetchone()
        if event.type == "PAYMENT_FAILED":
            # 失败通知可能比成功通知晚到：已经入账就忽略，不能把已付订单改回未付。
            outcome = "STALE_FAILURE" if payment is not None else "FAILURE_RECORDED"
        elif payment is not None:
            outcome = "DUPLICATE_CAPTURE"  # 顾客付了两次：第二笔不入账，交给人工退回
            emit(c, "payment.refund_required", event.event_id,
                 {"order_id": event.order_id, "event_id": event.event_id, "amount_cents": event.amount_cents,
                  "reason": "DUPLICATE_CAPTURE"})
        elif event.amount_cents != order["total_cents"]:
            outcome = "AMOUNT_MISMATCH"  # 金额对不上：不入账，交给人工核对
            emit(c, "payment.review_required", event.event_id,
                 {"order_id": event.order_id, "event_id": event.event_id, "amount_cents": event.amount_cents,
                  "expected_cents": order["total_cents"]})
        else:
            # 订单取消后钱才到：钱要记下来，否则没有依据退回去。
            outcome = "CAPTURED_AFTER_CANCEL" if order["status"] == "CANCELLED" else "CAPTURED"
            status = "REFUND_REQUIRED" if outcome == "CAPTURED_AFTER_CANCEL" else "CAPTURED"
            c.execute("INSERT INTO order_payments(order_id,status,captured_cents,captured_event_id) VALUES(?,?,?,?)",
                      (event.order_id, status, event.amount_cents, event.event_id))
            emit(c, "payment.captured", event.order_id,
                 {"order_id": event.order_id, "amount_cents": event.amount_cents, "refund_required": status != "CAPTURED"})
        c.execute("INSERT INTO payment_events(event_id,order_id,event_type,amount_cents,payload_hash,outcome) "
                  "VALUES(?,?,?,?,?,?)", (event.event_id, event.order_id, event.type, event.amount_cents,
                                          payload_hash, outcome))
        return dict(c.execute("SELECT * FROM payment_events WHERE event_id=?", (event.event_id,)).fetchone())


def get_payment(c, order_id):
    row = c.execute("SELECT * FROM order_payments WHERE order_id=?", (order_id,)).fetchone()
    if row is None:
        raise BusinessError(404, "PAYMENT_NOT_FOUND", "订单没有入账记录")
    return dict(row)


# ---------------------------------------------------------------- 模拟支付渠道

class ProviderTimeout(Exception):
    """调用超时：不知道渠道到底有没有处理。"""


class ProviderDeclined(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class FakeProvider:
    """本地模拟的退款渠道。

    和真实渠道一样，按我们传过去的幂等键去重：同一个键重复调用只退一次钱。
    failures 是一个故障队列，每次调用取一个：
      "timeout_before"  请求没到渠道就超时，钱没退；
      "timeout_after"   渠道已经退了钱，但响应丢了；
      "decline"         渠道拒绝（比如原支付已过退款期）。
    """

    def __init__(self):
        self.refunds = {}
        self.calls = 0
        self.failures = []
        self.delay = 0.0
        self._lock = Lock()

    def refund(self, idempotency_key, order_id, amount_cents):
        with self._lock:
            self.calls += 1
            failure = self.failures.pop(0) if self.failures else None
        if self.delay:
            time.sleep(self.delay)
        if failure == "timeout_before":
            raise ProviderTimeout()
        if failure == "decline":
            raise ProviderDeclined("PROVIDER_DECLINED")
        with self._lock:
            existing = self.refunds.get(idempotency_key)
            if existing is None:
                existing = {"provider_ref": "re_" + uuid4().hex[:16], "order_id": order_id, "amount_cents": amount_cents}
                self.refunds[idempotency_key] = existing
        if failure == "timeout_after":
            raise ProviderTimeout()
        return existing

    def total_refunded(self, order_id):
        with self._lock:
            return sum(r["amount_cents"] for r in self.refunds.values() if r["order_id"] == order_id)


# ---------------------------------------------------------------- 部分退款

def _refund_hash(order_id, data):
    items = sorted((item.model_dump() for item in data.items), key=lambda item: item["product_id"])
    return hashlib.sha256(canonical({"order_id": order_id, "amount_cents": data.amount_cents,
                                     "reason": data.reason, "items": items}).encode()).hexdigest()


def refund_detail(c, refund_id):
    row = c.execute("SELECT * FROM refunds WHERE id=?", (refund_id,)).fetchone()
    if row is None:
        raise BusinessError(404, "REFUND_NOT_FOUND", "退款不存在")
    result = {key: row[key] for key in ("id", "order_id", "amount_cents", "reason", "status", "attempts", "failure_code")}
    result["items"] = [dict(item) for item in c.execute(
        "SELECT product_id,quantity FROM refund_items WHERE refund_id=? ORDER BY product_id", (refund_id,))]
    return result


def _start_refund(db, order_id, data):
    """第一个事务：做所有检查，预占退款额度和退货数量，记一条 PENDING 并拿到租约。

    返回 (refund_id, attempt, 已完成的结果或 None)。
    """
    digest = _refund_hash(order_id, data)
    now = now_epoch()
    with db.transaction() as c:
        old = c.execute("SELECT * FROM refunds WHERE request_key=?", (data.request_key,)).fetchone()
        if old is not None:
            if old["request_hash"] != digest:
                raise BusinessError(409, "IDEMPOTENCY_CONFLICT", "同一幂等键对应不同退款")
            if old["status"] != "PENDING":
                return old["id"], old["attempts"], refund_detail(c, old["id"])
            if old["lease_until"] > now:
                # 另一个请求正在调用渠道。让客户端稍后用同一个键再来，而不是并发再调一次。
                raise BusinessError(409, "REFUND_IN_PROGRESS", "退款正在处理，请稍后用同一幂等键重试",
                                    retry_after=max(1, old["lease_until"] - now))
            # 租约过期：上一个处理者崩溃或超时了，由本次请求接手，用同一个幂等键再调渠道。
            c.execute("UPDATE refunds SET attempts=attempts+1,lease_until=? WHERE id=? AND status='PENDING'",
                      (now + REFUND_LEASE_SECONDS, old["id"]))
            return old["id"], old["attempts"] + 1, None

        order = order_detail(c, order_id)
        payment = get_payment(c, order_id)
        if data.items and order["status"] != "FULFILLED":
            # 未发货的订单整单取消即可退库存；只退款不退货。已取消的订单库存早已返还。
            # 如果允许未发货订单"退货入库"，之后再取消就会把同一件货退两次。
            raise BusinessError(409, "RETURN_REQUIRES_FULFILLED", "只有已履约的订单才能退货入库")
        purchased = {item["product_id"]: item["quantity"] for item in order["items"]}
        for item in data.items:
            if item.product_id not in purchased:
                raise BusinessError(409, "ITEM_NOT_IN_ORDER", "退货商品不在订单里")
            returned = c.execute(
                "SELECT COALESCE(SUM(ri.quantity),0) FROM refund_items ri JOIN refunds r ON r.id=ri.refund_id "
                "WHERE r.order_id=? AND ri.product_id=? AND r.status IN ('PENDING','SUCCEEDED')",
                (order_id, item.product_id)).fetchone()[0]
            # 在 SQLite 里整个事务持有写锁，这次 SUM 不会被并发改变；
            # 换成 PostgreSQL 需要先 SELECT ... FOR UPDATE 锁住订单行。
            if returned + item.quantity > purchased[item.product_id]:
                raise BusinessError(409, "RETURN_QUANTITY_EXCEEDED", "退货数量超过购买数量")
        # 条件更新预占退款额度：并发的两笔部分退款加起来也不会超过实付金额。
        reserved = c.execute("UPDATE order_payments SET refunded_cents=refunded_cents+? "
                             "WHERE order_id=? AND refunded_cents+?<=captured_cents",
                             (data.amount_cents, order_id, data.amount_cents))
        if reserved.rowcount != 1:
            raise BusinessError(409, "REFUND_EXCEEDS_CAPTURED", "退款总额会超过实付金额")
        refund_id = uuid4().hex
        c.execute("INSERT INTO refunds(id,request_key,request_hash,order_id,amount_cents,reason,status,lease_until) "
                  "VALUES(?,?,?,?,?,?,'PENDING',?)",
                  (refund_id, data.request_key, digest, order_id, data.amount_cents, data.reason,
                   now + REFUND_LEASE_SECONDS))
        for item in data.items:
            c.execute("INSERT INTO refund_items VALUES(?,?,?)", (refund_id, item.product_id, item.quantity))
        return refund_id, 1, None


def _finish_refund(db, refund_id, provider_result=None, failure_code=None):
    """第三个事务：只有仍是 PENDING 才落定，所以两个处理者都调用完渠道也只落定一次。"""
    with db.transaction() as c:
        row = c.execute("SELECT * FROM refunds WHERE id=?", (refund_id,)).fetchone()
        if row["status"] != "PENDING":
            return refund_detail(c, refund_id)
        if failure_code is None:
            for item in c.execute("SELECT * FROM refund_items WHERE refund_id=?", (refund_id,)).fetchall():
                updated = c.execute("UPDATE inventory SET available=available+? WHERE product_id=? "
                                    "AND available+?<=1000000000",
                                    (item["quantity"], item["product_id"], item["quantity"]))
                if updated.rowcount != 1:
                    raise BusinessError(409, "INVALID_STOCK", "退货入库后库存超过上限")
                c.execute("INSERT INTO stock_movements(product_id,delta,kind,reference,reason) "
                          "VALUES(?,?,'RETURN',?,'退款退货入库')", (item["product_id"], item["quantity"], refund_id))
            c.execute("UPDATE refunds SET status='SUCCEEDED',lease_until=0,"
                      "finished_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?", (refund_id,))
            emit(c, "refund.succeeded", refund_id, {"refund_id": refund_id, "order_id": row["order_id"],
                                                    "amount_cents": row["amount_cents"],
                                                    "provider_ref": provider_result["provider_ref"]})
        else:
            # 渠道明确拒绝：把预占的额度还回去，退货数量也随 FAILED 状态不再计入。
            c.execute("UPDATE order_payments SET refunded_cents=refunded_cents-? WHERE order_id=? AND refunded_cents>=?",
                      (row["amount_cents"], row["order_id"], row["amount_cents"]))
            c.execute("UPDATE refunds SET status='FAILED',failure_code=?,lease_until=0,"
                      "finished_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?", (failure_code, refund_id))
            emit(c, "refund.failed", refund_id, {"refund_id": refund_id, "order_id": row["order_id"],
                                                 "failure_code": failure_code})
        return refund_detail(c, refund_id)


def _release_lease(db, refund_id):
    with db.transaction() as c:
        c.execute("UPDATE refunds SET lease_until=0 WHERE id=? AND status='PENDING'", (refund_id,))
        return refund_detail(c, refund_id)


def _call_provider(db, provider, refund_id):
    with db.connection() as c:
        row = c.execute("SELECT order_id,amount_cents FROM refunds WHERE id=?", (refund_id,)).fetchone()
    try:
        # 外部调用放在事务外：不能拿着数据库写锁等网络。
        # 幂等键用退款单号，重试和接手都传同一个值，渠道只会退一次钱。
        result = provider.refund(refund_id, row["order_id"], row["amount_cents"])
    except ProviderTimeout:
        # 不知道钱退没退：保持 PENDING，释放租约让下一次重试立刻接手，绝不能当成失败。
        return _release_lease(db, refund_id)
    except ProviderDeclined as exc:
        return _finish_refund(db, refund_id, failure_code=exc.code)
    return _finish_refund(db, refund_id, provider_result=result)


def create_refund(db, provider, order_id, data):
    refund_id, _, finished = _start_refund(db, order_id, data)
    if finished is not None:
        return finished
    return _call_provider(db, provider, refund_id)


def recover_pending(db, provider, limit=50):
    """补偿任务：找出租约已过期的 PENDING 退款，用原幂等键再调一次渠道。"""
    now = now_epoch()
    with db.transaction() as c:
        rows = c.execute("SELECT id FROM refunds WHERE status='PENDING' AND lease_until<=? ORDER BY lease_until,id LIMIT ?",
                         (now, limit)).fetchall()
        for row in rows:
            c.execute("UPDATE refunds SET attempts=attempts+1,lease_until=? WHERE id=?",
                      (now + REFUND_LEASE_SECONDS, row["id"]))
    results = [_call_provider(db, provider, row["id"]) for row in rows]
    return {"checked": len(rows),
            "succeeded": sum(r["status"] == "SUCCEEDED" for r in results),
            "failed": sum(r["status"] == "FAILED" for r in results),
            "still_pending": sum(r["status"] == "PENDING" for r in results)}
