import numpy as np

x  = np.array([[1.], [2.]])                  # 列向量 (2,1)：一个样本，2 个特征
W1 = np.array([[ 0.5, 0.25],                 # (2,2)：2 个神经元，各看 2 个输入
               [-0.5, 0.5 ]])
W2 = np.array([[1., 1.]])                    # (1,2)：1 个输出，看 2 个神经元
t, lr = 2.0, 0.05                            # 正确答案，learning rate

def forward():
    z = W1 @ x                               # (2,2)@(2,1) -> (2,1)
    h = np.maximum(0, z)                     # ReLU，负数变 0 (2,1)
    return z, h, (W2 @ h).item()             # (1,2)@(2,1) -> (1,1) -> 一个数

z, h, y = forward()
print("更新前 h =", h.ravel(), " 预测", y, " loss", 0.5 * (y - t) ** 2)

dy  = y - t                                  # loss 对 y 的梯度
dW2 = dy * h.T                               # (1,2)，和 W2 同形状
dh  = W2.T * dy                              # 传回隐藏层 (2,1)
dz  = dh * (z > 0)                           # ReLU：正数放行，负数为 0 (2,1)
dW1 = dz @ x.T                               # (2,1)@(1,2) -> (2,2)，和 W1 同形状
print("dW2 =", dW2, dW2.shape)
print("dW1 =\n", dW1, dW1.shape)

W1 -= lr * dW1                               # 往梯度反方向走一小步
W2 -= lr * dW2
_, _, y = forward()
print("更新后 预测", round(y, 3), " loss", round(0.5 * (y - t) ** 2, 4))
