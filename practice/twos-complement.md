---
title: 用补码表示整数
track: number-systems
level: 简单
read: number-systems/01-整数在电脑里怎么存.md
---

给一个整数 `x` 和位数 `n`，返回它的 n 位补码字符串。放不下时抛出 `ValueError`。

例如 8 位：`13` 是 `00001101`，`-1` 是 `11111111`。

## 提示

n 位有符号整数的范围是 `-2^(n-1)` 到 `2^(n-1) - 1`。负数的补码，等于 `x + 2^n` 写成二进制。

## 起始代码

```python
def to_bits(x: int, n: int = 8) -> str:
    pass
```

## 测试

```python
case("正数", lambda: to_bits(13), "00001101")
case("最大值", lambda: to_bits(127), "01111111")
case("最小值", lambda: to_bits(-128), "10000000")
case("负一", lambda: to_bits(-1), "11111111")
case("4 位", lambda: to_bits(-5, 4), "1011")
raises("127 + 1 放不下", ValueError, lambda: to_bits(128))
raises("太小", ValueError, lambda: to_bits(-129))
```

## 参考答案

```python
def to_bits(x: int, n: int = 8) -> str:
    if not -(1 << n - 1) <= x < 1 << n - 1:
        raise ValueError(f"{n} 位有符号整数放不下 {x}")
    return format(x & (1 << n) - 1, f"0{n}b")   # 只留下最后 n 位
```
