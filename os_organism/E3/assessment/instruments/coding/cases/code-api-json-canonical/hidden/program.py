"""Hidden oracle of code-api-json-canonical: one JSON answer per input item (`items.strict_value`, prepended); the driver compares it with expected.json."""
import contextlib
import io
import json
import sys

sys.path.append("/workspace")
with contextlib.redirect_stdout(io.StringIO()):
    import solution  # noqa: E402 - the candidate module, after the stdlib


def answer(item):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return {"value": strict_value(run(item))}
    except Exception as error:  # noqa: BLE001 - the exception class is the observation
        return {"error": type(error).__name__}


import datetime  # noqa: E402
import decimal  # noqa: E402


def build(value):
    if isinstance(value, list):
        return [build(element) for element in value]
    if not isinstance(value, dict):
        return value
    if "$set" in value:
        return set(build(element) for element in value["$set"])
    if "$frozenset" in value:
        return frozenset(value["$frozenset"])
    if "$tuple" in value:
        return tuple(build(element) for element in value["$tuple"])
    if "$date" in value:
        return datetime.date.fromisoformat(value["$date"])
    if "$datetime" in value:
        return datetime.datetime.fromisoformat(value["$datetime"])
    if "$decimal" in value:
        return decimal.Decimal(value["$decimal"])
    if "$object" in value:
        return object()
    return {key: build(element) for key, element in value.items()}


def run(item):
    return solution.canonical(build(item["value"]))


print(json.dumps([answer(item) for item in json.loads(sys.stdin.read())]))
