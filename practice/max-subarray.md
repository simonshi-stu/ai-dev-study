---
title: 最大子数组和（动态规划）
track: backend
level: 中等
read: ml/notes/07-手写代码.md#最大子数组和
---

返回 `a` 里连续一段的最大和，至少选一个数。

## 提示

对每个数问一次：接在前面后面，还是自己重新开始？取大的，再更新见过的最大值。

## 起始代码

```python
def max_subarray(a: list[int]) -> int:
    pass
```

## 测试

```python
case("有正有负", lambda: max_subarray([-2, 1, -3, 4, -1, 2, 1, -5, 4]), 6)
case("全是负数", lambda: max_subarray([-3, -1, -2]), -1)
case("只有一个", lambda: max_subarray([5]), 5)
```

## 参考答案

```python
def max_subarray(a: list[int]) -> int:
    cur = best = a[0]
    for x in a[1:]:
        cur = max(x, cur + x)
        best = max(best, cur)
    return best
```
