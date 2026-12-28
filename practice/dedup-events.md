---
title: 去掉重复投递的事件
track: data-lake
level: 中等
read: data-lake/notes/01-数据湖怎么工作.md#送来两次
---

每个事件是字典，有 `event_id`、`order_id`、`amount`、`arrived_at`。把事件分成三类，返回 `(accepted, duplicate, conflict)` 三个数量：

- `event_id` 第一次出现：接受
- `event_id` 出现过，除 `arrived_at` 外内容相同：重复
- `event_id` 出现过，但内容不同：冲突，不能覆盖原来的

## 提示

比较之前先去掉 `arrived_at`，因为重复投递时，到达时间本来就会变。不能按 `order_id` 去重，同一个订单的付款和退款是两件事。

## 起始代码

```python
def classify(events: list[dict]) -> tuple[int, int, int]:
    pass
```

## 测试

```python
def e(i, order, amount, at):
    return {"event_id": i, "order_id": order, "amount": amount, "arrived_at": at}


case("付款和退款都保留", lambda: classify([e("e1", "o1", 9900, 1), e("e2", "o1", -9900, 2)]), (2, 0, 0))
case("晚到的重复", lambda: classify([e("e1", "o1", 9900, 1), e("e1", "o1", 9900, 5)]), (1, 1, 0))
case("同一个编号，金额变了", lambda: classify([e("e1", "o1", 9900, 1), e("e1", "o1", 100, 2), e("e1", "o1", 9900, 3)]), (1, 1, 1))
case("空批次", lambda: classify([]), (0, 0, 0))
```

## 参考答案

```python
def classify(events: list[dict]) -> tuple[int, int, int]:
    seen, duplicate, conflict = {}, 0, 0
    for event in events:
        body = {k: v for k, v in event.items() if k != "arrived_at"}
        old = seen.setdefault(event["event_id"], body)
        if old is body:
            continue
        if old == body:
            duplicate += 1
        else:
            conflict += 1
    return len(seen), duplicate, conflict
```
