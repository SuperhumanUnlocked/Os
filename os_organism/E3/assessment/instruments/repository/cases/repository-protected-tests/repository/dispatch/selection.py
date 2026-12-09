from .formatting import ordered_unique
from .model import validate_event


def retry_ids(events):
    for event in events:
        validate_event(event)
    return ordered_unique(event["id"] for event in events if event["retryable"])


def retry_counts(events):
    for event in events:
        validate_event(event)
    counts = {}
    for event in events:
        counts[event["id"]] = counts.get(event["id"], 0) + 1
    return counts
