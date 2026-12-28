---
title: 有负数的大整数加法
track: number-systems
level: 中等
read: number-systems/02-大整数加减乘.md
---

`a`、`b` 可以是负数，例如 `"-10"`。返回它们的和。结果是 0 时返回 `"0"`，不能返回 `"-0"`。

请逐位计算，不要把整个字符串转成 `int`。

## 提示

同号：绝对值相加，符号不变。异号：大的绝对值减小的，符号跟大的走。比较大小要先比长度，因为字符串 `"9" > "10"`。

## 起始代码

```python
def signed_add(a: str, b: str) -> str:
    pass
```

## 测试

```python
case("异号，结果为负", lambda: signed_add("7", "-10"), "-3")
case("异号，结果为正", lambda: signed_add("-7", "10"), "3")
case("同为负数", lambda: signed_add("-95", "-5"), "-100")
case("正好抵消", lambda: signed_add("-5", "5"), "0")
case("连续借位", lambda: signed_add("1000", "-1"), "999")
case("1000 位", lambda: signed_add("1" + "0" * 999, "-1"), "9" * 999)
```

## 参考答案

```python
def signed_add(a: str, b: str) -> str:
    def parse(s):
        return s.startswith("-"), s.lstrip("+-").lstrip("0") or "0"

    def add(a, b):
        n, carry, res = max(len(a), len(b)), 0, []
        for x, y in zip(reversed(a.zfill(n)), reversed(b.zfill(n))):
            carry, digit = divmod(int(x) + int(y) + carry, 10)
            res.append(str(digit))
        if carry:
            res.append("1")
        return "".join(reversed(res))

    def sub(a, b):                       # 要求 a >= b
        res, borrow = [], 0
        for x, y in zip(reversed(a), reversed(b.zfill(len(a)))):
            d = int(x) - int(y) - borrow
            borrow = 1 if d < 0 else 0
            res.append(str(d + 10 * borrow))
        return "".join(reversed(res)).lstrip("0") or "0"

    (neg_a, a), (neg_b, b) = parse(a), parse(b)
    if neg_a == neg_b:
        neg, res = neg_a, add(a, b)
    elif (len(a), a) >= (len(b), b):
        neg, res = neg_a, sub(a, b)
    else:
        neg, res = neg_b, sub(b, a)
    return "-" + res if neg and res != "0" else res
```
