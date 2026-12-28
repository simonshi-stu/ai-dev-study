---
title: 手写 Logistic Regression
track: ml
level: 中等
needs: numpy
read: ml/notes/07-手写代码.md#Logistic Regression
---

给 `X`，形状 (n, d)，和 0/1 答案 `y`，形状 (n,)。从 `w = 0`、`b = 0` 开始做 `steps` 次 gradient descent（梯度下降），返回 `(w, b)`。

loss 是平均的 cross-entropy（交叉熵）。

## 提示

每一步：`p = sigmoid(X @ w + b)`，误差是 `p - y`。w 的梯度是 `X.T @ 误差 / n`，b 的梯度是误差的平均值。先算好两个梯度，再更新。

## 起始代码

```python
import numpy as np


def train(X, y, lr=0.5, steps=1000):
    pass
```

## 测试

```python
X = np.array([[1.], [2.], [3.], [5.], [6.], [7.]])
y = np.array([0, 0, 0, 1, 1, 1])
case("走一步", lambda: train(X, y, lr=0.5, steps=1), ([0.5], 0.0))


def predict():
    w, b = train(X, y, steps=5000)
    return ((X @ w + b) > 0).astype(int)


case("训练后全部分对", predict, [0, 0, 0, 1, 1, 1])
case("w 的形状", lambda: np.shape(train(X, y, steps=3)[0]), (1,))
```

## 参考答案

```python
import numpy as np


def train(X, y, lr=0.5, steps=1000):
    n, d = X.shape
    w, b = np.zeros(d), 0.0
    for _ in range(steps):
        p = 1 / (1 + np.exp(-(X @ w + b)))
        err = p - y
        w = w - lr * X.T @ err / n
        b = b - lr * err.mean()
    return w, b
```
