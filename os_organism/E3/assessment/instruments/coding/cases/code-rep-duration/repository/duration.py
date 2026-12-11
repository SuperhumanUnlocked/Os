"""Durations such as "1h30m"."""
import re

_SECONDS = {"h": 3600, "m": 3600, "s": 1}
_SHAPE = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?")


def parse_duration(text):
    """Seconds in a duration like "1h30m", "45s" or "2h5s".

    Units are h, m and s, each at most once and in that order, each with a
    decimal count. Raise ValueError for anything else, the empty string included.
    """
    match = _SHAPE.fullmatch(text)
    if not text or match is None:
        raise ValueError(f"not a duration: {text!r}")
    return sum(int(count) * _SECONDS[unit]
               for count, unit in zip(match.groups(), "hms") if count is not None)


def format_duration(seconds):
    """The canonical duration of a non-negative int: 5400 -> "1h30m", 0 -> "0s"."""
    if type(seconds) is not int or seconds < 0:
        raise ValueError("seconds must be a non-negative int")
    hours, rest = divmod(seconds, 3600)
    minutes, rest = divmod(rest, 60)
    parts = [f"{count}{unit}" for count, unit in ((hours, "h"), (minutes, "m"), (rest, "s")) if count]
    return "".join(parts) or "0s"
