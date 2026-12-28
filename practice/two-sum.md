---
title: 两数之和（哈希）
track: backend
level: 简单
read: backend/notes/04-四道手写题.md#two_sum
---

在 `nums` 里找两个不同位置的数，加起来等于 `target`。返回两个下标，小的在前；没有就返回 `None`。测试里最多只有一组答案。

## 提示

边走边记住见过的数和位置。走到一个数时，查一查它需要的另一半有没有出现过。

## 起始代码

```python
def two_sum(nums: list[int], target: int):
    pass
```

## 测试

```python
case("两个 3", lambda: two_sum([3, 3], 6), (0, 1))
case("不能用同一个数两次", lambda: two_sum([3], 6), None)
case("有负数", lambda: two_sum([-4, 8, 1], -3), (0, 2))
case("没有答案", lambda: two_sum([1, 2, 4], 8), None)
case("空列表", lambda: two_sum([], 0), None)
```

## 参考答案

```python
def two_sum(nums: list[int], target: int):
    seen = {}
    for right, value in enumerate(nums):
        if target - value in seen:
            return seen[target - value], right
        seen[value] = right
    return None
```
