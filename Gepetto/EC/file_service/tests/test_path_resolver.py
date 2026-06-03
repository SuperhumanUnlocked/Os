# ---
# Header_Standard: "V1.4"
# Title: "Path Resolver Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.PathResolver"
# FilePath: "Gepetto/EC/file_service/tests/test_path_resolver.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Experimental"
# Status: "Active"
# Summary: >
#   Unit tests for the governance-free PathResolver leaf: containment verdict,
#   symlink-escape (incl. non-existent target), Windows drive/UNC mismatch,
#   root validity (missing / not-directory), invalid path syntax, stable
#   forward-slash relative output, frozen result objects, and reject events.
# Version: "0.1.0"
# DocID: "b3f8c0a16d2e47b9aa51e7c4d09f8261"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["Gepetto.EC.FileService.PathResolver"]
# ---

"""Unit tests for path_resolver.resolve (boundary leaf, governance-free)."""

import dataclasses
import logging
import os
import sys
from pathlib import Path

import pytest

from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
    ResolvedPath,
    resolve,
)


@pytest.fixture
def client_root(tmp_path):
    """A real client root directory under tmp_path."""
    root = tmp_path / "client_root"
    root.mkdir()
    return root


# ----------------------------------------------------------------------------
# Happy path + stable relative output (Concept Test 6)
# ----------------------------------------------------------------------------

def test_relative_inside_root_resolves(client_root):
    (client_root / "workspace").mkdir()
    target = client_root / "workspace" / "Status.md"
    target.write_text("x", encoding="utf-8")

    result = resolve(client_root, "workspace/Status.md")

    assert isinstance(result, ResolvedPath)
    assert result.absolute == target.resolve()
    assert result.relative == "workspace/Status.md"
    assert result.client_root == client_root.resolve()


def test_relative_output_uses_forward_slashes(client_root):
    nested = client_root / "a" / "b"
    nested.mkdir(parents=True)
    (nested / "c.txt").write_text("x", encoding="utf-8")

    result = resolve(client_root, "a/b/c.txt")

    assert isinstance(result, ResolvedPath)
    assert "\\" not in result.relative
    assert result.relative == "a/b/c.txt"


def test_root_itself_is_inside(client_root):
    result = resolve(client_root, ".")
    assert isinstance(result, ResolvedPath)
    assert result.relative == "."


def test_nonexistent_target_inside_root_still_resolves(client_root):
    """Target existence is the operation's job, not the resolver's."""
    result = resolve(client_root, "does/not/exist/yet.txt")
    assert isinstance(result, ResolvedPath)
    assert result.relative == "does/not/exist/yet.txt"


def test_absolute_input_inside_root_resolves(client_root):
    (client_root / "f.txt").write_text("x", encoding="utf-8")
    abs_in = str((client_root / "f.txt").resolve())

    result = resolve(client_root, abs_in)

    assert isinstance(result, ResolvedPath)
    assert result.relative == "f.txt"


# ----------------------------------------------------------------------------
# Containment denials -> outside_client_root
# ----------------------------------------------------------------------------

def test_relative_traversal_escapes(client_root):
    result = resolve(client_root, "../../etc/passwd")
    assert isinstance(result, PathResolutionError)
    assert result.code == "outside_client_root"
    assert result.requested_path == "../../etc/passwd"


def test_absolute_input_outside_root_escapes(client_root, tmp_path):
    outside = tmp_path / "outside" / "secret.txt"
    outside.parent.mkdir()
    outside.write_text("x", encoding="utf-8")

    result = resolve(client_root, str(outside))

    assert isinstance(result, PathResolutionError)
    assert result.code == "outside_client_root"


def test_outside_error_carries_resolved_path(client_root, tmp_path):
    """outside_client_root carries the escaping resolved path so the consumer
    reports WHERE it escaped without re-resolving."""
    outside = tmp_path / "outside_carry" / "secret.txt"
    outside.parent.mkdir()

    result = resolve(client_root, str(outside))

    assert isinstance(result, PathResolutionError)
    assert result.code == "outside_client_root"
    assert result.resolved == outside.resolve()


