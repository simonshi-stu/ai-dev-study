---
title: 最长不重复子串（滑动窗口）
track: backend
level: 中等
read: ml/notes/07-手写代码.md#最长不重复
---

返回 `s` 里最长的、没有重复字符的连续一段有多长。

## 提示

记住每个字符上次出现的位置。新字符在当前窗口里出现过，就把左边界移到它上次位置的后面。左边界不能往回走。

## 起始代码

```python
def longest_unique(s: str) -> int:
    pass
```

## 测试

```python
case("abc", lambda: longest_unique("abcabb"), 3)
case("左边界不能往回走", lambda: longest_unique("abba"), 2)
case("全都一样", lambda: longest_unique("aaaa"), 1)
case("空字符串", lambda: longest_unique(""), 0)
```

## 参考答案

```python
def longest_unique(s: str) -> int:
    last, left, best = {}, 0, 0
    for i, ch in enumerate(s):
        if last.get(ch, -1) >= left:
            left = last[ch] + 1
        last[ch] = i
        best = max(best, i - left + 1)
    return best
```
