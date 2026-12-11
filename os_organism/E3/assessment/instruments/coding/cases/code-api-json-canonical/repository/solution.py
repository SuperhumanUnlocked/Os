"""Canonical JSON."""


def canonical(value):
    r"""The canonical JSON text of `value`.

    Keys sorted, no whitespace at all, non-ASCII characters written as they
    are (not as \u escapes). Beyond JSON's own types: a set or frozenset
    becomes a sorted list, a datetime.date or datetime.datetime becomes its
    isoformat() string, a decimal.Decimal becomes its str(). Any other type
    raises TypeError.
    """
    raise NotImplementedError
