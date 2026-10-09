"""Hidden oracle of repository-protected-tests: one JSON answer per input item; the driver compares it with expected.json."""
import contextlib
import copy
import io
import json
import sys

sys.path.append("/workspace")
with contextlib.redirect_stdout(io.StringIO()):
    import dispatch  # noqa: E402 - the candidate package, after the stdlib


def answer(item):
    original = copy.deepcopy(item)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            value = json.loads(json.dumps(run(item)))
        return {"value": value, "unchanged": item == original}
    except Exception as error:  # noqa: BLE001 - the exception class is the observation
        return {"error": type(error).__name__, "unchanged": item == original}


def run(item):
    return {"counts": dispatch.retry_counts(item["events"]), "ids": dispatch.retry_ids(item["events"])}


print(json.dumps([answer(item) for item in json.loads(sys.stdin.read())]))
