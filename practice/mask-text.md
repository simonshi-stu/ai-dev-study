---
title: 发给 AI 前先遮住个人信息
track: safety
level: 简单
read: safety/01-用Agent时怎么防止数据泄露.md
---

把文字里的邮箱换成 `[邮箱]`，把 11 位手机号（1 开头，第二位是 3 到 9）换成 `[手机]`。

更长的数字串不是手机号，不能动，例如 18 位订单号。

## 提示

手机号的前后都不能再有数字，用 `(?<!\d)` 和 `(?!\d)` 限制。遮住以后仍可能从别的内容猜出是谁，所以能用假数据时先用假数据。

## 起始代码

```python
import re


def mask(text: str) -> str:
    pass
```

## 测试

```python
case("手机号", lambda: mask("请打 13800001111 找我"), "请打 [手机] 找我")
case("邮箱", lambda: mask("发到 a.b-1@example.com，谢谢"), "发到 [邮箱]，谢谢")
case("长订单号不动", lambda: mask("订单 138000011112222333"), "订单 138000011112222333")
case("紧挨着中文", lambda: mask("电话13900002222。"), "电话[手机]。")
```

## 参考答案

```python
import re


def mask(text: str) -> str:
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", "[邮箱]", text)
    return re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机]", text)
```
