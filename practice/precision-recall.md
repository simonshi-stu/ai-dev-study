---
title: 手算 Precision、Recall 和 F1
track: ml
level: 简单
read: ml/notes/02-评估指标.md#Precision、Recall
---

`y` 是正确答案，`p` 是预测，都只有 0 和 1。返回 `(precision, recall, f1)`。

分母是 0 时，这一项返回 `0.0`。

## 提示

先数三个数：TP（猜 1 且对）、FP（猜 1 但错）、FN（是 1 却没猜到）。Precision 看“猜的有多准”，Recall 看“该找的找到多少”。

## 起始代码

```python
def prf(y: list[int], p: list[int]) -> tuple[float, float, float]:
    pass
```

## 测试

```python
case("有对有错", lambda: prf([1, 1, 1, 0, 0], [1, 1, 0, 1, 0]), (2 / 3, 2 / 3, 2 / 3))
case("猜得准但漏得多", lambda: prf([1, 1, 1, 1], [1, 0, 0, 0]), (1.0, 0.25, 0.4))
case("一个都没猜", lambda: prf([1, 0], [0, 0]), (0.0, 0.0, 0.0))
case("全对", lambda: prf([1, 0], [1, 0]), (1.0, 1.0, 1.0))
```

## 参考答案

```python
def prf(y: list[int], p: list[int]) -> tuple[float, float, float]:
    tp = sum(a == 1 and b == 1 for a, b in zip(y, p))
    precision = tp / sum(p) if sum(p) else 0.0     # sum(p) = TP + FP
    recall = tp / sum(y) if sum(y) else 0.0        # sum(y) = TP + FN
    f1 = 2 * precision * recall / (precision + recall) if tp else 0.0
    return precision, recall, f1
```
