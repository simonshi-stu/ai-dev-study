"""业务层：HTTP 和数据库之间的事务边界。金额统一为人民币分。"""
import hashlib
import json
from uuid import uuid4


class BusinessError(Exception):
    def __init__(self, status, code, message, retry_after=None):
        self.status, self.code, self.message = status, code, message
        self.retry_after = retry_after


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def emit(c, event_type, aggregate_id, payload):
    """在调用方的事务里写一条待投递事件。

    event_id 由事件类型和业务主键决定，同一件事最多一条；业务回滚时事件一起回滚，
    业务提交时事件一定在库里，不会出现"订单成功了但消息丢了"。
    """
    event_id = f"{event_type}:{aggregate_id}"
    c.execute("INSERT INTO outbox_events(event_id,event_type,aggregate_id,payload_json) VALUES(?,?,?,?) "
              "ON CONFLICT(event_id) DO NOTHING",
              (event_id, event_type, aggregate_id, canonical(payload)))
    return event_id


def _count_purchase(c, customer_id, product, quantity):
    """条件 UPSERT：已购数量加上本次不超过限额才写入，否则一行都不改。

    不能先 SELECT 已购数量再判断：两个并发请求会读到同一个旧值然后都通过。
    """
    limit = product["per_customer_limit"]
    if limit is not None and customer_id is None:
        raise BusinessError(422, "CUSTOMER_REQUIRED", "限购商品下单必须提供 customer_id")
    if customer_id is None:
        return
    ceiling = limit if limit is not None else 1 << 62
    if quantity > ceiling:
        raise BusinessError(409, "PURCHASE_LIMIT_EXCEEDED", "超过每人限购数量，整单未创建")
    cursor = c.execute(
        "INSERT INTO customer_product_purchases(customer_id,product_id,quantity) VALUES(?,?,?) "
        "ON CONFLICT(customer_id,product_id) DO UPDATE SET quantity=quantity+excluded.quantity "
        "WHERE quantity+excluded.quantity<=?",
        (customer_id, product["id"], quantity, ceiling))
    if cursor.rowcount != 1:
        raise BusinessError(409, "PURCHASE_LIMIT_EXCEEDED", "超过每人限购数量，整单未创建")


def set_purchase_limit(db, product_id, limit):
    with db.transaction() as c:
        require_product(c, product_id)
        c.execute("UPDATE products SET per_customer_limit=? WHERE id=?", (limit, product_id))
        return require_product(c, product_id)


def require_product(c, product_id, active=False):
    row = c.execute("SELECT p.*,i.available FROM products p JOIN inventory i ON i.product_id=p.id WHERE p.id=?",
                    (product_id,)).fetchone()
    if row is None:
        raise BusinessError(404, "PRODUCT_NOT_FOUND", "商品不存在")
    if active and not row["active"]:
        raise BusinessError(409, "PRODUCT_INACTIVE", "商品已下架")
    return dict(row)


def create_product(db, data):
    with db.transaction() as c:
        cursor = c.execute("INSERT INTO products(sku,name,price_cents) VALUES(?,?,?)",
                           (data.sku, data.name, data.price_cents))
        c.execute("INSERT INTO inventory(product_id) VALUES(?)", (cursor.lastrowid,))
        return require_product(c, cursor.lastrowid)


def list_products(db, limit, offset):
    with db.connection() as c:
        return [dict(row) for row in c.execute(
            "SELECT p.*,i.available FROM products p JOIN inventory i ON i.product_id=p.id ORDER BY p.id LIMIT ? OFFSET ?",
            (limit, offset))]


def update_product(db, product_id, data=None):
    with db.transaction() as c:
        require_product(c, product_id)
        if data is None:  # 删除即下架，保留订单引用与审计链。
            c.execute("UPDATE products SET active=0 WHERE id=?", (product_id,))
        else:
            c.execute("UPDATE products SET name=?,price_cents=? WHERE id=?",
                      (data.name, data.price_cents, product_id))
        return require_product(c, product_id)


