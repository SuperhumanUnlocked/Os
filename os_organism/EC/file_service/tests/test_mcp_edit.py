from unittest.mock import patch

import pytest

# target_pre_hash is bare 64 lowercase hex since BL-084 AP-1 M0 unified the
# two hash spellings; the validator is the contract-bound one, not a re-typed
# format check here.
from os_organism.EC.file_service.file_ops import is_sha256_hex

from .conftest import create_session

pytestmark = pytest.mark.os_organism_proof("s1.pending_write_integrity.oracle")


class TestEditDryRun:
    """dry_run=True: preview flow (read governance)."""

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        ("filename", "content", "edits", "diff_fragments"),
        [
            # Single edit in dry_run returns success + diff preview, no write.
            ("edit_test.txt", "Hello World\nLine 2\n",
             [{"old_text": "Hello World", "new_text": "Hello Gepetto"}],
             ['-Hello World', '+Hello Gepetto']),
            # All edits in a multi-edit dry_run reflect in the returned diff.
            ("multi_edit.txt", "AAA\nBBB\nCCC\n",
             [
                 {"old_text": "AAA", "new_text": "XXX"},
                 {"old_text": "CCC", "new_text": "ZZZ"},
             ],
             ['-AAA', '+XXX', '-CCC', '+ZZZ']),
            # All edits in a list apply in sequence on the same dry_run.
            ("atomic.txt", "first\nsecond\nthird\n",
             [
                 {"old_text": "first", "new_text": "1st"},
                 {"old_text": "second", "new_text": "2nd"},
                 {"old_text": "third", "new_text": "3rd"},
             ],
             ['+1st', '+2nd', '+3rd']),
        ],
        ids=[
            "single_edit_dry_run_returns_preview",
            "multiple_edits_dry_run",
            "multiple_edits_applied_atomically",
        ],
    )
    def test_single_edit_dry_run_returns_preview(
        self, mcp_adapter, temp_workspace, filename, content, edits, diff_fragments,
    ):
        """dry_run returns success + a diff preview reflecting every edit, no write."""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / filename
        target.write_text(content, encoding='utf-8')

        result = mcp_adapter.handle_edit(filename, edits, dry_run=True)

        assert result['status'] == 'success'
        assert result['dry_run'] is True
        assert result['edits_preview'] == len(edits)
        assert 'diff' in result
        for fragment in diff_fragments:
            assert fragment in result['diff']

    @patch('time.sleep')
    def test_dry_run_no_session_returns_session_required(self, mock_sleep, mcp_adapter, temp_workspace):
        """dry_run is still read-governance: without session returns session_required."""
        target = temp_workspace['workspace'] / "no_session.txt"
        target.write_text("content", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "no_session.txt",
            [{"old_text": "content", "new_text": "new"}],
            dry_run=True,
        )

        assert result['status'] == 'session_required'


class TestEditWriteFlow:
    """dry_run=False: write governance → pending_confirmation."""

    @patch('time.sleep')
    def test_single_edit_pending_confirmation(self, mock_sleep, mcp_adapter, temp_workspace):
        """dry_run=False routes through write governance: pending_confirmation."""
        target = temp_workspace['workspace'] / "write_edit.txt"
        target.write_text("Old Value\n", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "write_edit.txt",
            [{"old_text": "Old Value", "new_text": "New Value"}],
            dry_run=False,
        )

        assert result['status'] == 'pending_confirmation'
        assert 'meta' in result
        assert result['meta']['request_id'].startswith('req_')
        assert result['edits_applied'] == 1
        assert 'diff' in result

    @patch('time.sleep')
    def test_target_pre_hash_calculated_for_edit(self, mock_sleep, mcp_adapter, temp_workspace):
        """Edit request carries target_pre_hash and the post-edit content (not original)."""
        target = temp_workspace['workspace'] / "hash_edit.txt"
        target.write_text("hash me\n", encoding='utf-8')

        requests_captured = []
        original_create = mcp_adapter.confirmation_hub.create_request

        def capture_request(*args, **kwargs):
            requests_captured.append(kwargs)
            return original_create(*args, **kwargs)

        mcp_adapter.confirmation_hub.create_request = capture_request

        mcp_adapter.handle_edit(
            "hash_edit.txt",
            [{"old_text": "hash me", "new_text": "hashed"}],
            dry_run=False,
        )

        assert len(requests_captured) == 1
        assert requests_captured[0]['target_pre_hash'] is not None
        assert is_sha256_hex(requests_captured[0]['target_pre_hash'])
        assert 'hashed' in requests_captured[0]['content']
        assert 'hash me' not in requests_captured[0]['content']


class TestEditContentIntegrity:
    """Content correctness and surrounding content preservation."""

    def test_edits_preserve_surrounding_content(self, mcp_adapter, temp_workspace):
        """Targeted lines change; surrounding lines stay out of the diff."""
        create_session(mcp_adapter)
        original = "Line 1: keep\nLine 2: change_me\nLine 3: keep\n"
        target = temp_workspace['workspace'] / "preserve.txt"
        target.write_text(original, encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "preserve.txt",
            [{"old_text": "change_me", "new_text": "changed"}],
            dry_run=True,
        )

        assert result['status'] == 'success'
        assert '-Line 2: change_me' in result['diff']
        assert '+Line 2: changed' in result['diff']
        assert '-Line 1: keep' not in result['diff']
        assert '-Line 3: keep' not in result['diff']


