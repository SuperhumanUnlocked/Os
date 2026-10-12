"""Series statistics."""


def cumulative(values):
    """Running totals: cumulative([1, 2, 3]) == [1, 3, 6]."""
    totals = []
    running = 0
    for value in values:
        running += value
        totals.append(running)
    return totals


def moving_average(values, window):
    """The average of every full window of `window` consecutive values, in order.

    Each average is a float rounded to 2 decimals. Raise ValueError when
    window < 1 or window > len(values).
    """
    if window < 1 or window > len(values):
        raise ValueError("bad window")
    averages = []
    for start in range(len(values) - window):
        chunk = values[start:start + window]
        averages.append(round(sum(chunk) / window, 2))
    return averages