def adjust_stock(db, product_id, data):
    with db.transaction() as c:
        require_product(c, product_id)
        old = c.execute("SELECT * FROM stock_movements WHERE product_id=? AND kind='ADJUST' AND reference=?",
                        (product_id, data.request_key)).fetchone()
        if old:
            if old["delta"] != data.delta or old["reason"] != data.reason:
                raise BusinessError(409, "IDEMPOTENCY_CONFLICT", "同一幂等键对应不同库存调整")
            return dict(old)
        updated = c.execute("UPDATE inventory SET available=available+? WHERE product_id=? AND available+? BETWEEN 0 AND 1000000000",
                            (data.delta, product_id, data.delta))
        if updated.rowcount != 1:
            raise BusinessError(409, "INVALID_STOCK", "调整后库存不足或超过上限")
        cursor = c.execute("INSERT INTO stock_movements(product_id,delta,kind,reference,reason) VALUES(?,?,'ADJUST',?,?)",
                           (product_id, data.delta, data.request_key, data.reason))
        return dict(c.execute("SELECT * FROM stock_movements WHERE id=?", (cursor.lastrowid,)).fetchone())


def order_detail(c, order_id):
    row = c.execute("SELECT id,status,total_cents,created_at FROM orders WHERE id=?", (order_id,)).fetchone()
    if row is None:
        raise BusinessError(404, "ORDER_NOT_FOUND", "订单不存在")
    result = dict(row)
    result["items"] = [dict(item) for item in c.execute(
        "SELECT product_id,quantity,unit_price_cents FROM order_items WHERE order_id=? ORDER BY product_id", (order_id,))]
    return result


def place_order(db, data):
    items = sorted((item.model_dump() for item in data.items), key=lambda item: item["product_id"])
    customer_id = getattr(data, "customer_id", None)
    # 不带 customer_id 时沿用 v3 的哈希，老客户端的重试结果不变。
    hashed = items if customer_id is None else {"customer_id": customer_id, "items": items}
    digest = hashlib.sha256(json.dumps(hashed, sort_keys=True).encode()).hexdigest()
    with db.transaction() as c:
        old = c.execute("SELECT id,request_hash FROM orders WHERE request_key=?", (data.request_key,)).fetchone()
        if old:
            if old["request_hash"] != digest:
                raise BusinessError(409, "IDEMPOTENCY_CONFLICT", "同一幂等键对应不同订单")
            return order_detail(c, old["id"])
        order_id = uuid4().hex
        c.execute("INSERT INTO orders(id,request_key,request_hash,status,total_cents,customer_id) "
                  "VALUES(?,?,?,'PLACED',0,?)", (order_id, data.request_key, digest, customer_id))
        total = 0
        for item in items:
            product_id, quantity = item["product_id"], item["quantity"]
            product = require_product(c, product_id, active=True)
            # 条件扣减：不能把先查询的库存当作并发安全保证。
            updated = c.execute("UPDATE inventory SET available=available-? WHERE product_id=? AND available>=?",
                                (quantity, product_id, quantity))
            if updated.rowcount != 1:
                raise BusinessError(409, "INSUFFICIENT_STOCK", "库存不足，整单未创建")
            _count_purchase(c, customer_id, product, quantity)
            price = product["price_cents"]
            total += price * quantity
            c.execute("INSERT INTO order_items VALUES(?,?,?,?)", (order_id, product_id, quantity, price))
            c.execute("INSERT INTO stock_movements(product_id,delta,kind,reference,reason) VALUES(?,?,'SALE',?,'订单占用可售库存')",
                      (product_id, -quantity, order_id))
        c.execute("UPDATE orders SET total_cents=? WHERE id=?", (total, order_id))
        emit(c, "order.placed", order_id, {"order_id": order_id, "total_cents": total,
                                           "customer_id": customer_id, "items": items})
        return order_detail(c, order_id)


