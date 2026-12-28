---
title: 执行工具前检查参数
track: agent
level: 中等
read: agent/notes/01-Agent怎么工作.md#Function calling（
---

模型返回的参数不能直接相信。`schema` 写明每个参数的类型，例如 `{"order_id": str, "qty": int}`，全部必填。

返回问题列表，没有问题就返回空列表。按这个顺序和写法：

1. 按 schema 的顺序：`"缺少 qty"` 或 `"qty 类型不对"`
2. 按参数的顺序，多出来的：`"多余 xxx"`

## 提示

`True` 在 Python 里也算 `int`，但模型给出 `true` 时不能当成数量。用 `type(v) is not t` 可以挡住。

## 起始代码

```python
def check_args(schema: dict, args: dict) -> list[str]:
    pass
```

## 测试

```python
S = {"order_id": str, "qty": int}
case("没有问题", lambda: check_args(S, {"order_id": "A7", "qty": 2}), [])
case("缺少参数", lambda: check_args(S, {"order_id": "A7"}), ["缺少 qty"])
case("类型不对，还多了一个", lambda: check_args(S, {"order_id": 7, "qty": 2, "sql": "DROP"}), ["order_id 类型不对", "多余 sql"])
case("true 不是数量", lambda: check_args(S, {"order_id": "A7", "qty": True}), ["qty 类型不对"])
```

## 参考答案

```python
def check_args(schema: dict, args: dict) -> list[str]:
    bad = []
    for name, t in schema.items():
        if name not in args:
            bad.append(f"缺少 {name}")
        elif type(args[name]) is not t:
            bad.append(f"{name} 类型不对")
    return bad + [f"多余 {name}" for name in args if name not in schema]
```
