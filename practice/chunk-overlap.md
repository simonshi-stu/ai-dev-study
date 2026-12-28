---
title: 带重叠的切块
track: rag
level: 简单
read: rag/notes/01-RAG怎么工作.md#chunking
---

把 `tokens` 切成每块最多 `size` 个，相邻两块重叠 `overlap` 个。最后一块可以短一些，但不能多出一块只含重复内容的。

保证 `0 <= overlap < size`。

## 提示

每次往前走 `size - overlap` 个。某一块已经到达结尾时，就停下来。

## 起始代码

```python
def chunk(tokens: list, size: int, overlap: int) -> list[list]:
    pass
```

## 测试

```python
case("重叠 1 个", lambda: chunk([1, 2, 3, 4, 5], 3, 1), [[1, 2, 3], [3, 4, 5]])
case("最后一块较短", lambda: chunk([1, 2, 3, 4, 5, 6], 3, 1), [[1, 2, 3], [3, 4, 5], [5, 6]])
case("不重叠", lambda: chunk([1, 2, 3, 4], 2, 0), [[1, 2], [3, 4]])
case("比一块还短", lambda: chunk([1], 3, 2), [[1]])
case("空输入", lambda: chunk([], 3, 1), [])
```

## 参考答案

```python
def chunk(tokens: list, size: int, overlap: int) -> list[list]:
    out, start = [], 0
    while start < len(tokens):
        out.append(tokens[start:start + size])
        if start + size >= len(tokens):      # 已经到结尾
            break
        start += size - overlap
    return out
```
