import numpy as np
from softmax import softmax                  # 用上一题写好的函数

def attention(Q, K, V, mask=None):
    d = Q.shape[-1]                          # 每个 token 用几个数表示
    score = Q @ K.T / np.sqrt(d)             # (3,2)@(2,3) -> (3,3)，两两算相似度
    if mask is not None:
        score = np.where(mask, score, -1e9)  # 不能看的位置给很小的分数
    w = softmax(score)                       # 每一行变成权重，(3,3)
    return w @ V, w                          # (3,3)@(3,2) -> (3,2)，按权重混合

X = np.array([[1., 0.],                      # 第 1 个 token
              [0., 1.],                      # 第 2 个 token
              [1., 1.]])                     # 第 3 个 token
mask = np.tril(np.ones((3, 3), dtype=bool))  # 左下角是 True：只能看前面和自己
out, w = attention(X, X, X, mask)            # 为了好算，Q、K、V 都直接用 X
print("X", X.shape, " 权重 w", w.shape, " 输出", out.shape)
print("mask\n", mask.astype(int))
print("权重\n", w.round(3))
print("输出\n", out.round(3))
