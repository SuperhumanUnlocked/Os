"""Calendar arithmetic."""


def add_months(day, months):
    """The ISO date (YYYY-MM-DD) that is `months` calendar months after `day`.

    `day` is an ISO date string, `months` an int and may be negative. When the
    target month is shorter, clamp to its last day:
    add_months("2024-01-31", 1) == "2024-02-29". Raise ValueError for an
    invalid date.
    """
    raise NotImplementedError
