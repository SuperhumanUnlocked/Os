"""URL query strings."""
from urllib.parse import quote


def _encode(value):
    if isinstance(value, bool):
        value = "true" if value else "false"
    return quote(str(value), safe="")


def build_query(params):
    """A query string from a dict.

    Keys sorted; None values skipped; True/False written as true/false; keys
    and values percent-encoded with nothing left unescaped except letters,
    digits and _.-~, a space as %20.
    """
    parts = []
    for key in sorted(params):
        value = params[key]
        if value is None:
            continue
        parts.append(f"{_encode(key)}={_encode(value)}")
    return "&".join(parts)
