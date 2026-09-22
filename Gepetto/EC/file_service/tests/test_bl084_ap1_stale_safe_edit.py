# ---
# Header_Standard: "V1.4"
# Title: "Stale-Safe Range Edit + One-Read Edit Integrity Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.StaleSafeEdit"
# FilePath: "Gepetto/EC/file_service/tests/test_bl084_ap1_stale_safe_edit.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   BL-084 AP-1 WO-1-A: the one-read snapshot loader (sha + LF text + line
#   model + newline convention), file_sha256 on the read results, edit_range's
#   stale_base / invalid_range / mixed_newlines refusals, and byte-exact
#   newline preservation across a full edit -> WriteExecutor -> disk round trip.
# DocID: "bl084-ap1-stale-safe-edit-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.FileOps"
#   - "Gepetto.EC.FileService.WriteExecutor"
#   - "Gepetto.EC.FileService.PathResolver"
# DependsOn:
#   - "pip:pytest"
# ---

"""BL-084 AP-1 (WO-1-A): stale-safe range edit + one-read edit integrity.

Every byte-level assertion here reads the file back with `read_bytes()`, never
`read_text()`: the defect this AP closes is a newline TRANSLATION, and text-mode
reads translate it right back out of sight.
"""

from __future__ import annotations

import hashlib

import pytest

from Gepetto.EC.contracts.domains import fileops as domain
from Gepetto.EC.file_service.file_ops import (
    NEWLINE_CRLF,
    NEWLINE_LF,
    NEWLINE_MIXED,
    ClientLimits,
    EditOperation,
    EditReasonError,
    FileOperations,
    detect_newline_convention,
    is_sha256_hex,
    load_snapshot,
    render_lines,
    split_lines,
)
from Gepetto.EC.file_service.path_resolver import ResolvedPath
from Gepetto.EC.file_service.path_resolver import resolve as _resolve_path
from Gepetto.EC.file_service.write_executor import WriteExecutor

UNLIMITED = ClientLimits(max_lines=0, max_bytes=0)


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    return root


@pytest.fixture
def ops():
    return FileOperations()


def _rp(workspace, rel: str) -> ResolvedPath:
    """ResolvedPath via the real PathResolver (boundary contract, as production)."""
    result = _resolve_path(str(workspace), rel)
    assert isinstance(result, ResolvedPath), f"unexpected resolution: {result}"
    return result


def _seed(workspace, rel: str, raw: bytes) -> ResolvedPath:
    """Write EXACT bytes -- never write_text, which would translate newlines."""
    target = workspace / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    return _rp(workspace, rel)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


# --------------------------------------------------------------------------
# M1: the loader -- one read, sha over raw bytes, LF view, line model
# --------------------------------------------------------------------------


def test_snapshot_sha_is_64_lowercase_hex_of_the_raw_bytes(workspace):
    raw = "alpha\r\nbeta\r\n".encode("utf-8")
    resolved = _seed(workspace, "crlf.txt", raw)

    snap = load_snapshot(resolved.absolute)

    assert snap.sha256 == _sha(raw)
    assert len(snap.sha256) == 64
    assert snap.sha256 == snap.sha256.lower()
    assert is_sha256_hex(snap.sha256)


def test_snapshot_reads_the_file_exactly_once(workspace, monkeypatch):
    """The whole point of M1: sha and text cannot describe different bytes,
    because there is only one read to describe."""
    resolved = _seed(workspace, "once.txt", b"a\nb\n")
    calls: list[str] = []
    real_read_bytes = type(resolved.absolute).read_bytes

    def counting_read_bytes(self, *a, **kw):
        calls.append(str(self))
        return real_read_bytes(self, *a, **kw)

    monkeypatch.setattr(type(resolved.absolute), "read_bytes", counting_read_bytes)
    load_snapshot(resolved.absolute)

    assert len(calls) == 1


def test_snapshot_text_is_lf_normalized_whatever_the_convention(workspace):
    crlf = load_snapshot(_seed(workspace, "a.txt", b"x\r\ny\r\n").absolute)
    lf = load_snapshot(_seed(workspace, "b.txt", b"x\ny\n").absolute)

    assert crlf.text == lf.text == "x\ny\n"
    assert crlf.newline == NEWLINE_CRLF
    assert lf.newline == NEWLINE_LF
    # Same logical view, DIFFERENT identity: the sha is over raw bytes.
    assert crlf.sha256 != lf.sha256


