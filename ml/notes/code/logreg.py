import numpy as np

def sigmoid(z):
    return 1 / (1 + np.exp(-z))              # 任意数变成 0 到 1

def train(X, y, lr=0.5, steps=5000):
    n, d = X.shape
    w, b = np.zeros(d), 0.0                  # 一层模型从 0 开始没问题
    for i in range(steps):
        p = sigmoid(X @ w + b)               # (6,1)@(1,) -> (6,)，每人一个概率
        err = p - y                          # 预测 - 答案 (6,)
        w -= lr * X.T @ err / n              # (1,6)@(6,) -> (1,)，和 w 同形状
        b -= lr * err.mean()                 # 一个数
        if i in (0, steps - 1):              # 打印第一轮更新前和最后一轮更新前的 loss
            loss = -(y * np.log(p) + (1 - y) * np.log(1 - p)).mean()
            print("第", i + 1, "轮 loss", round(loss, 4))
    return w, b

X = np.array([[1.], [2.], [3.], [5.], [6.], [7.]])   # 学习小时数，6 行 1 列
y = np.array([0, 0, 0, 1, 1, 1])                     # 有没有及格
w, b = train(X, y)
print("X", X.shape, " w", w.shape, " X.T", X.T.shape)
print("学 3、4、5 小时的及格概率", sigmoid(np.array([[3.], [4.], [5.]]) @ w + b).round(3))