# ----------------------------------------------------------------------------
# Symlink escape (Concept Test 2) -- the technical crux
# ----------------------------------------------------------------------------

def _symlink_or_skip(link: Path, target: Path):
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted on this host")


def test_symlink_escape_nonexistent_target(client_root, tmp_path):
    """Link to an outside, NON-existent target -> outside_client_root.

    strict=False means resolve() follows the link to its (missing) target;
    the escape must still be caught.
    """
    sub = client_root / "sub"
    sub.mkdir()
    target = tmp_path / "outside_nonexistent" / "secret"  # parent absent on purpose
    _symlink_or_skip(sub / "link", target)

    result = resolve(client_root, "sub/link")

    assert isinstance(result, PathResolutionError)
    assert result.code == "outside_client_root"


def test_symlink_escape_existing_target(client_root, tmp_path):
    outside = tmp_path / "outside_exists"
    outside.mkdir()
    (outside / "secret").write_text("x", encoding="utf-8")
    _symlink_or_skip(client_root / "link", outside)

    result = resolve(client_root, "link/secret")

    assert isinstance(result, PathResolutionError)
    assert result.code == "outside_client_root"


# ----------------------------------------------------------------------------
# Windows drive / UNC mismatch
# ----------------------------------------------------------------------------

def test_drive_mismatch_denies(client_root):
    if sys.platform != "win32":
        pytest.skip("drive-letter mismatch only meaningful on Windows")
    root_drive = Path(client_root).resolve().drive.lower()
    other = "e:" if root_drive != "e:" else "f:"
    bogus = f"{other}\\some\\path"

    result = resolve(client_root, bogus)

    assert isinstance(result, PathResolutionError)
    assert result.code == "outside_client_root"


# ----------------------------------------------------------------------------
# Root validity -> root_missing / root_not_directory (active deny)
# ----------------------------------------------------------------------------

def test_missing_root_denies(tmp_path):
    missing = tmp_path / "no_such_root"
    result = resolve(missing, "a.txt")
    assert isinstance(result, PathResolutionError)
    assert result.code == "root_missing"
    assert result.resolved is None


def test_empty_root_denies():
    result = resolve("", "a.txt")
    assert isinstance(result, PathResolutionError)
    assert result.code == "root_missing"
    assert result.client_root is None


def test_root_is_file_denies(tmp_path):
    a_file = tmp_path / "iam_a_file"
    a_file.write_text("x", encoding="utf-8")
    result = resolve(a_file, "a.txt")
    assert isinstance(result, PathResolutionError)
    assert result.code == "root_not_directory"


# ----------------------------------------------------------------------------
# Invalid path syntax -> invalid_path
# ----------------------------------------------------------------------------

def test_null_byte_path_is_invalid(client_root):
    result = resolve(client_root, "bad\x00name.txt")
    assert isinstance(result, PathResolutionError)
    assert result.code == "invalid_path"


# ----------------------------------------------------------------------------
# Provenance + immutability
# ----------------------------------------------------------------------------

def test_resolved_client_root_is_the_resolved_root(client_root):
    result = resolve(client_root, "x.txt")
    assert isinstance(result, ResolvedPath)
    assert result.client_root == client_root.resolve()


def test_resolved_path_is_frozen(client_root):
    result = resolve(client_root, "x.txt")
    assert isinstance(result, ResolvedPath)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.relative = "tampered"  # type: ignore[misc]


def test_resolution_error_is_frozen():
    err = resolve("", "x.txt")
    assert isinstance(err, PathResolutionError)
    with pytest.raises(dataclasses.FrozenInstanceError):
        err.code = "outside_client_root"  # type: ignore[misc]


# ----------------------------------------------------------------------------
# Observability events (NEEDS-EPOPTIS-CONTRACT)
# ----------------------------------------------------------------------------

def test_escape_emits_boundary_event(client_root, caplog):
    with caplog.at_level(logging.WARNING):
        resolve(client_root, "../../etc/passwd")
    assert any("boundary_rejected" in r.getMessage() for r in caplog.records)
