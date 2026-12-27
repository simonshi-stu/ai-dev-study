# AI 应用开发学习资料

把分散的学习笔记和练习项目放在一起。每个目录都来自一个独立的小仓库，可以单独更新，也可以单独退回旧版本。

## 从哪里开始

| 想学什么 | 先看笔记 | 再看能运行的项目 |
|---|---|---|
| 底层进位制 | [number-systems](number-systems/)：补码、溢出、大整数加减乘 | 同一目录里的 `bigint.py` |
| 机器学习和大模型 | [ml/notes](ml/notes/)：13 篇，有图和手算 | `ml/notes/code/` 里的 10 个小程序 |
| 华为 AI 机考知识点 | [exam-notes](exam-notes/)：140 张知识卡，[在线阅读](https://simonshi-stu.github.io/huawei-ai-exam-notes/) | 刷题功能要自备题库文件 |
| RAG | [rag/notes](rag/notes/)：切块、检索、重排、评测 | [annual-report-rag](rag/annual-report-rag/)：年报问答 |
| Agent | [agent/notes](agent/notes/)：循环、工具、MCP、harness | [text-to-sql-agent](agent/text-to-sql-agent/)、[order-ops-agent](agent/order-ops-agent/)、[agent-evolution](agent/agent-evolution/)、[grounded-support-agent](agent/grounded-support-agent/)：只按资料回答的客服 |
| 后端 | [backend/notes](backend/notes/)：接口、事务、网络、手写题 | [commerce-ledger](backend/commerce-ledger/)、[hotel-reservation-lab](backend/hotel-reservation-lab/)、[database-learning-lab](backend/database-learning-lab/) |
| 数据湖 | 说明写在项目里 | [order-refund-lakehouse](data-lake/order-refund-lakehouse/)：去重、迟到数据、回滚 |
| 预防措施 | [safety](safety/)：防数据泄露、数据划分、死锁、老数据库 | `safety/code/deadlock_demo.py` |

`exam-notes` 是做好的网页，下载后打开里面的 `index.html`。其他笔记直接在 GitHub 上看。

## 更新一个目录

先在小仓库里改好并提交，再回到这里运行：

```bash
bash sync.sh rag/notes
```

不写目录名，就更新全部。目录和小仓库的对应关系在 [repos.txt](repos.txt)。

## 改坏了怎么退回

只退回一个目录，其他目录不受影响：

```bash
git log --oneline -- rag/notes            # 找到想回到的那次提交
git restore --source=提交编号 --staged --worktree -- rag/notes
git commit -m "退回 rag/notes"
```

这会新增一次提交，原来的记录都还在，所以退错了也能再退回来。这里每次合并只记一条，更细的修改过程在对应的小仓库里。

小仓库也要一起退回，否则下次同步又会把改坏的内容带进来：在小仓库里运行 `git revert 提交编号`。

## 许可

各目录里有 `LICENSE` 文件的，按那个文件执行。
