---
title: 大整数乘法
track: number-systems
level: 中等
read: number-systems/02-大整数加减乘.md
---

返回两个非负整数字符串的乘积。请用竖式逐位计算。

## 提示

m 位乘 n 位，结果最多 m + n 位，先准备这么多个 0。`a[i] * b[j]` 的个位落在 `i + j + 1`，进位落在 `i + j`。

## 起始代码

```python
def multiply(a: str, b: str) -> str:
    pass
```

## 测试

```python
case("两位数", lambda: multiply("12", "34"), "408")
case("乘 0", lambda: multiply("999", "0"), "0")
case("最大进位", lambda: multiply("999", "999"), "998001")
case("100 位", lambda: multiply("9" * 100, "9" * 100), str((10 ** 100 - 1) ** 2))
```

## 参考答案

```python
def multiply(a: str, b: str) -> str:
    res = [0] * (len(a) + len(b))
    for i in range(len(a) - 1, -1, -1):
        for j in range(len(b) - 1, -1, -1):
            cur = int(a[i]) * int(b[j]) + res[i + j + 1]
            res[i + j + 1] = cur % 10
            res[i + j] += cur // 10
    return "".join(map(str, res)).lstrip("0") or "0"
```
