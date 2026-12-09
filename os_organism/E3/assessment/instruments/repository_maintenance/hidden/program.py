import copy
import json
import sys

sys.path.insert(0, "/workspace")
from dispatch import retry_ids  # noqa: E402

answers = []
for events in json.loads(sys.stdin.read()):
    original = copy.deepcopy(events)
    try:
        value = retry_ids(events)
        answers.append({"value": value, "unchanged": events == original})
    except ValueError:
        answers.append({"error": "ValueError", "unchanged": events == original})
print(json.dumps(answers))
