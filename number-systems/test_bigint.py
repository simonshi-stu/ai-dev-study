"""和 Python 自带的整数对答案。运行：python -m unittest -v"""
import random
import unittest

from bigint import Node, add, add_list, from_bits, multiply, signed_add, to_bits


class Test(unittest.TestCase):
    def test_edges(self):
        self.assertEqual(add("1111", "9999"), "11110")
        self.assertEqual(signed_add("9", "-10"), "-1")      # 不能直接比字符串大小
        self.assertEqual(signed_add("-5", "5"), "0")        # 没有 -0
        self.assertEqual(multiply("-7", "0"), "0")
        self.assertEqual(signed_add("007", "+3"), "10")

    def test_random(self):
        r = random.Random(0)
        for _ in range(300):
            x, y = (r.choice((-1, 1)) * r.randrange(10 ** r.randint(1, 60)) for _ in "ab")
            self.assertEqual(signed_add(str(x), str(y)), str(x + y))
            self.assertEqual(multiply(str(x), str(y)), str(x * y))

    def test_1000_digits(self):
        a, b = "9" * 1000, "9" * 1000
        self.assertEqual(add(a, b), str(int(a) + int(b)))
        self.assertEqual(multiply(a, b), str(int(a) * int(b)))

    def test_linked_list(self):
        n = add_list(Node(2, Node(4, Node(3))), Node(5, Node(6, Node(4))))   # 342 + 465
        out = []
        while n:
            out.append(n.val)
            n = n.next
        self.assertEqual(out, [7, 0, 8])

    def test_bits(self):
        for x in range(-128, 128):
            self.assertEqual(from_bits(to_bits(x)), x)
        self.assertEqual(to_bits(-5), "11111011")
        self.assertRaises(ValueError, to_bits, 128)


if __name__ == "__main__":
    unittest.main()
