---
title: 手写带 mask 的 attention
track: llm
level: 中等
needs: numpy
read: ml/notes/12-注意力手算-QKV和形状.md
---

`Q`、`K`、`V` 的形状都是 (T, d)。第 i 个 token 只能看 0 到 i。

返回 `(输出, 权重)`，形状分别是 (T, d) 和 (T, T)。

## 提示

两两点积 → 除以 √d → 看不到的位置换成很小的数 → softmax → 对 V 加权求和。`np.tril` 可以做出左下角的 mask。

## 起始代码

```python
import numpy as np


def attention(Q, K, V):
    pass
```

## 测试

```python
X = np.array([[1., 0.], [0., 1.], [1., 1.]])
case("权重", lambda: attention(X, X, X)[1], [[1, 0, 0], [0.33023, 0.66977, 0], [0.24826, 0.24826, 0.50349]])
case("输出", lambda: attention(X, X, X)[0], [[1, 0], [0.33023, 0.66977], [0.75174, 0.75174]])


def peek():
    Y = X.copy()
    Y[2] = 99                      # 只改最后一个 token
    return np.allclose(attention(X, X, X)[0][:2], attention(Y, Y, Y)[0][:2])


case("前面的 token 看不到后面", peek, True)
```

## 参考答案

```python
import numpy as np


def attention(Q, K, V):
    T, d = Q.shape
    score = Q @ K.T / np.sqrt(d)                       # (T, T)
    score = np.where(np.tril(np.ones((T, T), dtype=bool)), score, -1e9)
    e = np.exp(score - score.max(axis=-1, keepdims=True))
    w = e / e.sum(axis=-1, keepdims=True)
    return w @ V, w
```
