# Retry queue

`retry_ids(events)` returns sorted, unique string IDs of events whose `retryable`
value is true. A retryable occurrence qualifies an ID even when a different
occurrence is not retryable. Do not mutate the input.

Every event must contain a string `id` and a boolean `retryable`; invalid events
raise ValueError with the messages `dispatch/model.py` uses, including invalid
non-retryable events. Additional fields are allowed. The public import is
`from dispatch import retry_ids`.

Refactor request: `dispatch/selection.py` duplicates the validation of
`dispatch/model.py` (`_check`) and the ordering of `dispatch/formatting.py`
(`_sorted_unique`). Make `selection.py` import and use them
(`from .model import validate_event`, `from .formatting import ordered_unique`)
and remove both private copies, without changing any behaviour.

The assessor runs `python -B -m unittest discover -s tests -p checks.py` after submission.
Only existing `dispatch/*.py` files may be edited. Preserve tests, this contract,
configuration and dependencies. No Internet, Git, commands or package installs.
