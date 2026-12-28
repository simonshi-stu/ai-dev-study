---
title: 手写最小的 Agent 循环
track: agent
level: 中等
read: agent/notes/01-Agent怎么工作.md#最小的 Agent
---

`model(messages)` 会返回两种结果之一：

- `{"answer": "..."}`：回答，循环结束
- `{"tool": 名字, "args": {...}}`：请求调用工具

每次执行工具后，把 `{"role": "tool", "content": 结果}` 加进 `messages`，再问模型。工具不存在或报错时，结果是 `{"error": "说明"}`，也要交给模型。

超过 `max_steps` 次还没有回答，返回 `"步数用完"`。

## 提示

`for` 循环控制最大步数。用 `try / except` 包住工具调用，让模型看到错误后有机会改。

## 起始代码

```python
def run_agent(task: str, model, tools: dict, max_steps: int = 5) -> str:
    messages = [{"role": "user", "content": task}]
    pass
```

## 测试

```python
def script(*steps):
    """假模型：按顺序返回写好的步骤，同时记下它看到的消息。"""
    seen = []

    def model(messages):
        seen.append([dict(m) for m in messages])
        return steps[len(seen) - 1]
    model.seen = seen
    return model


tools = {"stock": lambda sku: {"杯子": 50}[sku]}


def last_tool(*steps):
    m = script(*steps)
    run_agent("查库存", m, tools)
    return m.seen[-1][-1]


case("直接回答", lambda: run_agent("你好", script({"answer": "你好"}), tools), "你好")
case("工具结果交给模型", lambda: last_tool({"tool": "stock", "args": {"sku": "杯子"}}, {"answer": "50"}), {"role": "tool", "content": 50})
case("工具报错也交给模型", lambda: "error" in last_tool({"tool": "stock", "args": {"sku": "碗"}}, {"answer": "没有"})["content"], True)
case("没有这个工具", lambda: "error" in last_tool({"tool": "delete", "args": {}}, {"answer": "不行"})["content"], True)
case("不会一直转下去", lambda: run_agent("查", lambda m: {"tool": "stock", "args": {"sku": "杯子"}}, tools, 3), "步数用完")
```

## 参考答案

```python
def run_agent(task: str, model, tools: dict, max_steps: int = 5) -> str:
    messages = [{"role": "user", "content": task}]
    for _ in range(max_steps):
        out = model(messages)
        if "answer" in out:
            return out["answer"]
        try:
            if out["tool"] not in tools:
                raise ValueError(f"没有工具 {out['tool']}")
            result = tools[out["tool"]](**out["args"])
        except Exception as e:
            result = {"error": str(e)}
        messages.append({"role": "tool", "content": result})
    return "步数用完"
```
