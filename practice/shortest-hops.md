---
title: 无权图最短跳数（BFS）
track: backend
level: 中等
read: backend/notes/04-四道手写题.md#shortest_hops
---

`graph` 记录每个点能直接走到哪些点。返回从 `source` 到 `target` 最少走几步，走不到返回 `-1`。图里可能有环。

## 提示

用队列一层层往外走，第一次到达就是最短。放进队列时就标记为见过，避免重复。

## 起始代码

```python
def shortest_hops(graph: dict[str, list[str]], source: str, target: str) -> int:
    pass
```

## 测试

```python
case("两条路选短的", lambda: shortest_hops({"A": ["B", "C"], "B": ["D"], "D": ["T"], "C": ["T"]}, "A", "T"), 2)
case("起点就是终点", lambda: shortest_hops({}, "A", "A"), 0)
case("只能单向走", lambda: shortest_hops({"A": ["B"]}, "B", "A"), -1)
case("有环也会停", lambda: shortest_hops({"A": ["A", "B"], "B": ["A"]}, "A", "Z"), -1)
```

## 参考答案

```python
from collections import deque


def shortest_hops(graph: dict[str, list[str]], source: str, target: str) -> int:
    queue, seen = deque([(source, 0)]), {source}
    while queue:
        node, hops = queue.popleft()
        if node == target:
            return hops
        for nxt in graph.get(node, []):
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, hops + 1))
    return -1
```
