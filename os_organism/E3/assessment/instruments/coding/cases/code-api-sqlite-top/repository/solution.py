"""Order reporting with sqlite3."""


def top_customers(orders, limit):
    """The `limit` customers with the largest order totals.

    `orders` is a list of [customer, amount_cents] pairs; customer names are
    arbitrary text. Load the orders into an in-memory sqlite3 database and let
    SQL do the grouping and ordering. Return [customer, total_cents] pairs
    ordered by total descending, then customer ascending. Raise ValueError
    when limit < 0.
    """
    raise NotImplementedError
