# 什么算 Agent，和一条学习路线

## 什么算 Agent

看**谁决定下一步**。程序员提前写好步骤，是固定流程；模型看完结果自己选下一步，才是 Agent。

| 例子 | 算什么 | 原因 |
|---|---|---|
| 订单运营助手（order-ops-agent） | 垂直 Agent | 7 个工具，模型自己选步骤，写操作要审批 |
| Text-to-SQL（text-to-sql-agent） | Agent | 会看表、试跑、看报错再改，还有 MCP server |
| 年报问答（annual-report-rag） | 垂直 RAG | 流程固定：检索 → 重排 → 回答 |
| 起草 → 检查 → 复核 → 转人工 的客服 | AI 工作流 | 每一步都写死了 |

固定流程不比 Agent 差：步骤清楚时，它更稳定，也更便宜。

## 把固定流程升级成垂直 Agent

| 步骤 | 做什么 | 怎么算完成 |
|---|---|---|
| 1 检索 | 加入产品说明书，做切块、BM25、向量检索 | 50 道检索题，和“全部放进 prompt”比较正确率、费用 |
| 2 工具 | 查参数、查价格、查模拟订单、起草报价、转人工 | 每个工具有参数检查和测试 |
| 3 Agent 循环 | 模型自己选工具，有最大步数和费用上限 | 能完成“问型号 → 查价 → 起草报价” |
| 4 harness | 记录、断点、权限、人工审批、防注入 | 攻击测试不能泄露内部价格，也不能自动发送 |
| 5 评测 | 分开调参题和最后测试题，和现在的版本比较 | 有正确率、越权次数、费用和用时 |
| 6 小模型（可选） | 用 LoRA 微调小模型，判断“回答、追问、转人工” | 和 DeepSeek 比准确率、速度、费用 |

**关于“Agent 预训练”：** 一般不会专门预训练一个 Agent。常见做法是拿训练好的模型，加工具和 harness；不够好再用 SFT 或强化学习微调。

### 可以一步步学的开源项目

- **[learn-claude-code](https://github.com/shareAI-lab/learn-claude-code)：最先学这个。** 17 课，从最小循环讲到权限、Skill、压缩上下文、记忆和 MCP。默认用 Anthropic 的接口，换 DeepSeek 可能要改设置。
- **[hello-agents](https://github.com/datawhalechina/hello-agents)：** 中文，16 章，有 RAG、记忆、评测和 Agent 强化学习。许可证不允许商用。
- **[MiniMind](https://github.com/jingyaogong/minimind)：** 适合学小模型怎么训练。模型约 64M 参数，包含预训练、SFT、LoRA、DPO、GRPO 和 Agent 强化学习。

MiniMind 作者用 RTX 3090 完成预训练和 SFT 约 2.3 小时，显存小的显卡会更慢，也可能要减小 batch size。它适合学原理，作者也展示了明显的幻觉，**不要拿它回答真实客户或疾病问题**。
