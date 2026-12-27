def merge(intervals):
    intervals.sort(key=lambda p: p[0])     # 按起点从小到大排
    out = [list(intervals[0])]             # 先放进第一个区间
    for s, e in intervals[1:]:
        if s <= out[-1][1]:                # 起点在上一个区间里：重叠
            out[-1][1] = max(out[-1][1], e)    # 把上一个区间拉长
        else:
            out.append([s, e])             # 不重叠：新开一个区间
    return out

print(merge([[1, 3], [8, 10], [2, 6], [15, 18]]))
