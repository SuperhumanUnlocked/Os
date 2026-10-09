"""Hidden oracle of code-api-csv-totals: one JSON answer per input item; the driver compares it with expected.json."""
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


def run(item):
    return [list(pair) for pair in solution.customer_totals(item["csv"])]


print(json.dumps([answer(item) for item in json.loads(sys.stdin.read())]))
