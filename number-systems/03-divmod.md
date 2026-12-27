# divmod：一次拿到商和余数

`divmod` 是 Python 的**内置函数**，一次同时返回**商和余数**，不需要 import：

```python
divmod(17, 5)   # (3, 2)，因为 17 = 5 × 3 + 2
```

对整数来说，它等价于：

```python
(a // b, a % b)
```

名字来自 **div**ision（除法）+ **mod**ulo（取余）。

## 在加法题里的作用

```python
carry, digit = divmod(x + y + carry, 10)
```

除以 10 时，**商就是进位，余数就是当前位要写的数字**。例如 9 + 9 + 进位 1 = 19：

```python
carry, digit = divmod(19, 10)   # carry = 1, digit = 9
```

也就是"写 9 进 1"。它返回的是一个元组，左边用两个变量分别接收，这叫**元组解包**。不用 `divmod` 的话，可以写成：

```python
total = x + y + carry
carry = total // 10
digit = total % 10
```

两种写法结果相同，选你觉得好读的即可。

## 其他常见用法

```python
minutes, seconds = divmod(200, 60)   # 3 分 20 秒
row, col = divmod(7, 3)              # 一维下标 7 在 3 列的表格中：第 2 行第 1 列（从 0 开始）
```

## 注意负数

Python 的 `//` 是**向下取整**，不是向 0 取整，所以：

```python
divmod(-7, 3)   # (-3, 2)，因为 -7 = 3 × (-3) + 2
```

而 C++/Java 中 `-7 / 3` 是 `-2`，`-7 % 3` 是 `-1`。所以前面处理负数时，我们先把符号分离出来，只对绝对值逐位计算，就不会碰到这个差异。
