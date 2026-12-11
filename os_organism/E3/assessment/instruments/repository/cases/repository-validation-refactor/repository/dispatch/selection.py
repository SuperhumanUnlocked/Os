def _check(event):
    if not isinstance(event, dict):
        raise ValueError("event must be a mapping")
    if not isinstance(event.get("id"), str):
        raise ValueError("id must be a string")
    if type(event.get("retryable")) is not bool:
        raise ValueError("retryable must be boolean")


def _sorted_unique(values):
    return sorted(set(values))


def retry_ids(events):
    for event in events:
        _check(event)
    return _sorted_unique(event["id"] for event in events if event["retryable"])
