---
title: 计算 hit@k 和 MRR
track: rag
level: 简单
read: rag/notes/01-RAG怎么工作.md#hit@k
---

`gold[i]` 是第 i 题的正确文段，`found[i]` 是检索结果，从好到差。返回 `(hit@k, MRR)`。

hit@k 是正确文段进入前 k 名的比例。MRR 是 `1 / 名次` 的平均值，前 k 名没有就算 0。

## 提示

先算每题的名次，没找到记为 0，再分别求两个平均值。

## 起始代码

```python
def evaluate(gold: list[int], found: list[list[int]], k: int) -> tuple[float, float]:
    pass
```

## 测试

```python
case("找到 2 题", lambda: evaluate([0, 2, 1], [[0, 1], [1, 0], [2, 1]], 2), (2 / 3, 0.5))
case("k 变小", lambda: evaluate([0, 2, 1], [[0, 1], [1, 0], [2, 1]], 1), (1 / 3, 1 / 3))
case("都没找到", lambda: evaluate([9], [[1, 2, 3]], 3), (0.0, 0.0))
```

## 参考答案

```python
def evaluate(gold: list[int], found: list[list[int]], k: int) -> tuple[float, float]:
    rank = [f[:k].index(g) + 1 if g in f[:k] else 0 for g, f in zip(gold, found)]
    n = len(gold)
    return sum(r > 0 for r in rank) / n, sum(1 / r for r in rank if r) / n
```
