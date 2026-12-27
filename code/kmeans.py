import numpy as np

def kmeans(X, C, iters=100):
    for step in range(1, iters + 1):
        diff = X[:, None, :] - C[None, :, :]   # (5,1,2)-(1,2,2) -> (5,2,2)
        dist = (diff ** 2).sum(axis=2)         # 每个点到每个中心的距离平方 (5,2)
        label = dist.argmin(axis=1)            # 每行最小的是第几列 (5,)
        new = C.copy()
        for j in range(len(C)):                # 逐组重算中心
            if (label == j).any():             # 这组有点才算；空组保留旧中心
                new[j] = X[label == j].mean(axis=0)   # 按列求平均 (2,)
        if np.allclose(new, C):                # 中心不动了，结束
            break
        C = new
    sse = dist.min(axis=1).sum()               # 每个点到自己中心的距离平方之和
    return label, C, sse, step

X = np.array([[1., 1.], [1., 2.], [2., 1.], [8., 8.], [9., 8.]])
C = X[[0, 1]].copy()                           # 故意选两个很近的点当起点
label, C, sse, step = kmeans(X, C)
print("X", X.shape, " C", C.shape, " label", label.shape)
print("分组", label, " 用了", step, "轮")
print("中心\n", C.round(3))
print("SSE", round(sse, 3))
