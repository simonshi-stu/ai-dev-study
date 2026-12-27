import math
import numpy as np

docs = ["apple revenue 2023 grew".split(),            # 文段 0：正确答案
        "apple iphone sales fell".split(),            # 文段 1
        "revenue policy revenue rule".split()]        # 文段 2：只是反复出现 revenue
query = "apple revenue 2023".split()

def bm25(q, docs, k1=1.5, b=0.75):
    N, avg = len(docs), sum(map(len, docs)) / len(docs)
    out = []
    for d in docs:
        s = 0
        for w in q:
            n = sum(w in x for x in docs)             # 几篇文段里有这个词
            idf = math.log(1 + (N - n + 0.5) / (n + 0.5))      # 少见的词分高
            tf = d.count(w)                           # 在这一篇里出现几次
            s += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(d) / avg))
        out.append(s)
    return np.array(out)                              # 形状 (3,)

def cosine(q, D):                                     # q: (2,)，D: (3, 2)
    return D @ q / (np.linalg.norm(D, axis=1) * np.linalg.norm(q))

def rrf(rankings, k=60):                              # 只看名次，不看原始分数
    s = {}
    for r in rankings:
        for pos, i in enumerate(r, start=1):          # 名次从 1 开始
            s[i] = s.get(i, 0) + 1 / (k + pos)
    return sorted(s, key=s.get, reverse=True), s

q_vec = np.array([3., 4.])                            # 真实向量由 embedding 模型给出
D_vec = np.array([[4., 3.], [3., 3.5], [1., 0.]])     # 这里手写 2 维，方便看
s1, s2 = bm25(query, docs), cosine(q_vec, D_vec)
r1, r2 = [np.argsort(-s).tolist() for s in (s1, s2)]  # 分数从高到低的编号
order, score = rrf([r1, r2])
print("BM25 ", s1.round(2), "名次", r1)
print("向量 ", s2.round(2), "名次", r2)
print("RRF  ", {i: round(score[i], 4) for i in order})

gold = [0, 2, 1]                                      # 三道题的正确文段
found = [[0, 1], [1, 0], [2, 1]]                      # 每道题检索到的前 2 名
rank = [f.index(g) + 1 if g in f else None for g, f in zip(gold, found)]
print("hit@2 =", round(sum(r is not None for r in rank) / 3, 2),
      " MRR =", sum(1 / r for r in rank if r) / 3)
