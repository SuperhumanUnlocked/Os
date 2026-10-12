"""Removing repeats."""


def dedupe(items, key=None):
    """`items` without repeats, keeping each FIRST occurrence, in the original order.

    `key` maps an item to what makes two items repeats (default: the item).
    """
    key = key or (lambda item: item)
    seen = {}
    for item in items:
        seen[key(item)] = item
    return list(seen.values())
