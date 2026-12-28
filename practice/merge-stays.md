---
title: 合并重叠的住宿区间（排序）
track: backend
level: 中等
read: backend/notes/04-四道手写题.md#merge_stays
---

每段住宿是 `(入住日, 退房日)`。合并有重叠的区间，按入住日排好返回。

退房当天别人可以入住，所以 `(1, 3)` 和 `(3, 5)` 不合并。入住日不早于退房日时，抛出 `ValueError`。

## 提示

先按入住日排序，只和结果里最后一段比较。合并时，结束日取两段里较晚的。

## 起始代码

```python
def merge_stays(stays: list[tuple[int, int]]) -> list[tuple[int, int]]:
    pass
```

## 测试

```python
case("相接不合并", lambda: merge_stays([(1, 3), (3, 5)]), [(1, 3), (3, 5)])
case("连着重叠，顺序打乱", lambda: merge_stays([(6, 8), (2, 7), (1, 3)]), [(1, 8)])
case("大区间包住小区间", lambda: merge_stays([(1, 8), (2, 4), (7, 9), (11, 12)]), [(1, 9), (11, 12)])
case("空列表", lambda: merge_stays([]), [])
raises("一晚都没住", ValueError, lambda: merge_stays([(2, 2)]))
```

## 参考答案

```python
def merge_stays(stays: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out = []
    for start, end in sorted(stays):
        if start >= end:
            raise ValueError("入住日必须早于退房日")
        if out and start < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out
```
