"""按 v1 版本的写法造一笔旧订单，供迁移测试和演示使用。

新版 place_order 会写 v4 才有的列和表，不能拿来伪造旧库；这里只用 v1 存在的表，
写法与当时的代码相同（整单事务、条件扣库存、SALE 流水、订单哈希只含商品列表）。
"""
import hashlib
import json
from uuid import uuid4

from app import service


def place_v1_order(db, request_key, product_id, quantity):
    items = [{"product_id": product_id, "quantity": quantity}]
    digest = hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()
    order_id = uuid4().hex
    with db.transaction() as c:
        price = c.execute("SELECT price_cents FROM products WHERE id=?", (product_id,)).fetchone()[0]
        c.execute("INSERT INTO orders(id,request_key,request_hash,status,total_cents) VALUES(?,?,?,'PLACED',?)",
                  (order_id, request_key, digest, price * quantity))
        updated = c.execute("UPDATE inventory SET available=available-? WHERE product_id=? AND available>=?",
                            (quantity, product_id, quantity))
        assert updated.rowcount == 1, "legacy fixture needs enough stock"
        c.execute("INSERT INTO order_items VALUES(?,?,?,?)", (order_id, product_id, quantity, price))
        c.execute("INSERT INTO stock_movements(product_id,delta,kind,reference,reason) "
                  "VALUES(?,?,'SALE',?,'订单占用可售库存')", (product_id, -quantity, order_id))
        return service.order_detail(c, order_id)
