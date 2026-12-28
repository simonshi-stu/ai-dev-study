---
title: 两层网络走一步反向传播
track: llm
level: 困难
needs: numpy
read: ml/notes/05-神经网络.md#backpropagation
---

网络是 `h = ReLU(W1 @ x)`，`y = W2 @ h`，loss 是 `0.5 × (y - t)²`。

形状：`x` (2, 1)，`W1` (2, 2)，`W2` (1, 2)，`t` 是一个数。返回 `(dW1, dW2)`，也就是 loss 对两个权重的梯度。

## 提示

从后往前：`dy = y - t` → `dW2 = dy × h.T` → `dh = W2.T × dy` → 经过 ReLU，`z > 0` 的才放行 → `dW1 = dz @ x.T`。梯度的形状和权重一样。

## 起始代码

```python
import numpy as np


def grads(x, W1, W2, t):
    pass
```

## 测试

```python
x = np.array([[1.], [2.]])
W1 = np.array([[0.5, 0.25], [-0.5, 0.5]])
W2 = np.array([[1., 1.]])
case("dW2", lambda: grads(x, W1, W2, 2.0)[1], [[-0.5, -0.25]])
case("dW1", lambda: grads(x, W1, W2, 2.0)[0], [[-0.5, -1.0], [-0.5, -1.0]])
case("ReLU 关掉的神经元没有梯度", lambda: grads(x, np.array([[1., 0.], [-1., 0.]]), W2, 0.0)[0], [[1.0, 2.0], [0.0, 0.0]])
```

## 参考答案

```python
import numpy as np


def grads(x, W1, W2, t):
    z = W1 @ x
    h = np.maximum(0, z)
    dy = (W2 @ h).item() - t
    dW2 = dy * h.T
    dz = (W2.T * dy) * (z > 0)
    return dz @ x.T, dW2
```
