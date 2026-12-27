# Agent 演进

这个仓库把三个小程序放在一起，按时间顺序展示对话程序从“规则匹配”到“调用工具”再到“带记忆和反思”的变化：

1. **01 规则聊天**：ELIZA 风格的聊天机器人，只用正则和模板，不用大模型。
2. **02 ReAct 旅行助手**：大模型按 Thought / Action / Observation 格式输出，程序解析 Action 去调用天气和景点工具。
3. **03 记忆与反思旅行助手**：在 02 的循环上加入跨轮次记忆、用户反馈记录、连续被拒后的反思，以及门票售罄时自动找备选。

01 和 02/03 原本是两个独立仓库（[Simple_ELIZA](https://github.com/simonshi-stu/Simple_ELIZA)、[simple_travel_assistant_task](https://github.com/simonshi-stu/simple_travel_assistant_task)），合并时保留了各自的提交历史。02 和 03 都是学习 [Datawhale Hello-Agents](https://github.com/datawhalechina/Hello-Agents) 教程时写的练习。

## 目录

```text
agent-evolution/
├── 01-eliza/                        # 阶段 01：规则聊天
│   ├── eliza.py
│   ├── examples/demo.py
│   └── test_eliza.py
├── 02-travel-agent/                 # 阶段 02 和 03 共用天气、景点工具和 LLM 客户端
│   ├── main.py                      # 阶段 02：基础 ReAct 循环
│   ├── memory_reflection_agent.py   # 阶段 03：记忆 + 反思 + 售罄备选
│   ├── weather_tool.py              # wttr.in 天气查询
│   ├── attraction_tool.py           # Tavily 景点搜索
│   ├── deepseek_client.py           # DeepSeek（OpenAI 兼容接口）客户端
│   ├── local_env.py                 # 读取本目录 .env
│   ├── requirements.txt
│   └── test_travel_agent.py
└── .github/workflows/ci.yml
```

03 没有单独建目录：它和 02 用的是同一套工具和客户端，拆开要么复制代码，要么跨目录导入，放在一起更简单。

## 每个阶段加了什么

### 01 规则聊天（`01-eliza/`）

输入先规范化（小写、去标点），再按优先级逐条尝试正则规则。匹配到后，把捕获的片段做代词反射（`my → your`、`I → you`），填进随机选出的回复模板。另有一个最多 5 条的“延迟话题”队列，偶尔把之前提到的 need / remember / dream 话题拿出来再问。

程序完全不知道句子的意思，看起来像在对话，是因为模板把用户的原话换了人称再说回去。

### 02 ReAct 旅行助手（`02-travel-agent/main.py`）

系统提示词规定模型每次只输出一组 `Thought:` 和 `Action:`。程序用正则解析 `Action: get_weather(city="北京")`，在工具表里找到对应函数并执行，把结果作为 `Observation:` 追加到历史，再交给模型继续，直到模型输出 `Action: Finish[答案]` 或达到 5 步上限。

和 01 相比，决定“下一步做什么”的从手写规则变成了大模型，程序能拿到外部的实时信息（天气、搜索结果）。但每次运行都从零开始，不记得用户之前说过什么。

### 03 记忆与反思旅行助手（`02-travel-agent/memory_reflection_agent.py`）

在 02 的循环外面加了一层状态：

- **记忆**：用关键词和正则从用户的话里提取兴趣、预算、避开项，连同最近的事件（用户输入、工具结果、反馈）存进 `agent_memory.json`，每一步都放进提示词。下次启动会读回来。
- **反馈**：每轮推荐后询问用户接受还是拒绝，记录拒绝原因和被拒的候选。
- **反思**：连续拒绝 3 次后，把拒绝原因和当前策略单独发给模型，要求返回 JSON 格式的偏好更新、新策略和一个澄清问题，写回记忆。模型调用失败时也会给出一个保底策略，不会卡住。
- **售罄备选**：景点工具的结果里出现“售罄”“sold out”等字样时，不等模型决定，直接带上偏好和已拒绝项再搜一次备选。

记忆提取和售罄判断都只是关键词匹配，没有接入真实票务接口。

## 对比

| 阶段 | 技术 | 能做什么 | 做不到什么 |
| --- | --- | --- | --- |
| 01 规则聊天 | 正则规则 + 优先级、代词反射、随机模板 | 离线运行；对常见英文句式给出像样的追问；行为完全可预测、可测试 | 不理解语义；只支持英文；不能获取任何外部信息；规则没覆盖的句子只能用兜底回复 |
| 02 ReAct 旅行助手 | 大模型 + Thought/Action/Observation 循环、正则解析 Action、工具表 | 根据实时天气搜索景点并给出推荐；模型输出格式错误时把错误交回模型重试 | 不记得上一次对话；不接收用户反馈；需要联网和 API Key；结果取决于模型是否遵守格式 |
| 03 记忆与反思 | 02 的循环 + JSON 文件记忆、反馈记录、连续拒绝触发反思、售罄关键词检测 | 记住偏好和拒绝原因并带入下一轮；多次被拒后调整策略并提出澄清问题；售罄时自动找备选 | 偏好提取和售罄判断只靠关键词，漏判、误判都有可能；没有真实票务数据；记忆只是一个本地 JSON 文件，没有检索或遗忘机制 |

## 流程图

```mermaid
flowchart TB
    subgraph S1["01 规则聊天"]
        A1["用户输入"] --> B1["规范化"] --> C1["按优先级匹配正则"] --> D1["代词反射 + 模板"] --> E1["回复"]
    end

    subgraph S2["02 ReAct"]
        A2["用户请求"] --> B2["LLM: Thought + Action"]
        B2 -->|"调用工具"| C2["天气 / 景点工具"]
        C2 -->|"Observation"| B2
        B2 -->|"Finish"| E2["最终答案"]
    end

    subgraph S3["03 记忆与反思"]
        M3[("agent_memory.json")] --> B3["ReAct 循环（提示词带记忆）"]
        B3 -->|"结果含售罄"| C3["自动搜索备选"] --> B3
        B3 --> E3["推荐"] --> F3{"用户接受?"}
        F3 -->|"接受"| M3
        F3 -->|"拒绝"| G3["记录原因"] --> H3{"连续拒绝 >= 3?"}
        H3 -->|"否"| M3
        H3 -->|"是"| R3["反思：LLM 更新策略和偏好"] --> M3
    end

    S1 -.->|"决策交给大模型，加入工具"| S2
    S2 -.->|"加入记忆、反馈和反思"| S3
```

## 运行

需要 Python 3.10+。

### 01：完全离线

```bash
cd 01-eliza
python eliza.py            # 交互聊天，输入 bye 退出
python examples/demo.py    # 固定随机种子的演示对话
```

没有第三方依赖。

### 02 和 03：需要联网和 API Key

```bash
cd 02-travel-agent
pip install -r requirements.txt
```

两个脚本都会真实调用 DeepSeek（OpenAI 兼容接口）、Tavily 搜索和 wttr.in 天气，需要设置环境变量 `DEEPSEEK_API_KEY` 和 `TAVILY_API_KEY`（也可以写在 `02-travel-agent/.env` 里，该文件已被 `.gitignore` 忽略）。可选变量 `DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL_ID`。

```bash
python main.py                      # 02：固定问题“查北京天气并推荐景点”
python memory_reflection_agent.py   # 03：交互式，记忆保存在 agent_memory.json
```

这两个脚本没有离线或模拟模式。`02-travel-agent/output.txt` 是 02 的一次真实运行记录，可以直接看输出长什么样。想离线看循环怎么走，可以读 `test_travel_agent.py`，里面用假的模型输出驱动了完整流程。

## 测试

```bash
cd 01-eliza
python -m unittest -v
cd ../02-travel-agent
python -m unittest -v
```

- `01-eliza/test_eliza.py`：10 个测试，覆盖规范化、代词反射（包括 `you` 在主语和宾语位置的区别）、规则优先级、`goto` 跳转和空输入。
- `02-travel-agent/test_travel_agent.py`：22 个测试，用假的 LLM 客户端和假工具驱动 02 和 03 的循环，覆盖 Action 解析的各种格式错误、记忆提取与持久化、售罄后自动搜索备选、反思成功和模型调用失败两种情况。不联网，不需要 API Key（但需要先装 `requirements.txt` 里的包，因为模块在导入时会引用它们）。

GitHub Actions 在 Ubuntu 和 Windows、Python 3.10 和 3.12 上运行以上全部测试。

## 许可

[MIT License](LICENSE)
