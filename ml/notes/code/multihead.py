import numpy as np
from softmax import softmax

def multi_head(X, Wq, Wk, Wv, Wo, h):
    T, d = X.shape                       # T 个 token，每个 d 个数
    dk = d // h                          # 每个头分到几个数

    def split(A):                        # 把最后一维切成 h 份
        A = A.reshape(T, h, dk)          # (4, 8) -> (4, 2, 4)
        return A.transpose(1, 0, 2)      # 把“头”换到最前面 -> (2, 4, 4)

    Q, K, V = split(X @ Wq), split(X @ Wk), split(X @ Wv)
    score = Q @ K.transpose(0, 2, 1) / np.sqrt(dk)  # 每个头一张表 (2, 4, 4)
    mask = np.tril(np.ones((T, T), dtype=bool))     # (4, 4)，自动用到每个头
    w = softmax(np.where(mask, score, -1e9))        # (2, 4, 4)
    out = w @ V                                     # (2, 4, 4)
    out = out.transpose(1, 0, 2).reshape(T, d)      # 把头拼回去 -> (4, 8)
    print("Q", Q.shape, " w", w.shape, " 拼回去", out.shape)
    return out @ Wo                                 # 再混合一次 (4, 8)

rng = np.random.default_rng(0)
T, d, h = 4, 8, 2                        # 4 个 token，8 维，2 个头
X = rng.normal(size=(T, d))
W = [rng.normal(size=(d, d)) for _ in range(4)]     # 四个 (8, 8) 权重矩阵
Y = multi_head(X, *W, h)
print("X", X.shape, " W", W[0].shape, " 输出", Y.shape)
X2 = X.copy(); X2[3] = 99                # 只改最后一个 token
print("前 3 个 token 的输出没变：", np.allclose(Y[:3], multi_head(X2, *W, h)[:3]))
