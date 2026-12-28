---
title: 大整数加法
track: number-systems
level: 简单
read: number-systems/02-大整数加减乘.md
---

两个非负整数 `a`、`b` 用字符串给出，最多 1000 位。返回它们的和，也是字符串。

不要直接用 `int(a) + int(b)`，请逐位计算。

## 提示

从个位开始，每次算 `x + y + carry`。`divmod(总数, 10)` 同时给出进位和当前位。两个数都算完后，还要看有没有剩下的进位。

## 起始代码

```python
def add(a: str, b: str) -> str:
    pass
```

## 测试

```python
case("连续进位", lambda: add("1111", "9999"), "11110")
case("长度不同", lambda: add("7", "995"), "1002")
case("两个 0", lambda: add("0", "0"), "0")
case("1000 位", lambda: add("9" * 1000, "1"), "1" + "0" * 1000)
```

## 参考答案

```python
def add(a: str, b: str) -> str:
    i, j, carry, res = len(a) - 1, len(b) - 1, 0, []
    while i >= 0 or j >= 0 or carry:
        x = int(a[i]) if i >= 0 else 0
        y = int(b[j]) if j >= 0 else 0
        carry, digit = divmod(x + y + carry, 10)
        res.append(str(digit))
        i, j = i - 1, j - 1
    return "".join(reversed(res)).lstrip("0") or "0"
```
