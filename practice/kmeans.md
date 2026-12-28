---
title: 手写 K-means
track: ml
level: 中等
needs: numpy
read: ml/notes/07-手写代码.md#手写 K-means
---

给点 `X`，形状 (n, d)；起始中心 `C`，形状 (k, d)。重复“分组、求平均”，直到中心不变。

返回 `(label, C)`：每个点的组号，和最后的中心。某一组没有点时，保留旧中心。

## 提示

`X[:, None, :] - C[None, :, :]` 的形状是 (n, k, d)。对最后一维求平方和，得到“点 × 中心”的距离表。不要直接修改传进来的 `C`。

## 起始代码

```python
import numpy as np


def kmeans(X, C):
    pass
```

## 测试

```python
X = np.array([[1., 1.], [1., 2.], [2., 1.], [8., 8.], [9., 8.]])
case("两个起点很近", lambda: kmeans(X, X[[0, 1]].copy())[0], [0, 0, 0, 1, 1])
case("最后的中心", lambda: kmeans(X, X[[0, 1]].copy())[1], [[4 / 3, 4 / 3], [8.5, 8.0]])
case("空组保留旧中心", lambda: kmeans(X[:3], np.array([[1., 1.], [99., 99.]]))[1], [[4 / 3, 4 / 3], [99., 99.]])
```

## 参考答案

```python
import numpy as np


def kmeans(X, C):
    while True:
        dist = ((X[:, None, :] - C[None, :, :]) ** 2).sum(axis=2)   # (n, k)
        label = dist.argmin(axis=1)                                 # (n,)
        new = C.copy()
        for j in range(len(C)):
            if (label == j).any():
                new[j] = X[label == j].mean(axis=0)
        if np.allclose(new, C):
            return label, new
        C = new
```
