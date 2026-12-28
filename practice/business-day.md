---
title: 按上海的业务日汇总净额
track: data-lake
level: 中等
read: data-lake/notes/01-数据湖怎么工作.md#算在哪天
---

每行是 `(UTC 时间, 类型, 金额)`，例如 `("2026-01-07T16:30:00", "payment", 5000)`。时间换成上海时间（UTC+8）后取日期，付款加、退款减。

返回 `{日期字符串: 净额}`。

## 提示

`datetime.fromisoformat` 可以读时间，加上 `timedelta(hours=8)` 就是上海时间。UTC 16:30 已经是上海的第二天。

## 起始代码

```python
from datetime import datetime, timedelta


def daily_net(rows: list[tuple[str, str, int]]) -> dict[str, int]:
    pass
```

## 测试

```python
case("UTC 下午是上海第二天", lambda: daily_net([("2026-01-07T16:30:00", "payment", 5000)]), {"2026-01-08": 5000})
case("正好 16 点", lambda: daily_net([("2026-01-07T15:59:59", "payment", 1), ("2026-01-07T16:00:00", "payment", 2)]), {"2026-01-07": 1, "2026-01-08": 2})
case("退款记在发生那天", lambda: daily_net([("2026-01-07T02:00:00", "payment", 9900), ("2026-01-08T02:00:00", "payment", 5000), ("2026-01-08T03:00:00", "refund", 9900)]), {"2026-01-07": 9900, "2026-01-08": -4900})
```

## 参考答案

```python
from datetime import datetime, timedelta


def daily_net(rows: list[tuple[str, str, int]]) -> dict[str, int]:
    out = {}
    for time, kind, amount in rows:
        day = (datetime.fromisoformat(time) + timedelta(hours=8)).date().isoformat()
        out[day] = out.get(day, 0) + (amount if kind == "payment" else -amount)
    return out
```
