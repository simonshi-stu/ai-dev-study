---
title: 用 RRF 合并两份名次
track: rag
level: 简单
read: rag/notes/01-RAG怎么工作.md#RRF
---

`rankings` 里有几份名次，每份是从好到差的编号。每个编号的得分是各份里 `1 / (k + 名次)` 的和，名次从 1 开始。

返回按得分从高到低排好的编号。得分一样时，编号小的在前。

## 提示

只看名次，不看原来的分数，所以 BM25 和向量的分数不用换算。排序的 key 可以写成 `(-得分, 编号)`。

## 起始代码

```python
def rrf(rankings: list[list[int]], k: int = 60) -> list[int]:
    pass
```

## 测试

```python
case("两份都靠前的胜出", lambda: rrf([[0, 1, 2], [1, 3, 0]]), [1, 0, 3, 2])
case("得分一样", lambda: rrf([[5, 4], [4, 5]]), [4, 5])
case("只有一份", lambda: rrf([[2, 0, 1]]), [2, 0, 1])
```

## 参考答案

```python
def rrf(rankings: list[list[int]], k: int = 60) -> list[int]:
    score = {}
    for r in rankings:
        for pos, i in enumerate(r, start=1):
            score[i] = score.get(i, 0) + 1 / (k + pos)
    return sorted(score, key=lambda i: (-score[i], i))
```
