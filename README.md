# Text-to-SQL 数据查询 Agent

让不会写 SQL 的人用一句话查数据：程序自动看表结构、写 SQL、执行，报错时自己修改，最后返回结果。

工具调用循环直接写在 [`sqlagent/agent.py`](sqlagent/agent.py) 里，没有用 Agent 框架。模型全程只能查询，不能改数据。

*English: a Text-to-SQL agent with a framework-free tool-calling loop, read-only SQL execution and self-correction. On 80 held-out BIRD Mini-Dev questions, execution accuracy went from 37.5% (single-shot) to 51.25%, at about 14 times the cost.*

## 结果

数据是 BIRD Mini-Dev 500 题里按数据库和难度分层抽的 120 题，拆成互不重叠的 40 道调参题和 80 道报告题。报告题两组各跑一次，同题比较，以查询结果是否一致判对错。模型是 `deepseek-chat`。

| 80 道报告题 | 一次写完 | Agent |
|---|---|---|
| 正确 | 30（37.5%） | **41（51.25%）** |
| 每题调用模型 | 1 次 | 8.5 次 |
| 80 题估算费用 | 0.22 元 | 3.18 元 |
| 执行报错的 SQL | 3 | 0 |

差值的 95% 区间是 0 到 27.5 个百分点，下限贴着零，所以不能说 Agent 在全部题目上一定更好。拆开看，22 题只有 Agent 答对，11 题只有一次写完答对。

Agent 的 39 道错题里，26 道是查询逻辑错误，13 道是返回的列数不对。

两组写出的 SQL 和逐题判分都在 [`results/`](results/)。下载数据后运行 `python scripts/regrade.py` 可以重新判一遍，不需要密钥。

## 流程

```mermaid
flowchart LR
    Q[问题] --> A[Agent 循环<br/>最多 10 步]
    A <--> M[大模型]
    A --> T{工具}
    T --> S[list_tables<br/>describe_table<br/>search_values]
    T --> R[run_sql 试跑]
    T --> E[recall_examples<br/>人工确认过的例子]
    T --> F[submit_sql 提交]
    S & R & F --> G[只读检查 + 只读连接<br/>5 秒超时 + 最多显示 20 行]
    G --> D[(SQLite)]
    G -- 报错原样返回 --> A
    A -- 没有提交 --> B[要求只输出 SQL<br/>仍失败则退回一次写完]
```

几个设计：

- **只读有两道关。** `sqlglot` 解析后只放行单条查询语句；数据库文件本身也以只读方式打开。
- **报错交还模型。** 表名写错时，错误里会附上现有的表名。
- **重复调用不重跑。** 同样的调用直接返回上次结果，连续第三次拒绝。
- **消息超预算才压缩。** 旧的查询结果先缩成一行摘要，表结构最后才丢。
- **MCP 服务。** 同一组工具可以给其他支持 MCP 的程序用，见 `sqlagent/mcp_server.py`。

## 调试中发现的问题

**第一次真实运行，20 题全错。** 看轨迹发现第 4 次请求比第 3 次短了将近一半，而长度预算远没用完。原因是整理消息的函数不管超没超预算都会压缩，把表结构压成了一行，模型只好反复重查。改成超预算才压缩，并让重复调用直接返回上次结果之后，40 道调参题的轨迹里没有再出现这种绕路。

**加步数没有用。** 步数从 10 加到 15，40 道调参题的正确数从 9 变成 8。归类错题后发现，很多题交上来的是探索用的中间查询。加了专门的 `submit_sql` 工具后，正确数到了 19。这一轮同时修正了 `run_sql` 的工具说明，所以提升不能全算在它头上。

排查用的函数在 [`sqlagent/diagnose.py`](sqlagent/diagnose.py)。

## 运行

不需要密钥，跑测试和离线演示：

```bash
pip install -r requirements-dev.txt
python -m pytest
python scripts/evaluate_sql.py
```

离线演示用自带的小图书馆库和录好的模型回复，只证明流程能跑通，不代表真实成绩。

用真实数据：

```bash
pip install -r requirements.txt
cp .env.example .env                          # 填入 LLM_API_KEY
python scripts/download_data.py               # BIRD Mini-Dev，约 801 MB
python scripts/evaluate_sql.py --data real    # 只检查数据，不调用模型
uvicorn sqlagent.app:app --port 8000          # 打开 http://127.0.0.1:8000/docs
```

```bash
curl -X POST http://127.0.0.1:8000/ask -H "Content-Type: application/json" \
     -d '{"question": "How many schools are in Alameda County?", "db_id": "california_schools"}'
```

调参题评测会调用模型并产生费用，`.env` 里的 `LLM_BUDGET_CNY` 是累计上限：

```bash
python scripts/evaluate_sql.py --data real --with-model --system agent --split tune
```

启动 MCP 服务：`python -m sqlagent.mcp_server`。

## 局限

- 报告题只有 80 道，而且以难题为主，不能和公开榜单的成绩直接比较。
- 36 题用满了 10 步还没有提交，靠收尾步骤取得 SQL。7 题退回了一次写完的做法，这 7 题全错，也计入 Agent 的成绩。
- 最值得改的是返回列数不对的问题，占错题的三分之一。
- 只支持 SQLite。接口没有登录和限流，只适合在本机使用。

判分口径说明：比较每一行的值，不看列名和行序，重复行要数量一致。早期版本判分时只比较前 20 行，公开前已改成比较全部结果，并用保存的 SQL 重判：两组报告题的分数不变，调参题各多 1 题。上面调参题的数字是当时的记录。

## 数据和许可

代码用 MIT 许可。BIRD Mini-Dev 的许可是 [CC BY-SA 4.0](https://huggingface.co/datasets/birdsql/bird_mini_dev)，仓库不包含题目原文、标准 SQL 和数据库，需要自己下载；`fixtures/` 里的图书馆库是自编的测试数据。
