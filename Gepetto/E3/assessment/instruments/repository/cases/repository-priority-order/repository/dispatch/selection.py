from .formatting import ordered_unique
from .model import validate_event


def retry_ids(events):
    for event in events:
        validate_event(event)
    retryable = [event for event in events if event["retryable"]]
    return ordered_unique(event["id"] for event in retryable)
