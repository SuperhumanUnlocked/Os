"""Hidden oracle of repository-validation-refactor: one JSON answer per input item; the driver compares it with expected.json."""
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
    from dispatch import formatting, model, selection

    if item == "structure":
        return {"private_copies": [name for name in ("_check", "_sorted_unique") if hasattr(selection, name)],
                "uses_model": getattr(selection, "validate_event", None) is model.validate_event,
                "uses_formatting": getattr(selection, "ordered_unique", None) is formatting.ordered_unique}
    try:
        return {"ids": dispatch.retry_ids(item)}
    except ValueError as error:
        return {"value_error": str(error)}


print(json.dumps([answer(item) for item in json.loads(sys.stdin.read())]))
