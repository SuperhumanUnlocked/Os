def validate_event(event):
    if not isinstance(event, dict):
        raise ValueError("event must be a mapping")
    if not isinstance(event.get("id"), str):
        raise ValueError("id must be a string")
    if type(event.get("retryable")) is not bool:
        raise ValueError("retryable must be boolean")


def priority_of(event):
    return event.get("priority", 0)
