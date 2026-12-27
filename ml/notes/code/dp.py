def max_subarray(a):
    cur = best = a[0]                  # cur：必须以当前数结尾的最大和
    for x in a[1:]:
        cur = max(x, cur + x)          # 自己重新开始，或接在前面后面
        best = max(best, cur)          # 记录见过的最大值
        print("数", x, " cur", cur, " best", best)
    return best

print("答案", max_subarray([-2, 1, -3, 4, -1, 2, 1, -5, 4]))