class TestEditValidation:
    """Validation error cases."""

    @pytest.mark.parametrize(
        ("filename", "content", "old_text", "new_text", "error", "matches_found"),
        [
            # old_text absent from file: edit_validation_failed with not_found.
            ("notfound.txt", "actual content\n", "nonexistent text", "replacement", 'not_found', 0),
            # old_text appears multiple times: edit_validation_failed with match count.
            ("dupes.txt", "word\nword\nword\n", "word", "replaced", 'multiple_matches', 3),
        ],
        ids=["old_text_not_found", "old_text_multiple_matches"],
    )
    def test_old_text_not_found(
        self, mcp_adapter, temp_workspace, filename, content, old_text, new_text, error, matches_found,
    ):
        """old_text not uniquely present: edit_validation_failed with error + match count."""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / filename
        target.write_text(content, encoding='utf-8')

        result = mcp_adapter.handle_edit(
            filename,
            [{"old_text": old_text, "new_text": new_text}],
            dry_run=True,
        )

        assert result['status'] == 'error'
        assert result['failure_class'] == 'edit_validation_failed'
        assert len(result['edit_details']) == 1
        assert result['edit_details'][0]['error'] == error
        assert result['edit_details'][0]['matches_found'] == matches_found

    @pytest.mark.tier_b
    def test_empty_edits_list(self, mcp_adapter, temp_workspace):
        create_session(mcp_adapter)

        result = mcp_adapter.handle_edit("test.txt", [], dry_run=True)

        assert result['status'] == 'error'

    @pytest.mark.parametrize(
        "edit",
        [{"new_text": "y"}, {"old_text": "x"}],
        ids=["missing_old_text", "missing_new_text"],
    )
    def test_edit_missing_old_or_new_text_is_refused(self, mcp_adapter, temp_workspace, edit):
        """An edit object without both keys is refused as input, before routing."""
        create_session(mcp_adapter)
        (temp_workspace['workspace'] / "shape.txt").write_text("x\n", encoding='utf-8')

        result = mcp_adapter.handle_edit("shape.txt", [edit], dry_run=True)

        assert result == {
            "status": "error",
            "message": "Edit 0: missing old_text or new_text",
        }

    def test_mixed_valid_invalid_edits_all_rejected(self, mcp_adapter, temp_workspace):
        """One invalid edit in the list rejects ALL edits (atomicity); details name only the invalid."""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / "mixed.txt"
        target.write_text("valid_target\nother_line\n", encoding='utf-8')

        result = mcp_adapter.handle_edit(
            "mixed.txt",
            [
                {"old_text": "valid_target", "new_text": "replaced"},
                {"old_text": "does_not_exist", "new_text": "nope"},
            ],
            dry_run=True,
        )

        assert result['status'] == 'error'
        assert result['failure_class'] == 'edit_validation_failed'
        assert len(result['edit_details']) == 1
        assert result['edit_details'][0]['index'] == 1
        assert result['edit_details'][0]['error'] == 'not_found'

    def test_edit_nonexistent_file(self, mcp_adapter, temp_workspace):
        """Non-existent target file: governance denies before edit logic runs."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_edit(
            "does_not_exist.txt",
            [{"old_text": "x", "new_text": "y"}],
            dry_run=True,
        )

        assert result['status'] == 'denied'
        assert 'not_found' in result.get('reason', '').lower() or 'not found' in result.get('reason', '').lower()

    @pytest.mark.parametrize(
        ("filename", "data", "old_text", "new_text", "reason_fragment"),
        [
            # File > 1MB rejected with 'too large' error.
            ("large.txt", ("x" * (1_048_577)).encode('utf-8'), "x", "y", 'too large'),
            # Binary file (null bytes present) rejected with 'binary' error.
            ("binary.bin", b"Some text\x00with null bytes", "Some text", "replaced", 'binary'),
        ],
        ids=["edit_file_over_1mb", "edit_binary_file"],
    )
    def test_edit_file_over_1mb(
        self, mcp_adapter, temp_workspace, filename, data, old_text, new_text, reason_fragment,
    ):
        """Oversized or binary target rejected with a reason naming the cause."""
        create_session(mcp_adapter)
        target = temp_workspace['workspace'] / filename
        target.write_bytes(data)

        result = mcp_adapter.handle_edit(
            filename,
            [{"old_text": old_text, "new_text": new_text}],
            dry_run=True,
        )

        assert result['status'] == 'error'
        assert reason_fragment in result['reason'].lower()
        assert 'message' not in result


class TestEditGovernance:
    """Governance edges: path escape, validation does not leak into pending state."""

    def test_edit_path_escape_denied(self, mcp_adapter, temp_workspace):
        """Path escape denied at governance gate."""
        create_session(mcp_adapter)

        result = mcp_adapter.handle_edit(
            "../../etc/passwd",
            [{"old_text": "root", "new_text": "hacked"}],
            dry_run=True,
        )

        assert result['status'] == 'denied'

    @patch('time.sleep')
    def test_validation_error_does_not_create_pending_request(self, mock_sleep, mcp_adapter, temp_workspace):
        """Validation failure must NOT create a pending request."""
        target = temp_workspace['workspace'] / "no_pending.txt"
        target.write_text("content\n", encoding='utf-8')

        requests_captured = []
        original_create = mcp_adapter.confirmation_hub.create_request

        def capture_request(*args, **kwargs):
            requests_captured.append(kwargs)
            return original_create(*args, **kwargs)

        mcp_adapter.confirmation_hub.create_request = capture_request

        result = mcp_adapter.handle_edit(
            "no_pending.txt",
            [{"old_text": "nonexistent", "new_text": "replaced"}],
            dry_run=False,
        )

        assert result['status'] == 'error'
        # Wire vocabulary: error -> failure_class (router-side standard;
        # symmetric to edit_dry_run).
        assert result['failure_class'] == 'edit_validation_failed'
        assert len(requests_captured) == 0
