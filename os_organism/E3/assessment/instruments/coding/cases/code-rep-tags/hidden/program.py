"""Hidden oracle of code-rep-tags: one JSON answer per input item (`items.strict_value`, prepended); the driver compares it with expected.json."""
import contextlib
import io
import json
import sys

sys.path.append("/workspace")
with contextlib.redirect_stdout(io.StringIO()):
    import tags  # noqa: E402 - the candidate module, after the stdlib


def answer(item):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return {"value": strict_value(run(item))}
    except Exception as error:  # noqa: BLE001 - the exception class is the observation
        return {"error": type(error).__name__}


def run(item):
    results = []
    for tag, given in item["calls"]:
        if given is None:
            results.append({"result": tags.add_tag(tag)})
            continue
        original = list(given)
        result = tags.add_tag(tag, given)
        results.append({"result": result, "argument_unchanged": given == original,
                        "same_object": result is given})
    return results


print(json.dumps([answer(item) for item in json.loads(sys.stdin.read())]))