def transition_order(db, order_id, target):
    if target not in ("CANCELLED", "FULFILLED"):
        raise ValueError("unsupported transition")
    with db.transaction() as c:
        order = order_detail(c, order_id)
        if order["status"] == target:
            return order
        if order["status"] != "PLACED":
            raise BusinessError(409, "INVALID_ORDER_STATE", "当前订单状态不能执行此操作")
        if target == "CANCELLED":
            payment = c.execute("SELECT * FROM order_payments WHERE order_id=?", (order_id,)).fetchone()
            if payment is not None and payment["refunded_cents"] < payment["captured_cents"]:
                raise BusinessError(409, "PAID_ORDER_REQUIRES_REFUND", "订单已付款，请先全额退款再取消")
            customer_id = c.execute("SELECT customer_id FROM orders WHERE id=?", (order_id,)).fetchone()[0]
            for item in order["items"]:
                product_id, quantity = item["product_id"], item["quantity"]
                updated = c.execute("UPDATE inventory SET available=available+? WHERE product_id=? AND available+?<=1000000000",
                                    (quantity, product_id, quantity))
                if updated.rowcount != 1:
                    raise BusinessError(409, "INVALID_STOCK", "返还后库存超过上限")
                c.execute("INSERT INTO stock_movements(product_id,delta,kind,reference,reason) VALUES(?,?,'CANCEL',?,'取消订单返还库存')",
                          (product_id, quantity, order_id))
                if customer_id is not None:  # 取消后限购额度还给顾客
                    released = c.execute("UPDATE customer_product_purchases SET quantity=quantity-? "
                                         "WHERE customer_id=? AND product_id=? AND quantity>=?",
                                         (quantity, customer_id, product_id, quantity))
                    if released.rowcount != 1:
                        raise BusinessError(409, "PURCHASE_COUNTER_MISMATCH", "限购计数与订单不一致，拒绝取消")
        c.execute("UPDATE orders SET status=? WHERE id=? AND status='PLACED'", (target, order_id))
        emit(c, "order." + target.lower(), order_id, {"order_id": order_id, "status": target})
        return order_detail(c, order_id)


