---
title: 按用户划分训练集和测试集
track: safety
level: 简单
read: safety/02-怎么划分数据集.md
---

`rows` 是 `(用户, 内容)`。同一个用户的数据只能进一边，否则答案会提前漏进训练。`test_users` 是分到测试集的用户。

返回 `(train, test)`，都保持原来的顺序。还要写 `leaked(train, test)`，返回两边都出现的用户，按字母排序。

## 提示

先把 `test_users` 变成集合，再按每行的用户决定去哪边。检查泄漏就是求两边用户集合的交集。

## 起始代码

```python
def split(rows, test_users):
    pass


def leaked(train, test):
    pass
```

## 测试

```python
R = [("ann", 1), ("bob", 2), ("ann", 3), ("cat", 4)]
case("同一个人在一边", lambda: split(R, ["ann"]), ([("bob", 2), ("cat", 4)], [("ann", 1), ("ann", 3)]))
case("没有泄漏", lambda: leaked(*split(R, ["ann"])), [])
case("随便按行切会泄漏", lambda: leaked(R[:2], R[2:]), ["ann"])
```

## 参考答案

```python
def split(rows, test_users):
    chosen = set(test_users)
    return [r for r in rows if r[0] not in chosen], [r for r in rows if r[0] in chosen]


def leaked(train, test):
    return sorted({r[0] for r in train} & {r[0] for r in test})
```
