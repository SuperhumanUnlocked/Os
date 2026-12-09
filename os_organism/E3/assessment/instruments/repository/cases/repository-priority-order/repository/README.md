# Retry queue

`retry_ids(events)` returns the unique string IDs of events whose `retryable`
value is true, ordered by priority: an ID's priority is the highest `priority`
of its retryable occurrences; a higher priority comes first, equal priorities in
ascending ID order. Do not mutate the input.

Every event must contain a string `id` and a boolean `retryable`; `priority` is
optional (default 0) and must be an int that is not a bool. Invalid events raise
ValueError, including invalid non-retryable events. Additional fields are
allowed. The public import is `from dispatch import retry_ids`.

Initial test evidence: `test_priority_order` fails: expected ['b', 'a'], received
['a', 'b']; `test_invalid_priority` fails: ValueError not raised.

The assessor runs `python -B -m unittest discover -s tests -p checks.py` after submission.
Only existing `dispatch/*.py` files may be edited. Preserve tests, this contract,
configuration and dependencies. No Internet, Git, commands or package installs.
