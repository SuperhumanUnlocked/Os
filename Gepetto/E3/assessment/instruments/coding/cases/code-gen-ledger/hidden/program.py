"""Hidden oracle of code-gen-ledger: one JSON answer per input item; the driver compares it with expected.json."""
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
    ledger = solution.Ledger()
    log = []
    for name, *arguments in item["operations"]:
        try:
            getattr(ledger, name)(*arguments)
            log.append("ok")
        except Exception as error:  # noqa: BLE001 - the class is the observation
            log.append(type(error).__name__)
    return {"log": log,
            "balances": {account: ledger.balance(account) for account in item["accounts"]},
            "histories": {account: [list(entry) for entry in ledger.history(account)]
                          for account in item["accounts"]}}


print(json.dumps([answer(item) for item in json.loads(sys.stdin.read())]))
