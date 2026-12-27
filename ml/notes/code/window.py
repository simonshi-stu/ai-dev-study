def longest_unique(s):
    last = {}                 # 每个字符上次出现的位置
    left = best = 0           # 窗口左边界、目前最长
    for i, ch in enumerate(s):
        if ch in last and last[ch] >= left:   # 这个字符在窗口里重复了
            left = last[ch] + 1               # 左边界跳到重复字符的后面
        last[ch] = i                          # 记下新位置
        best = max(best, i - left + 1)        # 窗口长度 = 右 - 左 + 1
        print(i, ch, "窗口", s[left:i + 1], "最长", best)
    return best

print("答案", longest_unique("abcabb"))
