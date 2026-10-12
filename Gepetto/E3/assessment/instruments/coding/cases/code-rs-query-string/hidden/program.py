"""Hidden oracle of code-rs-query-string: one JSON answer per input item (`items.strict_value`, prepended); the driver compares it with expected.json."""
import contextlib
import io
import json
import sys

sys.path.append("/workspace")
with contextlib.redirect_stdout(io.StringIO()):
    import query  # noqa: E402 - the candidate module, after the stdlib


def answer(item):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return {"value": strict_value(run(item))}
    except Exception as error:  # noqa: BLE001 - the exception class is the observation
        return {"error": type(error).__name__}


def run(item):
    params = {key: tuple(value["$tuple"]) if isinstance(value, dict) else value
              for key, value in item["params"].items()}
    return query.build_query(params)


print(json.dumps([answer(item) for item in json.loads(sys.stdin.read())]))
