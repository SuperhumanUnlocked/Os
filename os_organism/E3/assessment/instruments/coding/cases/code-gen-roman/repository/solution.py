"""Roman numerals."""


def to_roman(number):
    """The canonical Roman numeral of an int in 1..3999 ("MCMXCIV" for 1994).

    Raise ValueError outside that range.
    """
    raise NotImplementedError


def from_roman(numeral):
    """The int of a canonical, upper-case Roman numeral in 1..3999.

    A numeral is canonical when it is exactly what `to_roman` returns for its
    value: "IV" is canonical, "IIII", "VX" and "iv" are not. Raise ValueError
    for a non-canonical or empty numeral.
    """
    raise NotImplementedError
