"""Configuration layering."""
import copy


def merge(base, override):
    """Deep-merge `override` into a copy of `base` and return the copy.

    Nested dicts merge key by key; any other value in `override` (a list
    included) replaces the base value. Neither argument is modified.
    """
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result