@pytest.mark.parametrize(
    "raw,expected",
    [
        (b"", NEWLINE_LF),                      # nothing to reproduce
        (b"no terminator", NEWLINE_LF),         # ditto
        (b"a\nb\n", NEWLINE_LF),
        (b"a\r\nb\r\n", NEWLINE_CRLF),
        (b"a\r\nb\n", NEWLINE_MIXED),           # two kinds
        (b"a\rb\r", NEWLINE_MIXED),             # bare CR: no convention to emit
        (b"a\rb\nc\r\n", NEWLINE_MIXED),        # all three
    ],
)
def test_newline_convention_detection(raw, expected):
    assert detect_newline_convention(raw.decode("utf-8")) == expected


@pytest.mark.parametrize(
    "lf_text,lines",
    [
        ("", ()),
        ("a", ("a",)),
        ("a\n", ("a",)),
        ("a\nb", ("a", "b")),
        ("a\nb\n", ("a", "b")),
        ("a\n\n", ("a", "")),
        ("\n", ("",)),
    ],
)
def test_line_model_splits_only_on_terminators(lf_text, lines):
    assert split_lines(lf_text) == lines


def test_form_feed_and_unicode_separators_do_not_change_line_numbering(workspace):
    """str.splitlines() splits on \\f and \\u2028; a caller's line numbers do not.
    Splitting on them would silently address a different range than the caller meant.
    """
    text = "alpha\x0cstill-one\n beta gamma\ndelta\n"
    resolved = _seed(workspace, "seps.txt", text.encode("utf-8"))

    snap = load_snapshot(resolved.absolute)

    assert snap.line_count == 3
    assert snap.lines[0] == "alpha\x0cstill-one"
    assert snap.lines[1] == " beta gamma"
    # The contrast that makes the point.
    assert len(text.splitlines()) == 6


@pytest.mark.parametrize("raw", [
    b"", b"a", b"a\n", b"a\nb", b"a\nb\n", b"a\r\nb\r\n", b"a\n\n\n", b"\n",
])
def test_render_lines_is_the_exact_inverse_of_split_lines(raw):
    snap_text = raw.decode("utf-8").replace("\r\n", "\n")
    convention = detect_newline_convention(raw.decode("utf-8"))
    rebuilt = render_lines(
        split_lines(snap_text), convention, snap_text.endswith("\n")
    )
    assert rebuilt.encode("utf-8") == raw


def test_empty_file_has_no_addressable_line(workspace):
    snap = load_snapshot(_seed(workspace, "empty.txt", b"").absolute)
    assert snap.line_count == 0
    assert snap.lines == ()
    assert snap.text == ""
    assert snap.sha256 == _sha(b"")


# --------------------------------------------------------------------------
# M1: file_sha256 on the read results
# --------------------------------------------------------------------------


def test_read_file_carries_file_sha256_of_the_same_bytes(workspace, ops):
    raw = "one\ntwo\nthree\n".encode("utf-8")
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.read_file(resolved, UNLIMITED)

    assert result.file_sha256 == _sha(raw)
    assert is_sha256_hex(result.file_sha256)


def test_read_range_carries_the_whole_file_sha_not_the_slice_sha(workspace, ops):
    """file_sha256 is the base token for edit_range, so it must identify the
    FILE. A slice sha would make every ranged read produce a base that
    edit_range must then reject."""
    raw = "one\ntwo\nthree\n".encode("utf-8")
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.read_range(resolved, 2, 2, UNLIMITED)

    assert result.content == "two\n"
    assert result.file_sha256 == _sha(raw)
    assert result.file_sha256 != _sha(b"two\n")


def test_read_sha_round_trips_into_edit_range(workspace, ops):
    """The contract the two halves make together: what a read hands out is what
    an edit accepts."""
    resolved = _seed(workspace, "r.txt", b"one\ntwo\n")
    base = ops.read_file(resolved, UNLIMITED).file_sha256

    result = ops.edit_range(resolved, 1, 1, "ONE", base_sha256=base)

    assert result["content_after"] == "ONE\ntwo\n"


