---
title: 第一个达到阈值的位置（二分）
track: backend
level: 简单
read: backend/notes/04-四道手写题.md#first_at_least
---

`nums` 从小到大排好。返回第一个 `>= threshold` 的下标；都不够大时返回列表长度。

要求 O(log n)，不能从头扫到尾。

## 提示

答案可能是最后一个数的后面，所以 `right` 从 `len(nums)` 开始。中间的数不够大，答案一定在它右边；够大时，它自己可能就是答案。

## 起始代码

```python
def first_at_least(nums: list[int], threshold: int) -> int:
    pass
```

## 测试

```python
case("有重复", lambda: first_at_least([1, 3, 3, 7], 3), 1)
case("空列表", lambda: first_at_least([], 2), 0)
case("都不够大", lambda: first_at_least([3, 3], 4), 2)
case("落在中间", lambda: first_at_least([1, 3, 7], 4), 2)


class Big:
    """一亿个数，只能按下标取，用来检查是不是二分。"""
    reads = 0

    def __len__(self):
        return 10 ** 8

    def __getitem__(self, i):
        Big.reads += 1
        if Big.reads > 100:
            raise RuntimeError("读了超过 100 次，不是二分")
        return i


case("一亿个数也很快", lambda: first_at_least(Big(), 12345678), 12345678)
```

## 参考答案

```python
def first_at_least(nums: list[int], threshold: int) -> int:
    left, right = 0, len(nums)
    while left < right:
        mid = (left + right) // 2
        if nums[mid] < threshold:
            left = mid + 1
        else:
            right = mid
    return left
```
