"""Shopping cart totals."""
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def subtotal(items):
    """The exact sum of unit_price * quantity over [name, unit_price, quantity] items.

    unit_price is a decimal string, quantity an int >= 0 (else ValueError).
    """
    amount = Decimal(0)
    for _name, unit_price, quantity in items:
        if type(quantity) is not int or quantity < 0:
            raise ValueError("quantity must be a non-negative int")
        amount += Decimal(unit_price) * quantity
    return amount


def total(items, coupon=None):
    """The total of `items` as a string with two decimals.

    Without a coupon: the subtotal rounded half up to cents. "FLAT5": the
    subtotal minus 5.00, never below 0.00, rounded half up to cents. Any
    other coupon raises ValueError.
    """
    amount = subtotal(items)
    if coupon == "FLAT5":
        amount = max(amount - 5, Decimal(0))
    elif coupon is not None:
        raise ValueError(f"unknown coupon {coupon!r}")
    return str(amount.quantize(CENT, rounding=ROUND_HALF_UP))