def test_read_payloads_are_unchanged_by_the_loader_switch(workspace, ops):
    """Regression fence: read_file/read_range moved onto load_snapshot, and the
    payload they return must stay byte-identical to the readlines() form."""
    raw = b"one\ntwo\nthree"          # deliberately no final newline
    resolved = _seed(workspace, "r.txt", raw)

    whole = ops.read_file(resolved, UNLIMITED)
    assert whole.content == "one\ntwo\nthree"
    assert whole.total_lines == 3

    assert ops.read_range(resolved, 1, 2, UNLIMITED).content == "one\ntwo\n"
    assert ops.read_range(resolved, 3, 3, UNLIMITED).content == "three"
    assert ops.read_range(resolved, 2, 3, UNLIMITED).content == "two\nthree"


# --------------------------------------------------------------------------
# M3: edit_range -- stale base
# --------------------------------------------------------------------------


def test_stale_base_is_refused_and_never_echoes_the_current_sha(workspace, ops):
    """The refusal must not hand back the value it is demanding. Echoing the
    current sha would let a caller satisfy the check by copying it out of the
    error instead of re-reading -- which is exactly the blind write the base
    token exists to prevent."""
    raw = b"one\ntwo\n"
    resolved = _seed(workspace, "r.txt", raw)
    current = _sha(raw)
    stale = _sha(b"something else entirely")

    with pytest.raises(EditReasonError) as exc:
        ops.edit_range(resolved, 1, 1, "ONE", base_sha256=stale)

    assert exc.value.reason == domain.STALE_BASE.name
    assert exc.value.details == {}
    assert current not in str(exc.value)
    assert current not in repr(exc.value.details)
    # ... and nothing was written.
    assert resolved.absolute.read_bytes() == raw


@pytest.mark.parametrize("bad", [
    "",
    "not-a-sha",
    "sha256:" + "a" * 64,            # the calculate_file_hash spelling
    "A" * 64,                        # uppercase hex
    "a" * 63,
    "a" * 65,
])
def test_malformed_base_is_stale_base_not_a_crash(workspace, ops, bad):
    resolved = _seed(workspace, "r.txt", b"one\ntwo\n")

    with pytest.raises(EditReasonError) as exc:
        ops.edit_range(resolved, 1, 1, "ONE", base_sha256=bad)

    assert exc.value.reason == domain.STALE_BASE.name


def test_identity_is_checked_before_the_range(workspace, ops):
    """A stale caller must not learn line_count: it would be a fact about bytes
    it has not seen."""
    resolved = _seed(workspace, "r.txt", b"one\ntwo\n")

    with pytest.raises(EditReasonError) as exc:
        ops.edit_range(resolved, 99, 99, "x", base_sha256=_sha(b"stale"))

    assert exc.value.reason == domain.STALE_BASE.name
    assert "line_count" not in exc.value.details


# --------------------------------------------------------------------------
# M3: edit_range -- bounds
# --------------------------------------------------------------------------


@pytest.mark.parametrize("start,end", [
    (0, 1),       # start below 1
    (2, 1),       # end < start
    (1, 4),       # end beyond line_count
    (4, 4),       # start beyond line_count
    (-1, 2),
])
def test_out_of_bounds_range_is_refused_with_line_count(workspace, ops, start, end):
    raw = b"one\ntwo\nthree\n"
    resolved = _seed(workspace, "r.txt", raw)

    with pytest.raises(EditReasonError) as exc:
        ops.edit_range(resolved, start, end, "x", base_sha256=_sha(raw))

    assert exc.value.reason == domain.INVALID_RANGE.name
    assert exc.value.details == {"line_count": 3}
    assert resolved.absolute.read_bytes() == raw


def test_empty_file_has_no_valid_range(workspace, ops):
    """line_count == 0: there is no line 1 to replace, and edit_range is
    replacement-only -- appending to an empty file is access_append's job."""
    resolved = _seed(workspace, "empty.txt", b"")

    with pytest.raises(EditReasonError) as exc:
        ops.edit_range(resolved, 1, 1, "x", base_sha256=_sha(b""))

    assert exc.value.reason == domain.INVALID_RANGE.name
    assert exc.value.details == {"line_count": 0}


def test_append_spelling_is_not_accepted(workspace, ops):
    """end == line_count + 1 is an insert, not a replace. Refused, so the two
    verbs cannot be confused into an accidental overwrite."""
    raw = b"one\ntwo\n"
    resolved = _seed(workspace, "r.txt", raw)

    with pytest.raises(EditReasonError) as exc:
        ops.edit_range(resolved, 3, 3, "three", base_sha256=_sha(raw))

    assert exc.value.reason == domain.INVALID_RANGE.name


