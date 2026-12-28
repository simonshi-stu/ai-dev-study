---
title: 手算 AUC
track: ml
level: 中等
read: ml/notes/02-评估指标.md#AUC
---

`y` 是 0/1 答案，`s` 是模型分数。返回 AUC：随机挑一个正样本和一个负样本，正样本分数更高的概率。分数一样算半次。

保证正负样本都至少有一个。

## 提示

把每个正样本和每个负样本都比一次。赢了加 1，平手加 0.5，最后除以总对数。

## 起始代码

```python
def auc(y: list[int], s: list[float]) -> float:
    pass
```

## 测试

```python
case("全部排对", lambda: auc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]), 1.0)
case("有一对排错", lambda: auc([0, 0, 1, 1], [0.1, 0.4, 0.35, 0.8]), 0.75)
case("分数都一样", lambda: auc([0, 1, 1], [0.5, 0.5, 0.5]), 0.5)
case("全部排反", lambda: auc([1, 0], [0.1, 0.9]), 0.0)
```

## 参考答案

```python
def auc(y: list[int], s: list[float]) -> float:
    pos = [b for a, b in zip(y, s) if a == 1]
    neg = [b for a, b in zip(y, s) if a == 0]
    win = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return win / (len(pos) * len(neg))
```
