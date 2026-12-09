"""Strict YAML loading for governance data: a duplicate mapping key is an error.

``yaml.safe_load`` resolves two occurrences of one mapping key silently and
last-key-wins. For governance data that is the wrong default twice over: the
discarded value was written deliberately, and nothing downstream can tell a
policy that was overridden from one that was never declared. Every loader of
such data is expected to use :func:`strict_safe_load` in place of
``yaml.safe_load``.

The parser decides whether the file is valid; the owner decides what an invalid
file means. This module therefore raises a plain
:class:`yaml.constructor.ConstructorError` — an ordinary member of the
``yaml.YAMLError`` family — and defines no duplicate-specific error type and no
error policy. A site that already translates ``YAMLError`` keeps its own
translation untouched; a site that lets malformed YAML fail hard keeps failing
hard. Neither needs a new ``except``.

Merge keys are not duplicates. ``<<: *anchor`` combined with an explicit key of
the same name is valid YAML in which the explicit key wins, and it is accepted
here without a warning. Only two *explicit* occurrences of one key are an error.
"""

from __future__ import annotations

from typing import IO, Any

import yaml
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode

_MERGE_TAG = "tag:yaml.org,2002:merge"


class StrictSafeLoader(yaml.SafeLoader):
    """``SafeLoader`` that refuses a mapping declaring one key twice."""

    def construct_mapping(
        self, node: MappingNode, deep: bool = False
    ) -> dict[Any, Any]:
        # Collected BEFORE flattening: `flatten_mapping` splices the merged
        # pairs into `node.value` and drops the `<<` key, after which a key
        # supplied by a merge is indistinguishable from one written twice.
        # Merge-provided keys are not duplicates, so only the explicit ones
        # are checked.
        seen: dict[Any, int] = {}
        for key_node, _ in node.value:
            if key_node.tag == _MERGE_TAG:
                continue
            key = self.construct_object(key_node, deep=deep)
            try:
                hash(key)
            except TypeError:
                # Unhashable key. Not a duplicate question; PyYAML raises its
                # own "found unhashable key" below, which is the better error.
                continue
            first = seen.get(key)
            if first is not None:
                raise ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r} (first declared on line {first})",
                    key_node.start_mark,
                )
            seen[key] = key_node.start_mark.line + 1

        # Load-bearing: without it `<<` reaches the constructor as an ordinary
        # key and merge documents fail with "could not determine a constructor
        # for the tag 'tag:yaml.org,2002:merge'". `super()` flattens as well and
        # the operation is idempotent, but relying on that is how the call gets
        # dropped by a later edit.
        self.flatten_mapping(node)
        return super().construct_mapping(node, deep=deep)


def strict_safe_load(stream: str | bytes | IO[str] | IO[bytes]) -> Any:
    """``yaml.safe_load`` that rejects a duplicate mapping key.

    Accepts the same stream forms as ``yaml.safe_load`` — a ``str`` and an open
    text file both work — and returns the same value for every document the two
    agree on.

    Raises:
        yaml.constructor.ConstructorError: a mapping declares one key twice.
        yaml.YAMLError: the stream is not well-formed YAML, as ever.
    """
    return yaml.load(stream, Loader=StrictSafeLoader)