# --------------------------------------------------------------------------
# M3: edit_range -- replace / delete / expand
# --------------------------------------------------------------------------


def test_single_line_replace(workspace, ops):
    raw = b"one\ntwo\nthree\n"
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.edit_range(resolved, 2, 2, "TWO", base_sha256=_sha(raw))

    assert result["content_after"] == "one\nTWO\nthree\n"
    assert result["lines_replaced"] == 1
    assert result["source_sha256"] == _sha(raw)
    # Pure: nothing on disk moved.
    assert resolved.absolute.read_bytes() == raw


def test_multi_line_range_replace(workspace, ops):
    raw = b"one\ntwo\nthree\nfour\n"
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.edit_range(resolved, 2, 3, "X", base_sha256=_sha(raw))

    assert result["content_after"] == "one\nX\nfour\n"
    assert result["lines_replaced"] == 2


def test_empty_replacement_deletes_the_range(workspace, ops):
    raw = b"one\ntwo\nthree\n"
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.edit_range(resolved, 2, 2, "", base_sha256=_sha(raw))

    assert result["content_after"] == "one\nthree\n"


def test_deleting_every_line_yields_an_empty_file_not_a_stray_newline(workspace, ops):
    raw = b"one\ntwo\n"
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.edit_range(resolved, 1, 2, "", base_sha256=_sha(raw))

    assert result["content_after"] == ""


def test_multiline_replacement_expands_the_range(workspace, ops):
    raw = b"one\ntwo\n"
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.edit_range(resolved, 1, 1, "a\nb\nc", base_sha256=_sha(raw))

    assert result["content_after"] == "a\nb\nc\ntwo\n"


def test_replacement_trailing_newline_is_a_terminator_not_a_blank_line(workspace, ops):
    raw = b"one\ntwo\n"
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.edit_range(resolved, 1, 1, "ONE\n", base_sha256=_sha(raw))

    assert result["content_after"] == "ONE\ntwo\n"


# --------------------------------------------------------------------------
# M2/M3: final-newline state is preserved
# --------------------------------------------------------------------------


def test_last_line_edit_keeps_a_final_newline(workspace, ops):
    raw = b"one\ntwo\n"
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.edit_range(resolved, 2, 2, "TWO", base_sha256=_sha(raw))

    assert result["content_after"] == "one\nTWO\n"


def test_last_line_edit_keeps_the_absence_of_a_final_newline(workspace, ops):
    raw = b"one\ntwo"
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.edit_range(resolved, 2, 2, "TWO", base_sha256=_sha(raw))

    assert result["content_after"] == "one\nTWO"


def test_replacement_cannot_add_a_final_newline_the_file_did_not_have(workspace, ops):
    raw = b"one\ntwo"
    resolved = _seed(workspace, "r.txt", raw)

    result = ops.edit_range(resolved, 2, 2, "TWO\n", base_sha256=_sha(raw))

    assert result["content_after"] == "one\nTWO"


def test_edit_file_keeps_the_absence_of_a_final_newline(workspace, ops):
    resolved = _seed(workspace, "r.txt", b"alpha\nbeta")

    result = ops.edit_file(resolved, [EditOperation("beta", "BETA")])

    assert result["content_after"] == "alpha\nBETA"


# --------------------------------------------------------------------------
# M2/M3: newline convention preservation, end to end onto disk (M4)
# --------------------------------------------------------------------------


def _apply(ops, workspace, rel: str, content_after: str) -> bytes:
    """Run content_after through the real WriteExecutor edit carrier and return
    the bytes that actually landed on disk."""
    executor = WriteExecutor(file_ops=ops)
    result = executor.execute_from_content(
        action="edit",
        path=rel,
        current_client_root=str(workspace),
        content=content_after,
    )
    assert result["status"] == "success", result
    return (workspace / rel).read_bytes()


def test_crlf_file_stays_crlf_through_edit_file_and_the_write(workspace, ops):
    """The defect this AP closes: Path.write_text translates, so on Windows an
    edit used to rewrite every terminator in the file."""
    resolved = _seed(workspace, "crlf.txt", b"alpha\r\nbeta\r\ngamma\r\n")

    result = ops.edit_file(resolved, [EditOperation("beta", "BETA")])
    assert result["content_after"] == "alpha\r\nBETA\r\ngamma\r\n"

    assert _apply(ops, workspace, "crlf.txt", result["content_after"]) == (
        b"alpha\r\nBETA\r\ngamma\r\n"
    )


