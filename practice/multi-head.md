---
title: 切成多头，再拼回去
track: llm
level: 中等
needs: numpy
read: ml/notes/07-手写代码.md#Multi-Head
---

Multi-Head Attention 里最容易写错的是形状。请写两个函数：

- `split(A, h)`：(T, d) → (h, T, d / h)
- `merge(B)`：(h, T, d / h) → (T, d)，正好还原

## 提示

先 `reshape(T, h, dk)`，再把“头”换到最前面。直接 `reshape(h, T, dk)` 会把不同 token 的数混在一起。

## 起始代码

```python
import numpy as np


def split(A, h):
    pass


def merge(B):
    pass
```

## 测试

```python
A = np.arange(8).reshape(2, 4)       # 2 个 token，每个 4 个数
case("第 1 个头", lambda: split(A, 2)[0], [[0, 1], [4, 5]])
case("第 2 个头", lambda: split(A, 2)[1], [[2, 3], [6, 7]])
case("形状", lambda: split(np.zeros((5, 12)), 3).shape, (3, 5, 4))
case("拼回去和原来一样", lambda: merge(split(A, 2)), A)
```

## 参考答案

```python
import numpy as np


def split(A, h):
    T, d = A.shape
    return A.reshape(T, h, d // h).transpose(1, 0, 2)


def merge(B):
    h, T, dk = B.shape
    return B.transpose(1, 0, 2).reshape(T, h * dk)
```