def check_integrity(db, limit):
    """只读核对，不猜测哪一边正确，不自动修复资金/库存数据。"""
    stock_query = """
        SELECT p.id AS product_id,p.sku,i.available,
               COALESCE(SUM(m.delta),0) AS ledger_available
        FROM products p
        LEFT JOIN inventory i ON i.product_id=p.id
        LEFT JOIN stock_movements m ON m.product_id=p.id
        GROUP BY p.id,p.sku,i.available
        HAVING i.available IS NULL OR i.available<>COALESCE(SUM(m.delta),0)
    """
    order_query = """
        SELECT o.id AS order_id,o.total_cents,
               COALESCE(SUM(CAST(i.quantity AS BIGINT)*i.unit_price_cents),0) AS item_total_cents,
               COUNT(i.product_id) AS item_count
        FROM orders o LEFT JOIN order_items i ON i.order_id=o.id
        GROUP BY o.id,o.total_cents
        HAVING COUNT(i.product_id)=0 OR o.total_cents<>COALESCE(SUM(CAST(i.quantity AS BIGINT)*i.unit_price_cents),0)
    """
    # Balance agreement alone cannot prove that a movement belongs to the
    # matching order or stock reservation. Every held or settled item consumes
    # available stock once; only expired holds and cancelled orders return it.
    # Also detect orphan/extra movements, including balanced bad imports.
    # All three reconciliations run inside the same read-only snapshot below.
    ledger_query = """
        WITH expected AS (
            SELECT i.order_id,i.product_id,'SALE' AS kind,
                   -CAST(i.quantity AS BIGINT) AS expected_delta
            FROM order_items i
            UNION ALL
            SELECT i.order_id,i.product_id,'CANCEL' AS kind,
                   CAST(i.quantity AS BIGINT) AS expected_delta
            FROM order_items i JOIN orders o ON o.id=i.order_id
            WHERE o.status='CANCELLED'
            UNION ALL
            SELECT h.id,h.product_id,'SALE',-CAST(h.quantity AS BIGINT)
            FROM stock_reservations h WHERE h.state IN ('HELD','EXPIRED')
            UNION ALL
            SELECT h.id,h.product_id,'CANCEL',CAST(h.quantity AS BIGINT)
            FROM stock_reservations h WHERE h.state='EXPIRED'
            UNION ALL
            SELECT r.id,ri.product_id,'RETURN',CAST(ri.quantity AS BIGINT)
            FROM refund_items ri JOIN refunds r ON r.id=ri.refund_id WHERE r.status='SUCCEEDED'
        )
        SELECT e.order_id,e.product_id,e.kind,e.expected_delta,
               m.delta AS actual_delta
        FROM expected e LEFT JOIN stock_movements m
          ON m.product_id=e.product_id AND m.kind=e.kind AND m.reference=e.order_id
        WHERE m.id IS NULL OR m.delta<>e.expected_delta
        UNION ALL
        SELECT m.reference AS order_id,m.product_id,m.kind,
               CAST(NULL AS BIGINT) AS expected_delta,m.delta AS actual_delta
        FROM stock_movements m LEFT JOIN expected e
          ON e.product_id=m.product_id AND e.kind=m.kind AND e.order_id=m.reference
        WHERE m.kind IN ('SALE','CANCEL','RETURN') AND e.order_id IS NULL
    """
    # v4 业务核对：限购计数、退款预占金额、退货数量。
    business_query = """
        SELECT 'PURCHASE_COUNTER' AS "check", k.customer_id || '/' || k.product_id AS reference,
               COALESCE(o.quantity,0) AS expected, COALESCE(p.quantity,0) AS actual
        FROM (SELECT customer_id,product_id FROM customer_product_purchases
              UNION SELECT o.customer_id,i.product_id FROM orders o JOIN order_items i ON i.order_id=o.id
              WHERE o.customer_id IS NOT NULL) k
        LEFT JOIN customer_product_purchases p ON p.customer_id=k.customer_id AND p.product_id=k.product_id
        LEFT JOIN (SELECT o.customer_id,i.product_id,SUM(i.quantity) AS quantity
                   FROM orders o JOIN order_items i ON i.order_id=o.id
                   WHERE o.customer_id IS NOT NULL AND o.status<>'CANCELLED'
                   GROUP BY o.customer_id,i.product_id) o
          ON o.customer_id=k.customer_id AND o.product_id=k.product_id
        WHERE COALESCE(o.quantity,0)<>COALESCE(p.quantity,0)
        UNION ALL
        SELECT 'REFUND_TOTAL',p.order_id,COALESCE(SUM(r.amount_cents),0),p.refunded_cents
        FROM order_payments p LEFT JOIN refunds r ON r.order_id=p.order_id AND r.status IN ('PENDING','SUCCEEDED')
        GROUP BY p.order_id,p.refunded_cents
        HAVING COALESCE(SUM(r.amount_cents),0)<>p.refunded_cents
        UNION ALL
        SELECT 'RETURN_QUANTITY',r.order_id || '/' || ri.product_id,MAX(i.quantity),SUM(ri.quantity)
        FROM refund_items ri JOIN refunds r ON r.id=ri.refund_id AND r.status IN ('PENDING','SUCCEEDED')
        LEFT JOIN order_items i ON i.order_id=r.order_id AND i.product_id=ri.product_id
        GROUP BY r.order_id,ri.product_id
        HAVING MAX(i.quantity) IS NULL OR SUM(ri.quantity)>MAX(i.quantity)
    """
    with db.read_snapshot() as c:
        products = c.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        orders = c.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        stock_count = c.execute("SELECT COUNT(*) FROM (" + stock_query + ") AS stock_mismatches").fetchone()[0]
        order_count = c.execute("SELECT COUNT(*) FROM (" + order_query + ") AS order_mismatches").fetchone()[0]
        ledger_count = c.execute("SELECT COUNT(*) FROM (" + ledger_query + ") AS ledger_mismatches").fetchone()[0]
        stocks = [dict(row) for row in c.execute(stock_query + " ORDER BY p.id LIMIT ?", (limit,))]
        amounts = [dict(row) for row in c.execute(order_query + " ORDER BY o.id LIMIT ?", (limit,))]
        ledger = [dict(row) for row in c.execute(
            "SELECT * FROM (" + ledger_query + ") AS ledger_mismatches ORDER BY order_id,product_id,kind LIMIT ?", (limit,))]
        business_count = c.execute("SELECT COUNT(*) FROM (" + business_query + ") AS b").fetchone()[0]
        business = [dict(row) for row in c.execute(
            "SELECT * FROM (" + business_query + ") AS b ORDER BY 1,2 LIMIT ?", (limit,))]
        return {
            "healthy": stock_count == 0 and order_count == 0 and ledger_count == 0 and business_count == 0,
            "products_checked": products, "orders_checked": orders,
            "stock_mismatch_count": stock_count, "order_mismatch_count": order_count,
            "stock_mismatches": stocks, "order_mismatches": amounts,
            "ledger_mismatch_count": ledger_count, "ledger_mismatches": ledger,
            "business_mismatch_count": business_count, "business_mismatches": business,
            "truncated": stock_count > limit or order_count > limit or ledger_count > limit or business_count > limit,
        }

