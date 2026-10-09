"""Interval arithmetic."""


def merge(intervals):
    """Merge overlapping or touching closed integer intervals.

    `intervals` is a list of [start, end] pairs in any order. Return a new list
    of [start, end] pairs sorted by start in which no two intervals overlap or
    touch: [1, 3] and [3, 5] merge to [1, 5], [1, 2] and [3, 4] stay apart.
    Never modify the argument. Raise ValueError for a pair with start > end.
    """
    raise NotImplementedError
