"""Run-length encoding."""


def encode(text):
    """Run-length encode `text`.

    Each maximal run of one character becomes the character followed by the
    run length in decimal: encode("aaab") == "a3b1". `text` must not contain
    decimal digits; raise ValueError if it does.
    """
    raise NotImplementedError


def decode(encoded):
    """Invert `encode`.

    A count may have several digits: decode("a12") is twelve "a". Raise
    ValueError for malformed input: a character without a count, a count of
    zero, a count with a leading zero, or a count where a character belongs.
    """
    raise NotImplementedError
