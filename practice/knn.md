---
title: 手写 KNN
track: ml
level: 简单
needs: numpy
read: ml/notes/07-手写代码.md#手写 KNN
---

给训练点 `X`，形状 (n, d)；类别 `y`，形状 (n,)；一个新点 `q`，形状 (d,)。用欧氏距离找最近的 `k` 个点，返回票数最多的类别。

测试里不会出现票数相同的情况。

## 提示

`X - q` 会自动用到每一行。按行求平方和得到 n 个距离，再用 `np.argsort` 取前 k 个下标。

## 起始代码

```python
import numpy as np


def knn(X, y, q, k):
    pass
```

## 测试

```python
X = np.array([[1, 2], [2, 3], [4, 4], [5, 3], [4, 1]])
y = np.array(["好评", "好评", "差评", "差评", "差评"])
case("K = 3", lambda: knn(X, y, np.array([2, 2]), 3), "好评")
case("K = 5", lambda: knn(X, y, np.array([2, 2]), 5), "差评")
case("K = 1", lambda: knn(X, y, np.array([5, 4]), 1), "差评")
```

## 参考答案

```python
import numpy as np
from collections import Counter


def knn(X, y, q, k):
    dist = ((X - q) ** 2).sum(axis=1)            # (n, d) - (d,)，按行求和 -> (n,)
    near = np.argsort(dist)[:k]                  # 开不开根号，名次都一样
    return Counter(y[near].tolist()).most_common(1)[0][0]
```
