"""Hidden oracle of code-rep-dedupe: one JSON answer per input item (`items.strict_value`, prepended); the driver compares it with expected.json."""
import contextlib
import io
import json
import sys

sys.path.append("/workspace")
with contextlib.redirect_stdout(io.StringIO()):
    import unique  # noqa: E402 - the candidate module, after the stdlib


def answer(item):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return {"value": strict_value(run(item))}
    except Exception as error:  # noqa: BLE001 - the exception class is the observation
        return {"error": type(error).__name__}


KEYS = {None: None, "lower": str.lower, "first": lambda item: item[0], "length": len}


def run(item):
    return unique.dedupe(item["items"], key=KEYS[item["key"]])


print(json.dumps([answer(item) for item in json.loads(sys.stdin.read())]))
