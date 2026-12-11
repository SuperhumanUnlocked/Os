"""Searching in sorted lists."""


def find_first(values, target):
    """Index of the first occurrence of `target` in the sorted list `values`, or -1."""
    lo, hi = 0, len(values)
    while lo < hi:
        mid = (lo + hi) // 2
        if values[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    if lo < len(values) and values[lo] == target:
        return lo
    return -1


def find_last(values, target):
    """Index of the last occurrence of `target` in the sorted list `values`, or -1."""
    lo, hi = 0, len(values)
    while lo < hi:
        mid = (lo + hi) // 2
        if values[mid] <= target:
            lo = mid + 1
        else:
            hi = mid
    if lo > 0 and values[lo - 1] == target:
        return lo - 1
    return -1


def count(values, target):
    """How many times `target` occurs in the sorted list `values`."""
    first = find_first(values, target)
    return 0 if first < 0 else find_last(values, target) - first + 1