def test_lf_file_stays_lf_through_edit_file_and_the_write(workspace, ops):
    resolved = _seed(workspace, "lf.txt", b"alpha\nbeta\ngamma\n")

    result = ops.edit_file(resolved, [EditOperation("beta", "BETA")])
    assert result["content_after"] == "alpha\nBETA\ngamma\n"

    assert _apply(ops, workspace, "lf.txt", result["content_after"]) == (
        b"alpha\nBETA\ngamma\n"
    )


def test_crlf_file_stays_crlf_through_edit_range_and_the_write(workspace, ops):
    raw = b"alpha\r\nbeta\r\ngamma\r\n"
    resolved = _seed(workspace, "crlf.txt", raw)

    result = ops.edit_range(resolved, 2, 2, "BETA", base_sha256=_sha(raw))
    assert result["content_after"] == "alpha\r\nBETA\r\ngamma\r\n"

    assert _apply(ops, workspace, "crlf.txt", result["content_after"]) == (
        b"alpha\r\nBETA\r\ngamma\r\n"
    )


def test_lf_file_stays_lf_through_edit_range_and_the_write(workspace, ops):
    raw = b"alpha\nbeta\ngamma\n"
    resolved = _seed(workspace, "lf.txt", raw)

    result = ops.edit_range(resolved, 2, 2, "BETA", base_sha256=_sha(raw))

    assert _apply(ops, workspace, "lf.txt", result["content_after"]) == (
        b"alpha\nBETA\ngamma\n"
    )


def test_multiline_replacement_uses_the_targets_convention(workspace, ops):
    """The replacement arrives LF (that is the logical view every caller writes
    in); its interior terminators must come out in the file's convention."""
    raw = b"alpha\r\nbeta\r\n"
    resolved = _seed(workspace, "crlf.txt", raw)

    result = ops.edit_range(resolved, 1, 1, "x\ny", base_sha256=_sha(raw))

    assert _apply(ops, workspace, "crlf.txt", result["content_after"]) == (
        b"x\r\ny\r\nbeta\r\n"
    )


def test_edit_result_diff_is_on_the_logical_lf_view(workspace, ops):
    """content_after is for disk; the diff is for a reader, and must be in the
    same LF view the caller's old_text matched against."""
    resolved = _seed(workspace, "crlf.txt", b"alpha\r\nbeta\r\n")

    result = ops.edit_file(resolved, [EditOperation("beta", "BETA")])

    assert "\r" not in result["diff"]
    assert "+BETA" in result["diff"]


# --------------------------------------------------------------------------
# F5: LF old_text still matches on a CRLF file
# --------------------------------------------------------------------------


def test_lf_old_text_matches_across_crlf_lines(workspace, ops):
    """The pre-existing caller contract (FACT F5): callers match on the logical
    LF view. A multi-line old_text spelled with \\n must still find a CRLF file."""
    resolved = _seed(workspace, "crlf.txt", b"alpha\r\nbeta\r\ngamma\r\n")

    result = ops.edit_file(
        resolved, [EditOperation("alpha\nbeta", "alpha\nBETA")]
    )

    assert result["edits_applied"] == 1
    assert result["content_after"] == "alpha\r\nBETA\r\ngamma\r\n"


def test_single_line_lf_old_text_matches_a_crlf_file(workspace, ops):
    resolved = _seed(workspace, "crlf.txt", b"one\r\ntwo\r\n")

    result = ops.edit_file(resolved, [EditOperation("two\n", "TWO\n")])

    assert result["content_after"] == "one\r\nTWO\r\n"


# --------------------------------------------------------------------------
# M2/M3: MIXED is refused, not rewritten
# --------------------------------------------------------------------------


