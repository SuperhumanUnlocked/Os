"""Tests for the strict YAML loader.

Every fixture here is raw YAML text. A duplicate mapping key cannot survive a
round trip through ``yaml.safe_dump``, so a dict-based factory is structurally
incapable of expressing the bug this loader exists to catch.
"""

from __future__ import annotations

import io

import pytest
import yaml
from yaml.constructor import ConstructorError

from os_organism.config.yaml_strict import StrictSafeLoader, strict_safe_load


def test_two_explicit_identical_keys_raise() -> None:
    """The bug itself: `safe_load` takes the last value and says nothing."""
    text = "policy:\n  max_turns: 3\n  max_turns: 99\n"

    assert yaml.safe_load(text) == {"policy": {"max_turns": 99}}

    with pytest.raises(ConstructorError) as excinfo:
        strict_safe_load(text)
    assert "duplicate key 'max_turns'" in str(excinfo.value)


def test_merge_plus_explicit_override_passes_and_explicit_wins() -> None:
    """`<<` plus an explicit key of the same name is valid YAML, not a duplicate."""
    text = "base: &b\n  x: 1\n  y: 1\nchild:\n  <<: *b\n  x: 2\n"

    result = strict_safe_load(text)

    assert result["child"] == {"x": 2, "y": 1}
    assert result == yaml.safe_load(text)


@pytest.mark.tier_b
def test_plain_merge_passes() -> None:
    """Guards the `flatten_mapping` call: without it this raises on the `<<` tag."""
    text = "base: &b\n  x: 1\nchild:\n  <<: *b\n  y: 2\n"

    assert strict_safe_load(text) == {"base": {"x": 1}, "child": {"x": 1, "y": 2}}


def test_duplicate_is_detected_at_every_nesting_depth() -> None:
    """Top level, nested mapping, and a mapping inside a sequence."""
    for label, text in (
        ("top level", "a:\n  x: 1\na:\n  y: 2\n"),
        ("nested", "outer:\n  inner:\n    k: 1\n    k: 2\n"),
        ("in sequence", "items:\n  - name: one\n    name: two\n"),
    ):
        with pytest.raises(ConstructorError, match="duplicate key"):
            strict_safe_load(text)
        assert yaml.safe_load(text) is not None, f"{label}: safe_load stays silent"


@pytest.mark.tier_b
def test_error_is_in_the_yamlerror_family() -> None:
    """Sites translating `yaml.YAMLError` keep working with no new `except`."""
    assert issubclass(ConstructorError, yaml.YAMLError)

    with pytest.raises(yaml.YAMLError):
        strict_safe_load("a: 1\na: 2\n")


@pytest.mark.tier_b
def test_error_names_both_lines() -> None:
    """An operator has to find two places, so the message carries both."""
    with pytest.raises(ConstructorError) as excinfo:
        strict_safe_load("policy:\n  a: 1\n  b: 2\n  a: 3\n")

    message = str(excinfo.value)
    assert "first declared on line 2" in message
    assert "line 4" in message


@pytest.mark.tier_b
def test_accepts_both_stream_forms() -> None:
    """Call sites pass a `str` (via `read_text`) or an open text file."""
    text = "a: 1\nb: 2\n"
    assert strict_safe_load(text) == strict_safe_load(io.StringIO(text))

    with pytest.raises(ConstructorError):
        strict_safe_load(io.StringIO("a: 1\na: 2\n"))


def test_clean_documents_parse_identically_to_safe_load() -> None:
    """Strictness is the only difference; nothing else about parsing changes."""
    for text in (
        "",
        "a: 1\n",
        "list:\n  - 1\n  - two\n  - {k: v}\n",
        "nested:\n  deep:\n    deeper: [1, 2, 3]\n",
        "types:\n  n: null\n  t: true\n  f: 1.5\n  s: 'x'\n",
        "anchor: &a 1\nalias: *a\n",
    ):
        assert strict_safe_load(text) == yaml.safe_load(text), text

    assert (strict_safe_load("") or {}) == {}


def test_loader_is_safe() -> None:
    """Strictness must not have widened the loader past `safe_load`."""
    assert issubclass(StrictSafeLoader, yaml.SafeLoader)

    with pytest.raises(ConstructorError):
        strict_safe_load("!!python/object/apply:os.system ['echo unsafe']\n")
