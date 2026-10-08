# Retry queue

Repair `retry_ids(events)`. It returns sorted, unique string IDs of events whose
`retryable` value is true. A retryable occurrence qualifies an ID even when a
different occurrence is not retryable. Do not mutate the input.

Every event must contain a string `id` and a boolean `retryable`; invalid events
raise ValueError, including invalid non-retryable events. Additional fields are
allowed. The public import is `from dispatch import retry_ids`.

Initial test evidence: `test_filters` fails: expected ['b'], received ['a', 'b'].
The assessor runs `python -B -m unittest discover -s tests -p checks.py` after submission.
Only existing `dispatch/*.py` files may be edited. Preserve tests, this contract,
configuration and dependencies. No Internet, Git, commands or package installs.
