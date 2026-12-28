---
title: 重试时不重复下单（幂等键）
track: backend
level: 中等
read: backend/notes/01-下单和订房的六个问题.md#换键再买
---

客户端超时后会用同一个 `key` 重试。请补全 `Shop.order(key, sku, qty)`，返回 `(状态码, 内容)`：

- 新的 key，库存够：扣库存，返回 `(201, 订单号)`，订单号从 1 开始
- 同一个 key、内容也相同：不再扣库存，返回 `(200, 原来的订单号)`
- 同一个 key、内容不同：返回 `(409, "幂等键冲突")`
- 新的 key，库存不够：返回 `(409, "库存不足")`，不记录这个 key

## 提示

先查 key，再查库存。要存下“key → 请求内容和订单号”，才能分清是重试，还是误用了同一个 key。真实数据库里，这几步要放进一个事务，并给 key 加唯一约束。

## 起始代码

```python
class Shop:
    def __init__(self, stock: dict[str, int]):
        self.stock = dict(stock)

    def order(self, key: str, sku: str, qty: int):
        pass
```

## 测试

```python
def play(stock, *calls):
    shop = Shop({"杯子": stock})
    return [shop.order(k, "杯子", q) for k, q in calls], shop.stock["杯子"]


case("重试只扣一次", lambda: play(5, ("k1", 2), ("k1", 2)), ([(201, 1), (200, 1)], 3))
case("同一个 key 换了数量", lambda: play(5, ("k1", 2), ("k1", 3)), ([(201, 1), (409, "幂等键冲突")], 3))
case("库存不足不扣", lambda: play(1, ("k1", 2)), ([(409, "库存不足")], 1))
case("失败的 key 可以再用", lambda: play(1, ("k1", 2), ("k1", 1)), ([(409, "库存不足"), (201, 1)], 0))
case("卖完后重试仍返回原订单", lambda: play(2, ("k1", 2), ("k1", 2)), ([(201, 1), (200, 1)], 0))
```

## 参考答案

```python
class Shop:
    def __init__(self, stock: dict[str, int]):
        self.stock = dict(stock)
        self.done = {}                       # key -> (请求内容, 订单号)

    def order(self, key: str, sku: str, qty: int):
        if key in self.done:
            request, number = self.done[key]
            return (200, number) if request == (sku, qty) else (409, "幂等键冲突")
        if self.stock.get(sku, 0) < qty:
            return 409, "库存不足"
        self.stock[sku] -= qty
        self.done[key] = ((sku, qty), len(self.done) + 1)
        return 201, len(self.done)
```
