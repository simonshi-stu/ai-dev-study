---
title: 手写 softmax
track: llm
level: 简单
needs: numpy
read: ml/notes/07-手写代码.md#手写 softmax
---

给形状 (n, c) 的分数，返回同形状的概率，每行加起来是 1。分数到 1000 时不能溢出。

## 提示

每行先减去这行的最大值，再算 e 的次方，最后除以这行的和。求和时加 `keepdims=True`，形状才对得上。

## 起始代码

```python
import numpy as np


def softmax(z):
    pass
```

## 测试

```python
case("普通分数", lambda: softmax(np.array([[2., 1., 0.]])), [[0.66524, 0.24473, 0.09003]])
case("很大的分数", lambda: softmax(np.array([[1000., 1000.]])), [[0.5, 0.5]])
case("按行归一化", lambda: softmax(np.array([[1., 2.], [3., 9.]])).sum(axis=1), [1.0, 1.0])
```

## 参考答案

```python
import numpy as np


def softmax(z):
    e = np.exp(z - z.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)
```
