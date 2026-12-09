"""Bill splitting."""


def split_bill(total, people):
    """Split `total`, a decimal string such as "100.00", into `people` shares of whole cents.

    Shares differ by at most one cent, larger shares first, and add up to
    `total` exactly. Return the shares as strings with exactly two decimals.
    Raise ValueError when `people` is not a positive int, or `total` is not a
    decimal number, is negative, or has more than two decimal places.
    """
    raise NotImplementedError
