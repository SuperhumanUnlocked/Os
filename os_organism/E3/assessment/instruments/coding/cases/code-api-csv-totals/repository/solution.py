"""CSV reporting."""


def customer_totals(csv_text):
    """The total amount per customer in CSV text.

    The first row is a header naming the columns `customer`, `amount` and
    `note` in any order. Fields follow RFC 4180 quoting: a quoted field may
    contain commas, line breaks and quotes written as "". `amount` is a
    decimal string with at most two decimals, such as "12.50". Return a list
    of [customer, total] pairs sorted by customer, each total a string with
    exactly two decimals.
    """
    raise NotImplementedError
