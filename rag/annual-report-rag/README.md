# 上市公司年报问答系统

一份年报常有上百页，想查一个财务数字很费时间。这个项目用 RAG 做年报问答：输入问题，程序先从 40 份年报里找出相关段落，再让大模型根据这些段落回答，并标明出自哪份年报的第几页。

检索、融合、过滤和评测都直接写在仓库里，没有用 LangChain 一类的框架，每一步都能单独测试和替换。

*English: question answering over 40 annual reports (FinanceBench) with vector search + BM25, RRF, reranking and metadata filtering. Answers cite report and page. Retrieval and answers are evaluated separately, with tuning and report questions kept apart.*

## 结果

数据是 FinanceBench 公开题里分层抽样的 50 题，固定种子拆成 25 道调参题和 25 道报告题。所有设置只在调参题上选，报告题只跑一次。

| 25 道报告题 | 证据页进前 5 | 证据页进前 10 | 模型判对 |
|---|---|---|---|
| 调参前：每块 400 token，取回 5 段 | 8（32%） | 只取 5 段 | 7（28%） |
| 调参后：每块 600 token，取回 15 段 | 10（40%） | 17（68%） | **14（56%）** |

逐级叠加的对比，50 题：

| 配置 | 证据页进前 5 | 模型判对 | 模型拒答 |
|---|---|---|---|
| 不检索，直接问模型 | 无 | 36% | 38% |
| 向量检索 | 40% | 34% | 36% |
| 加 BM25 | **24%** | 26% | 42% |
| 加重排序 | 28% | 32% | 32% |
| 加公司和年份过滤 | 38% | 38% | 38% |

逐题的名次和判分在 [`results/`](results/)。

## 两个排查结论

**加了关键词检索，命中率反而从 40% 降到 24%。** 逐题拆开 BM25 的得分后发现，usd、flow 这类在年报里到处出现的词把无关段落顶到了前面。例如其中一题，排第一的无关段落得 25.3 分，其中 12.1 分来自这两个词；正确的那一页只有 14.5 分，排在第 90。拆分得分的函数在 [`finrag/diagnose_retrieval.py`](finrag/diagnose_retrieval.py)。

**判对题数翻倍，主要靠多给模型看几段。** 正确页进前 5 只从 8 题变成 10 题，进前 10 从 8 题变成 17 题。切块大小在调参题上的差别只有 1 题。代价是每题输入变长，费用更高。

## 流程

```mermaid
flowchart LR
    P[年报 PDF] --> C[按页解析并切块<br/>带公司、年份、页码]
    C --> I[(向量 + 文本索引)]
    Q[问题] --> R[有对话历史时<br/>先改写成完整问题]
    R --> D[向量检索 前 30]
    R --> B[BM25 前 30]
    I --> D & B
    D & B --> F[RRF 合并]
    F --> M[按公司和年份过滤<br/>筛空则退回]
    M --> K[重排序 取前 15]
    K --> L[大模型生成]
    L --> V[核对引用<br/>去掉没取回过的页码]
```

| 文件 | 作用 |
|---|---|
| `finrag/parse.py`、`chunk.py` | 解析 PDF，按向量模型自己的分词器切块 |
| `finrag/index.py` | 向量检索、BM25、索引存取 |
| `finrag/retrieve.py` | RRF、重排序、抽取和应用过滤条件 |
| `finrag/generate.py` | 提示词、引用解析与核对 |
| `finrag/pipeline.py`、`app.py` | 完整流程和 FastAPI 接口 |
| `common/llm.py`、`cache.py` | 模型调用、本地缓存、累计花费上限 |
| `scripts/tune.py` | 逐项调参和一次性报告 |

向量模型是 `BAAI/bge-small-en-v1.5`，重排序模型是 `BAAI/bge-reranker-base`，都在本机运行。生成和判分用 DeepSeek，走 OpenAI 兼容接口，可以换成别的服务。

## 运行

不需要密钥，跑测试和离线演示：

```bash
pip install -r requirements-dev.txt
python -m pytest
python scripts/evaluate.py
```

离线演示用 5 道自编题和录好的回复，只证明流程能跑通，不代表真实成绩。

用真实年报启动服务：

```bash
pip install -r requirements.txt
cp .env.example .env                          # 填入 LLM_API_KEY
python scripts/download_data.py               # 下载前 10 份年报
python scripts/build_index.py                 # 切块并计算向量，不需要密钥
uvicorn finrag.app:app --port 8000            # 打开 http://127.0.0.1:8000/docs
```

默认索引每块 400 token。要用调参选出的 600 token 切块，按下面“复现评测”建好索引后设置 `FINRAG_INDEX=variant_600`。

```bash
curl -X POST http://127.0.0.1:8000/ask -H "Content-Type: application/json" \
     -d '{"question": "What was 3M capital expenditure in FY2018?"}'
```

复现评测：

```bash
python scripts/download_data.py --sample
python scripts/build_index.py --sample
python scripts/build_index_variants.py
python scripts/evaluate.py --data real --config all --with-answers --sample --run-id sample50
python scripts/tune.py --data real
python scripts/tune.py --data real --report
```

40 份年报切成 14,151 块，在一台没有独立显卡的笔记本上建索引约半小时。每题模型费用按分计，`.env` 里的 `LLM_BUDGET_CNY` 是累计上限，超过后拒绝新请求。

## 局限

- 报告题只有 25 道，判对率的 95% 区间是 37% 到 73%，只能当方向性结论。
- 答对与否由模型判定，没有人工复核。后来用第二个模型复核了 300 个判分，一致率是 73%，复核所用的模型没有留下记录。
- 每块 600 token 超过了向量模型 512 token 的上限，约一半的块在算向量时尾部被截掉。生成时用的仍是完整文字。
- BM25 没有去停用词，表格也只按纯文字处理，这是下一步最值得改的两处。
- 索引是一个 JSON 文件，启动时读进内存，适合几十份文档的规模。

## 数据和许可

代码用 MIT 许可。FinanceBench 由 Patronus AI 发布，许可是 [CC BY-NC 4.0](https://huggingface.co/datasets/PatronusAI/financebench)。仓库不包含题目原文和年报 PDF，需要自己下载；`fixtures/NOVA_2024_10K.pdf` 是测试用的虚构公司文件。
