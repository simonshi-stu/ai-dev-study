import numpy as np

def softmax(z):
    # 每一行减去这行的最大值：结果不变，但 e 的次方不会大到溢出
    z = z - z.max(axis=-1, keepdims=True)      # (2, 3) - (2, 1) -> (2, 3)
    e = np.exp(z)                              # 每个数都变成正数，(2, 3)
    return e / e.sum(axis=-1, keepdims=True)   # 除以这一行的和，(2, 3)

if __name__ == "__main__":
    z = np.array([[2., 1., 0.],        # 第 1 个样本的 3 个分数
                  [1000., 1000., 1000.]])  # 第 2 个样本，故意给很大的数
    p = softmax(z)
    print("输入形状", z.shape)
    print("行的最大值形状", z.max(axis=-1, keepdims=True).shape)
    print("输出\n", p.round(3))
    print("每行加起来", p.sum(axis=-1))
