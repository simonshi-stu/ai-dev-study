"""用字符串逐位计算大整数：加、减、乘，支持负数。直接运行会看到竖式的每一步。"""


def add(a: str, b: str) -> str:
    """两个非负整数相加。从个位开始，每次只算一位，carry 是进位。"""
    i, j, carry, res = len(a) - 1, len(b) - 1, 0, []
    while i >= 0 or j >= 0 or carry:           # 最后剩下的进位也要写出来
        x = int(a[i]) if i >= 0 else 0         # 短的那个数用 0 补
        y = int(b[j]) if j >= 0 else 0
        carry, digit = divmod(x + y + carry, 10)   # 商是进位，余数写在当前位
        res.append(str(digit))
        i, j = i - 1, j - 1
    return "".join(reversed(res)).lstrip("0") or "0"


def sub(a: str, b: str) -> str:
    """要求 a >= b >= 0。不够减就向高位借 1，也就是当前位加 10。"""
    res, borrow = [], 0
    for x, y in zip(reversed(a), reversed(b.zfill(len(a)))):
        d = int(x) - int(y) - borrow
        borrow = 1 if d < 0 else 0
        res.append(str(d + 10 * borrow))
    return "".join(reversed(res)).lstrip("0") or "0"


def parse(s: str) -> tuple[bool, str]:
    """拆成（是否为负，绝对值），去掉前面多余的 0。"""
    return s.startswith("-"), s.lstrip("+-").lstrip("0") or "0"


def signed_add(a: str, b: str) -> str:
    (neg_a, a), (neg_b, b) = parse(a), parse(b)
    if neg_a == neg_b:                         # 同号：绝对值相加，符号不变
        neg, res = neg_a, add(a, b)
    elif (len(a), a) >= (len(b), b):           # 异号：大的减小的，符号跟大的走
        neg, res = neg_a, sub(a, b)            # 先比长度，因为字符串 '9' > '10'
    else:
        neg, res = neg_b, sub(b, a)
    return "-" + res if neg and res != "0" else res


def multiply(a: str, b: str) -> str:
    """m 位乘 n 位，结果最多 m+n 位。a[i]*b[j] 落在 i+j+1，进位落在 i+j。"""
    (neg_a, a), (neg_b, b) = parse(a), parse(b)
    res = [0] * (len(a) + len(b))
    for i in range(len(a) - 1, -1, -1):
        for j in range(len(b) - 1, -1, -1):
            cur = int(a[i]) * int(b[j]) + res[i + j + 1]
            res[i + j + 1] = cur % 10
            res[i + j] += cur // 10
    s = "".join(map(str, res)).lstrip("0") or "0"
    return "-" + s if neg_a != neg_b and s != "0" else s


class Node:
    def __init__(self, val=0, next=None):
        self.val, self.next = val, next


def add_list(p, q):
    """链表写法，低位在前（LeetCode 第 2 题）。"""
    dummy = tail = Node()
    carry = 0
    while p or q or carry:
        carry, digit = divmod((p.val if p else 0) + (q.val if q else 0) + carry, 10)
        tail.next = Node(digit)
        tail, p, q = tail.next, p.next if p else None, q.next if q else None
    return dummy.next


def to_bits(x: int, n: int = 8) -> str:
    """n 位补码。x & (2**n - 1) 就是只留下最后 n 位。"""
    if not -(1 << n - 1) <= x < 1 << n - 1:
        raise ValueError(f"{n} 位有符号整数放不下 {x}")
    return format(x & (1 << n) - 1, f"0{n}b")


def from_bits(s: str) -> int:
    """最高位的权重是负的。"""
    return int(s, 2) - (1 << len(s)) * (s[0] == "1")


if __name__ == "__main__":
    a, b, carry = "1111", "9999", 0
    for name, x, y in zip(("个位", "十位", "百位", "千位"), reversed(a), reversed(b)):
        old, (carry, digit) = carry, divmod(int(x) + int(y) + carry, 10)
        print(f"{name}: {x}+{y}+{old} = {carry * 10 + digit:2} → 写 {digit} 进 {carry}")
    print("结果:", add(a, b), " 7 + (-10) =", signed_add("7", "-10"), " -12 × 34 =", multiply("-12", "34"))
    for x in (13, 127, -128, -1, -5):
        print(f"{x:>4} = {to_bits(x)}")
    print("127 + 1 只留 8 位:", from_bits(format((127 + 1) & 255, "08b")))