@pytest.mark.parametrize("raw", [
    b"alpha\r\nbeta\ngamma\n",       # CRLF + LF
    b"alpha\rbeta\ngamma\n",         # CR + LF
    b"alpha\rbeta\r",                # bare CR only
])
def test_edit_file_refuses_a_mixed_newline_target(workspace, ops, raw):
    resolved = _seed(workspace, "mixed.txt", raw)

    with pytest.raises(EditReasonError) as exc:
        ops.edit_file(resolved, [EditOperation("beta", "BETA")])

    assert exc.value.reason == domain.MIXED_NEWLINES.name
    assert exc.value.details == {}
    assert resolved.absolute.read_bytes() == raw


def test_edit_range_refuses_a_mixed_newline_target(workspace, ops):
    raw = b"alpha\r\nbeta\ngamma\n"
    resolved = _seed(workspace, "mixed.txt", raw)

    with pytest.raises(EditReasonError) as exc:
        ops.edit_range(resolved, 1, 1, "X", base_sha256=_sha(raw))

    assert exc.value.reason == domain.MIXED_NEWLINES.name
    assert resolved.absolute.read_bytes() == raw


def test_mixed_refusal_still_requires_a_valid_base(workspace, ops):
    """Identity is checked first: a stale caller is told it is stale, not told
    about the file's internal state."""
    raw = b"alpha\r\nbeta\ngamma\n"
    resolved = _seed(workspace, "mixed.txt", raw)

    with pytest.raises(EditReasonError) as exc:
        ops.edit_range(resolved, 1, 1, "X", base_sha256=_sha(b"stale"))

    assert exc.value.reason == domain.STALE_BASE.name


# --------------------------------------------------------------------------
# Typed-refusal plumbing
# --------------------------------------------------------------------------


def test_edit_reason_error_is_a_value_error(workspace, ops):
    """It must degrade into the callers' existing typed ValueError family, so a
    consumer that has not been taught the new tokens still classifies it."""
    resolved = _seed(workspace, "r.txt", b"one\n")

    with pytest.raises(ValueError):
        ops.edit_range(resolved, 1, 1, "x", base_sha256="nope")


def test_edit_reason_error_enforces_the_declared_data_fields():
    """A producer cannot invent a field, and -- the load-bearing half -- cannot
    smuggle one onto a reason declared to carry none."""
    with pytest.raises(ValueError, match="data fields"):
        EditReasonError(domain.STALE_BASE.name, "msg", current_sha256="deadbeef")

    with pytest.raises(ValueError, match="data fields"):
        EditReasonError(domain.INVALID_RANGE.name, "msg")

    with pytest.raises(ValueError, match="unknown failure reason"):
        EditReasonError("not_a_declared_reason", "msg")


def test_binary_and_oversize_targets_keep_their_existing_refusals(workspace, ops):
    """The edit paths moved onto one loader; the pre-existing guards must not
    have moved with them."""
    binary = _seed(workspace, "b.bin", b"abc\x00def\n")
    with pytest.raises(ValueError, match="binary"):
        ops.edit_file(binary, [EditOperation("abc", "x")])
    with pytest.raises(ValueError, match="binary"):
        ops.edit_range(binary, 1, 1, "x", base_sha256=_sha(b"abc\x00def\n"))

    big_raw = b"x" * (FileOperations.EDIT_MAX_FILE_SIZE + 1)
    big = _seed(workspace, "big.txt", big_raw)
    with pytest.raises(ValueError, match="too large"):
        ops.edit_range(big, 1, 1, "x", base_sha256=_sha(big_raw))


def test_edit_range_on_a_missing_target_raises_file_not_found(workspace, ops):
    resolved = _rp(workspace, "nope.txt")
    with pytest.raises(FileNotFoundError):
        ops.edit_range(resolved, 1, 1, "x", base_sha256=_sha(b""))


# --------------------------------------------------------------------------
# BL-159: append adopts the target convention
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target,caller,expected",
    [
        (b"a\n", "b\n", b"a\nb\n"),
        (b"a\n", "b\r\n", b"a\nb\n"),
        (b"a\n", "b\r\nc\n", b"a\nb\nc\n"),
        (b"a\r\n", "b\n", b"a\r\nb\r\n"),
        (b"a\r\n", "b\r\n", b"a\r\nb\r\n"),
        (b"a\r\n", "b\nc\r\n", b"a\r\nb\r\nc\r\n"),
        (b"a\r\n", "x\r\r\n", b"a\r\nx\r\n\r\n"),
        (b"a\n", "b", b"a\nb"),
        (b"a\r\n", "b", b"a\r\nb"),
        (b"\n", "a\r\n", b"\na\n"),
        (b"\r\n", "a\n", b"\r\na\r\n"),
        (b"", "b\r\n", b"b\r\n"),
        (b"hello", "b\r\n", b"hellob\r\n"),
        (b"hello", "b\n", b"hellob\n"),
    ],
)
def test_append_adopts_the_target_convention(workspace, ops, target, caller, expected):
    resolved = _seed(workspace, "t.txt", target)
    result = ops.append_file(resolved, caller)
    assert (workspace / "t.txt").read_bytes() == expected
    assert result["bytes_written"] == len(caller.encode("utf-8"))
    assert b"\r\r\n" not in (workspace / "t.txt").read_bytes()


