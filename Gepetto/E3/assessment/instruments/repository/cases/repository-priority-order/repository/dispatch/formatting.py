def ordered_unique(values):
    return sorted(set(values))


def by_priority(pairs):
    """IDs of (id, priority) pairs: each ID once at its highest priority, highest first, then by ID."""
    best = {}
    for identifier, priority in pairs:
        best[identifier] = max(priority, best.get(identifier, priority))
    return sorted(best, key=lambda identifier: (-best[identifier], identifier))
