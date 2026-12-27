# Hello-Agents - Simple Travel Assistant 示例

这是 [Datawhale Hello-Agents](https://github.com/datawhalechina/Hello-Agents)
教程学习过程中的一个小型练习项目，用于演示如何构建一个能够调用工具的旅行助手 Agent。

这个目录是独立示例，不是 `datawhalechina/Hello-Agents` 官方仓库。

## 功能

- 使用 `wttr.in` 查询城市天气
- 使用 Tavily 根据天气推荐旅游景点
- 使用 DeepSeek 兼容接口驱动 Agent
- 通过简单的 Thought / Action / Observation 循环完成任务

## 运行

安装依赖（Python 3.10+）：

```bash
pip install -r requirements.txt
```

两个脚本都会真实调用 DeepSeek（OpenAI 兼容接口）、Tavily 和 wttr.in，需要联网和 API Key。Key 只从环境变量读取，也可以写在本目录的 `.env` 文件里（`KEY=VALUE` 格式，已加入 `.gitignore`）：

```powershell
$env:DEEPSEEK_API_KEY="你的 DeepSeek API Key"
$env:TAVILY_API_KEY="你的 Tavily API Key"
```

可选：`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL_ID` 用来换接口地址和模型。

运行基础 ReAct 版本：

```bash
python main.py
```

`output.txt` 是一次真实运行的输出记录。

## 简单的 Memory Agent（agent-evolution 中的第 03 阶段）

`memory_reflection_agent.py` 在基础 ReAct 流程上增加了一个简单的本地记忆模块：

- 从用户输入中提取兴趣、预算和避开项，并保存到 `agent_memory.json`
- 记录用户接受或拒绝推荐的反馈，帮助下一轮调整结果
- 连续拒绝 3 次后触发 Reflection，更新推荐策略并生成澄清问题
- 发现景点售罄时，自动根据当前偏好查询备选景点

运行 Memory Agent：

```bash
python memory_reflection_agent.py
```

`agent_memory.json` 只保存在本地，已加入 `.gitignore`，不会被提交到远端。

## 测试

```bash
python -m unittest -v
```

`test_travel_agent.py` 用假的 LLM 客户端和假工具驱动两个 Agent 的循环，不联网，也不需要 API Key。这些脚本本身没有离线运行模式。
