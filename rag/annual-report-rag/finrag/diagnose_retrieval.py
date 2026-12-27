"""排查检索结果：BM25 逐词得分、页码偏移、重排序前后的名次变化。"""


def term_contributions(terms, tf, idf, length, avg_length):
    """按 BM25 拆出一个块里各查询词贡献的分数。"""
    scores = {}
    penalty = 1.5 * (0.25 + 0.75 * length / avg_length)
    for term in terms:
        count = tf.get(term, 0)
        value = idf.get(term, 0) * count * 2.5 / (count + penalty)
        scores[term] = scores.get(term, 0) + value
    for term in scores:
        scores[term] = round(scores[term], 4)
    return scores


def page_shift_rates(rows):
    """比较标准证据前一页、原页和后一页在前五块中的命中率。"""
    rates = {}
    for offset in (-1, 0, 1):
        count = 0
        for gold, hits in rows:
            for doc, page in gold:
                if (doc, page + offset) in hits[:5]:
                    count += 1
                    break
        rates[offset] = count / len(rows) if rows else 0.0
    return rates


def rank_changes(pairs):
    """分别统计进入、跌出、上升、下降、持平和两次未命中。"""
    counts = dict(entered=0, lost=0, up=0, down=0, same=0, missed=0)
    for before, after in pairs:
        if before is None and after is None:
            counts["missed"] += 1
        elif before is None:
            counts["entered"] += 1
        elif after is None:
            counts["lost"] += 1
        elif after < before:
            counts["up"] += 1
        elif after > before:
            counts["down"] += 1
        else:
            counts["same"] += 1
    return counts
