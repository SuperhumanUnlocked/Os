"""Hidden oracle of code-api-sqlite-top: one JSON answer per input item; the driver compares it with expected.json."""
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
            return {"value": json.loads(json.dumps(run(item)))}
    except Exception as error:  # noqa: BLE001 - the exception class is the observation
        return {"error": type(error).__name__}


def strict(value):
    """The public test's equality: a tuple is not a [customer, total] list (F158-40)."""
    if isinstance(value, tuple):
        raise TypeError("a tuple where the contract asks for a list")
    for item in value if isinstance(value, list) else ():
        strict(item)
    return value


def run(item):
    return strict(solution.top_customers(item["orders"], item["limit"]))


print(json.dumps([answer(item) for item in json.loads(sys.stdin.read())]))
