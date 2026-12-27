import json

def get_order(order_id):                              # 工具 1：查订单（自编数据）
    data = {"A7": {"sku": "杯子", "qty": 60}}
    if order_id not in data:
        raise ValueError(f"没有订单 {order_id}")
    return data[order_id]

def get_stock(sku):                                   # 工具 2：查库存
    return {"sku": sku, "stock": {"杯子": 50}[sku]}

TOOLS = {"get_order": get_order, "get_stock": get_stock}

def fake_model(messages):                             # 假模型：真实项目里这里调用大模型
    step = sum(m["role"] == "tool" for m in messages) # 已经看过几个工具结果
    plan = [{"tool": "get_order", "args": {"order_id": "7"}},   # 故意写错编号
            {"tool": "get_order", "args": {"order_id": "A7"}},  # 看到报错后改对
            {"tool": "get_stock", "args": {"sku": "杯子"}},
            {"answer": "订单要 60 个，库存 50 个，还缺 10 个"}]
    return plan[step]

def run_agent(task, max_steps=6):
    messages = [{"role": "user", "content": task}]
    for i in range(1, max_steps + 1):                 # 一定要有最大步数
        out = fake_model(messages)                    # 1. 模型决定下一步
        if "answer" in out:                           # 2. 够了就回答并停止
            return out["answer"]
        name, args = out["tool"], out["args"]
        messages.append({"role": "assistant", "content": json.dumps(out)})
        try:                                          # 3. 程序检查名字并执行
            result = TOOLS[name](**args) if name in TOOLS else {"error": "没有这个工具"}
        except Exception as e:                        # 出错也还给模型，让它改
            result = {"error": str(e)}
        print(f"第 {i} 步 {name}{args} -> {result}")
        messages.append({"role": "tool", "content": json.dumps(result)})  # 4. 结果放回去
    return "步数用完，停止"

print("回答：", run_agent("订单 A7 能发货吗？"))
