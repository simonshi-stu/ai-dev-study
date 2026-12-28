---
title: 从一行文字里读出数据
track: backend
level: 简单
read: backend/notes/05-笔试怎么读复杂输入.md
---

输入是一行文字，例如 `[(alice, 10), (bob, -20)]`，名字没有引号。返回 `[("alice", 10), ("bob", -20)]`。空格多少不固定。

## 提示

名字没有引号，`ast.literal_eval` 会报错，用正则最稳：`\w+` 匹配名字，`-?\d+` 匹配可能为负的数字，中间用 `\s*` 允许空格。

## 起始代码

```python
import re


def parse(line: str) -> list[tuple[str, int]]:
    pass
```

## 测试

```python
case("两组", lambda: parse("[(alice, 10), (bob, -20)]"), [("alice", 10), ("bob", -20)])
case("空格不固定", lambda: parse("[( alice ,10 ),(bob_2,  3)]"), [("alice", 10), ("bob_2", 3)])
case("空列表", lambda: parse("[]"), [])
```

## 参考答案

```python
import re


def parse(line: str) -> list[tuple[str, int]]:
    return [(name, int(n)) for name, n in re.findall(r"\(\s*(\w+)\s*,\s*(-?\d+)\s*\)", line)]
```
