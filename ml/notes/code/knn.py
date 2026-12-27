import numpy as np
from collections import Counter

def knn(X, y, q, k):
    dist = np.sqrt(((X - q) ** 2).sum(axis=1))  # (5,2)-(2,) -> (5,2)，按行求和 -> (5,)
    near = np.argsort(dist)[:k]                 # 距离从小到大，取前 k 个的下标
    vote = Counter(y[near].tolist())            # 数一数每一类有几票
    return vote.most_common(1)[0][0], dist      # 票数最多的类别

X = np.array([[1, 2], [2, 3], [4, 4], [5, 3], [4, 1]])
y = np.array(["好评", "好评", "差评", "差评", "差评"])
q = np.array([2, 2])                            # 新样本
print("X", X.shape, " q", q.shape)
print("距离", knn(X, y, q, 3)[1].round(2))
print("K=3 ->", knn(X, y, q, 3)[0])
print("K=5 ->", knn(X, y, q, 5)[0])
