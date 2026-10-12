from .model import validate_event
from .formatting import ordered_unique


def retry_ids(events):
    for event in events:
        validate_event(event)
    return ordered_unique(event["id"] for event in events)