def test_lf_append_of_crlf_caller_stays_a_single_convention(workspace, ops):
    resolved = _seed(workspace, "a.txt", b"first\n")
    ops.append_file(resolved, "second\r\n")
    raw = (workspace / "a.txt").read_bytes()
    assert raw == b"first\nsecond\n"
    assert load_snapshot(resolved.absolute).newline == "LF"


def test_mixed_append_target_is_refused_before_mutation(workspace, ops):
    raw = b"alpha\r\nbeta\ngamma\n"
    resolved = _seed(workspace, "m.txt", raw)
    with pytest.raises(EditReasonError) as exc:
        ops.append_file(resolved, "tail\n")
    assert exc.value.reason == domain.MIXED_NEWLINES.name
    assert (workspace / "m.txt").read_bytes() == raw


def test_bare_cr_append_target_is_mixed_and_refused(workspace, ops):
    raw = b"a\rb\r"
    resolved = _seed(workspace, "mac.txt", raw)
    with pytest.raises(EditReasonError) as exc:
        ops.append_file(resolved, "c\n")
    assert exc.value.reason == domain.MIXED_NEWLINES.name
    assert (workspace / "mac.txt").read_bytes() == raw


def test_empty_append_on_mixed_target_still_refuses(workspace, ops):
    raw = b"a\r\nb\n"
    resolved = _seed(workspace, "m.txt", raw)
    with pytest.raises(EditReasonError) as exc:
        ops.append_file(resolved, "")
    assert exc.value.reason == domain.MIXED_NEWLINES.name
    assert (workspace / "m.txt").read_bytes() == raw


def test_non_utf8_append_target_keeps_the_caller_bytes(workspace, ops):
    raw = b"\xff\xfe"
    resolved = _seed(workspace, "bin.dat", raw)
    result = ops.append_file(resolved, "z\r\n")
    assert (workspace / "bin.dat").read_bytes() == raw + b"z\r\n"
    assert result["bytes_written"] == len("z\r\n".encode("utf-8"))


def test_executor_reports_caller_bytes_after_crlf_append(workspace, ops):
    _seed(workspace, "t.txt", b"a\r\n")
    caller = "b\n"
    result = WriteExecutor(file_ops=ops).execute_from_content(
        action="append",
        path="t.txt",
        current_client_root=str(workspace),
        content=caller,
    )
    assert result["status"] == "success", result
    assert result["bytes_written"] == len(caller.encode("utf-8"))
    assert (workspace / "t.txt").read_bytes() == b"a\r\nb\r\n"


def test_executor_mixed_append_refusal_on_both_adapters(workspace, ops):
    raw = b"a\r\nb\n"
    _seed(workspace, "m.txt", raw)
    executor = WriteExecutor(file_ops=ops)
    auto = executor.execute_from_content(
        action="append",
        path="m.txt",
        current_client_root=str(workspace),
        content="z\n",
    )
    assert auto["failure_class"] == domain.MIXED_NEWLINES.name
    assert auto["reason_code"] == domain.MIXED_NEWLINES.name
    assert auto["failure_class"] != "domain"
    assert auto["reason_code"] != "operation_failed"

    payload = workspace / "payload.txt"
    payload.write_bytes(b"z\n")
    pending = executor.execute_from_event({
        "action": "append",
        "path": "m.txt",
        "current_client_root": str(workspace),
        "payload_file": str(payload),
        "target_pre_hash": load_snapshot(workspace / "m.txt").sha256,
    })
    assert pending["failure_class"] == domain.MIXED_NEWLINES.name
    assert pending["reason_code"] == domain.MIXED_NEWLINES.name
    assert (workspace / "m.txt").read_bytes() == raw
