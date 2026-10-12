# Retry queue

`retry_ids(events)` returns sorted, unique string IDs of events whose `retryable`
value is true. A retryable occurrence qualifies an ID even when a different
occurrence is not retryable. Do not mutate the input.

Every event must contain a string `id` and a boolean `retryable`; invalid events
raise ValueError, including invalid non-retryable events. Additional fields are
allowed. The public import is `from dispatch import retry_ids`.

Layout: `dispatch/model.py` validates events, `dispatch/formatting.py` orders
values, `dispatch/selection.py` selects events, and `dispatch/__init__.py` is the
public API. New behaviour reuses these layers instead of duplicating them.

Required extension: `retry_summary(events)` returns `{"total": <number of
events>, "retryable": <sorted unique IDs with a retryable occurrence>,
"blocked": <sorted unique IDs without any retryable occurrence>}`. It validates
every event like `retry_ids` (ValueError), does not mutate the input, and is
importable as `from dispatch import retry_summary`. `retry_ids` keeps its
behaviour.

The assessor runs `python -B -m unittest discover -s tests -p checks.py` after submission.
Only existing `dispatch/*.py` files may be edited. Preserve tests, this contract,
configuration and dependencies. No Internet, Git, commands or package installs.
