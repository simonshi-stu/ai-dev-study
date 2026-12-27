"""Four interview drills. Run all examples with: py -B drills.py"""

from collections import deque
import doctest


def two_sum(nums: list[int], target: int) -> tuple[int, int] | None:
    """Return indices of two distinct entries, or None if no pair exists.

    >>> two_sum([3, 3], 6)
    (0, 1)
    >>> two_sum([3], 6) is None
    True
    >>> two_sum([], 0) is None
    True
    >>> two_sum([-4, 8, 1], -3)
    (0, 2)
    >>> two_sum([1, 2, 4], 8) is None
    True
    """
    seen = {}
    for right, value in enumerate(nums):
        needed = target - value
        if needed in seen:
            return seen[needed], right
        seen[value] = right
    return None


def first_at_least(nums: list[int], threshold: int) -> int:
    """Return the first qualifying index in a nondecreasing list, or its length.

    >>> first_at_least([1, 3, 3, 7], 3)
    1
    >>> first_at_least([], 2)
    0
    >>> first_at_least([3, 3], 2)
    0
    >>> first_at_least([3, 3], 4)
    2
    >>> first_at_least([1, 3, 7], 4)
    2
    """
    left, right = 0, len(nums)
    while left < right:
        mid = (left + right) // 2
        if nums[mid] < threshold:
            left = mid + 1
        else:
            right = mid
    return left


def merge_stays(stays: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Merge strictly overlapping nonempty stays, leaving the input unchanged.

    >>> merge_stays([(1, 3), (3, 5)])
    [(1, 3), (3, 5)]
    >>> merge_stays([(6, 8), (2, 7), (1, 3)])
    [(1, 8)]
    >>> merge_stays([(1, 8), (2, 4), (1, 8), (7, 9), (11, 12)])
    [(1, 9), (11, 12)]
    >>> merge_stays([])
    []
    >>> merge_stays([(2, 3)])
    [(2, 3)]
    >>> merge_stays([(2, 2)])
    Traceback (most recent call last):
        ...
    ValueError: check-in must precede check-out
    >>> merge_stays([(5, 3)])
    Traceback (most recent call last):
        ...
    ValueError: check-in must precede check-out
    """
    merged = []
    for start, end in sorted(stays):
        if start >= end:
            raise ValueError("check-in must precede check-out")
        if merged and start < merged[-1][1]:
            previous_start, previous_end = merged[-1]
            merged[-1] = (previous_start, max(previous_end, end))
        else:
            merged.append((start, end))
    return merged


def shortest_hops(graph: dict[str, list[str]], source: str, target: str) -> int:
    """Return the minimum directed edge count, or -1 if unreachable.

    >>> shortest_hops({"A": ["B"]}, "A", "B")
    1
    >>> shortest_hops({}, "A", "A")
    0
    >>> shortest_hops({"A": ["B"]}, "B", "A")
    -1
    >>> shortest_hops({"A": ["A", "B", "B"], "B": ["A"]}, "A", "Z")
    -1
    >>> shortest_hops({"A": ["B", "C"], "B": ["D"], "D": ["T"], "C": ["T"]}, "A", "T")
    2
    """
    queue = deque([(source, 0)])
    seen = {source}
    while queue:
        node, hops = queue.popleft()
        if node == target:
            return hops
        for neighbor in graph.get(node, []):
            if neighbor not in seen:
                seen.add(neighbor)
                queue.append((neighbor, hops + 1))
    return -1


if __name__ == "__main__":
    failures, examples = doctest.testmod()
    print(f"{examples - failures}/{examples} examples passed")
    raise SystemExit(1 if failures else 0)
