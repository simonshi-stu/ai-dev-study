-- v4: 真实业务里的重复、乱序、限购、部分退款和事件投递。旧数据不改写。

-- 1) 每人限购：限额挂在商品上，已购数量用计数表记录，条件 UPSERT 防止并发超买。
ALTER TABLE products ADD COLUMN per_customer_limit INTEGER
 CHECK(per_customer_limit IS NULL OR (typeof(per_customer_limit)='integer' AND per_customer_limit BETWEEN 1 AND 10000));
ALTER TABLE orders ADD COLUMN customer_id TEXT;
CREATE INDEX idx_orders_customer ON orders(customer_id) WHERE customer_id IS NOT NULL;
CREATE TABLE customer_product_purchases (
 customer_id TEXT NOT NULL,
 product_id INTEGER NOT NULL REFERENCES products(id),
 quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity>=0),
 PRIMARY KEY(customer_id,product_id)
);

-- 2) 库存流水增加 RETURN（退款退货入库）。SQLite 不能改 CHECK，只能重建表再恢复保护触发器。
CREATE TABLE stock_movements_v4 (
 id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id),
 delta INTEGER NOT NULL CHECK(typeof(delta)='integer' AND delta<>0),
 kind TEXT NOT NULL CHECK(kind IN ('ADJUST','SALE','CANCEL','RETURN')),
 reference TEXT NOT NULL, reason TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 UNIQUE(product_id,kind,reference)
);
INSERT INTO stock_movements_v4(id,product_id,delta,kind,reference,reason,created_at)
 SELECT id,product_id,delta,kind,reference,reason,created_at FROM stock_movements;
DROP TABLE stock_movements;
ALTER TABLE stock_movements_v4 RENAME TO stock_movements;
CREATE INDEX idx_movements_product ON stock_movements(product_id,id);
CREATE TRIGGER stock_movements_update_guard
BEFORE UPDATE ON stock_movements
BEGIN
 SELECT RAISE(ABORT, 'stock movements are append-only');
END;
CREATE TRIGGER stock_movements_delete_guard
BEFORE DELETE ON stock_movements
BEGIN
 SELECT RAISE(ABORT, 'stock movements are append-only');
END;

-- 3) 支付回调：按 event_id 去重；一个订单最多一笔入账。
CREATE TABLE order_payments (
 order_id TEXT PRIMARY KEY REFERENCES orders(id),
 status TEXT NOT NULL CHECK(status IN ('CAPTURED','REFUND_REQUIRED')),
 captured_cents INTEGER NOT NULL CHECK(typeof(captured_cents)='integer' AND captured_cents>0),
 refunded_cents INTEGER NOT NULL DEFAULT 0
  CHECK(typeof(refunded_cents)='integer' AND refunded_cents BETWEEN 0 AND captured_cents),
 captured_event_id TEXT NOT NULL UNIQUE,
 captured_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE payment_events (
 event_id TEXT PRIMARY KEY,
 order_id TEXT NOT NULL REFERENCES orders(id),
 event_type TEXT NOT NULL CHECK(event_type IN ('PAYMENT_CAPTURED','PAYMENT_FAILED')),
 amount_cents INTEGER NOT NULL CHECK(typeof(amount_cents)='integer' AND amount_cents>0),
 payload_hash TEXT NOT NULL,
 outcome TEXT NOT NULL CHECK(outcome IN ('CAPTURED','DUPLICATE_CAPTURE','CAPTURED_AFTER_CANCEL',
   'AMOUNT_MISMATCH','STALE_FAILURE','FAILURE_RECORDED')),
 received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX idx_payment_events_order ON payment_events(order_id);
CREATE TRIGGER payment_events_update_guard BEFORE UPDATE ON payment_events
BEGIN SELECT RAISE(ABORT, 'payment events are append-only'); END;
CREATE TRIGGER payment_events_delete_guard BEFORE DELETE ON payment_events
BEGIN SELECT RAISE(ABORT, 'payment events are append-only'); END;

-- 4) 部分退款：先记 PENDING 并预占金额，再调用支付渠道，最后落定成功或失败。
CREATE TABLE refunds (
 id TEXT PRIMARY KEY,
 request_key TEXT NOT NULL UNIQUE,
 request_hash TEXT NOT NULL,
 order_id TEXT NOT NULL REFERENCES order_payments(order_id),
 amount_cents INTEGER NOT NULL CHECK(typeof(amount_cents)='integer' AND amount_cents>0),
 reason TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('PENDING','SUCCEEDED','FAILED')),
 attempts INTEGER NOT NULL DEFAULT 1 CHECK(attempts>=1),
 lease_until INTEGER NOT NULL DEFAULT 0,
 failure_code TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 finished_at TEXT,
 CHECK((status='PENDING' AND finished_at IS NULL) OR (status<>'PENDING' AND finished_at IS NOT NULL))
);
CREATE INDEX idx_refunds_pending ON refunds(lease_until,id) WHERE status='PENDING';
CREATE TABLE refund_items (
 refund_id TEXT NOT NULL REFERENCES refunds(id),
 product_id INTEGER NOT NULL REFERENCES products(id),
 quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity BETWEEN 1 AND 10000),
 PRIMARY KEY(refund_id,product_id)
);
CREATE TRIGGER refund_status_guard BEFORE UPDATE OF status ON refunds
WHEN NEW.status<>OLD.status AND NOT(OLD.status='PENDING' AND NEW.status IN ('SUCCEEDED','FAILED'))
BEGIN SELECT RAISE(ABORT, 'invalid refund state transition'); END;
CREATE TRIGGER refund_identity_guard BEFORE UPDATE ON refunds
WHEN NEW.request_key<>OLD.request_key OR NEW.request_hash<>OLD.request_hash
 OR NEW.order_id<>OLD.order_id OR NEW.amount_cents<>OLD.amount_cents
BEGIN SELECT RAISE(ABORT, 'refund identity is immutable'); END;
CREATE TRIGGER refund_items_update_guard BEFORE UPDATE ON refund_items
BEGIN SELECT RAISE(ABORT, 'refund items are immutable'); END;
CREATE TRIGGER refund_items_delete_guard BEFORE DELETE ON refund_items
BEGIN SELECT RAISE(ABORT, 'refund items are immutable'); END;

-- 5) 事务性 outbox：业务变更和待发事件在同一个事务里提交；投递方用租约领取，至少投递一次。
CREATE TABLE outbox_events (
 id INTEGER PRIMARY KEY,
 event_id TEXT NOT NULL UNIQUE,
 event_type TEXT NOT NULL,
 aggregate_id TEXT NOT NULL,
 payload_json TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','DELIVERED','DEAD')),
 attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0),
 next_attempt_at INTEGER NOT NULL DEFAULT 0,
 lease_owner TEXT,
 lease_until INTEGER NOT NULL DEFAULT 0,
 last_error TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 delivered_at TEXT
);
CREATE INDEX idx_outbox_due ON outbox_events(next_attempt_at,id) WHERE status='PENDING';
CREATE TRIGGER outbox_identity_guard BEFORE UPDATE ON outbox_events
WHEN NEW.event_id<>OLD.event_id OR NEW.payload_json<>OLD.payload_json OR NEW.event_type<>OLD.event_type
BEGIN SELECT RAISE(ABORT, 'outbox payload is immutable'); END;
CREATE TRIGGER outbox_delete_guard BEFORE DELETE ON outbox_events
BEGIN SELECT RAISE(ABORT, 'outbox events are retained'); END;
