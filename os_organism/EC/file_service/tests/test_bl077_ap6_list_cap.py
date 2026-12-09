"""list_directory gains an entry cap through the existing ClientLimits."""

import shutil
import tempfile
from pathlib import Path

import pytest

from os_organism.EC.file_service.file_ops import ClientLimits, FileOperations
from os_organism.EC.file_service.path_resolver import resolve as _resolve_path

pytestmark = [
    pytest.mark.os_organism_proof("s1.file_io_search_resource_bounds.oracle"),
    pytest.mark.os_organism_proof("s1.workspace_path_containment.wiring"),
]


def _rp(root: Path, rel: str):
    resolved = _resolve_path(str(root), rel)
    assert not hasattr(resolved, "reason"), f"unexpected rejection: {resolved}"
    return resolved


class TestListDirectoryCap:

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir) / "ws"
        self.workspace.mkdir()
        # Shared prefix so the names genuinely interleave under sorted():
        # e00(dir) e01(file) e02(dir) e03(file) ... A `d*`/`f*` naming would
        # sort every directory ahead of every file and would not exercise the
        # combined stream at all.
        for i in range(10):
            if i % 2 == 0:
                (self.workspace / f"e{i:02d}").mkdir()
            else:
                (self.workspace / f"e{i:02d}").write_text("x", encoding="utf-8")
        self.file_ops = FileOperations()

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def _list(self, max_lines: int) -> dict:
        return self.file_ops.list_directory(
            _rp(self.workspace, "."), ClientLimits(max_lines=max_lines, max_bytes=0)
        )

    @pytest.mark.tier_b
    def test_zero_max_lines_is_unlimited(self):
        """The documented sentinel maps onto 'no entry cap' with no special
        case, so an ungoverned caller keeps today's behaviour exactly."""
        result = self._list(0)
        assert result["total_items"] == 10
        assert result["returned_items"] == 10
        assert "reduction" not in result
        assert len(result["files"]) + len(result["directories"]) == 10

    def test_cap_limits_delivered_entries(self):
        result = self._list(4)
        assert result["returned_items"] == 4
        assert len(result["files"]) + len(result["directories"]) == 4

    @pytest.mark.tier_b
    def test_total_items_stays_the_true_total(self):
        """The whole directory is still walked: 'N of M' is only actionable if
        M is real."""
        result = self._list(4)
        assert result["total_items"] == 10

    @pytest.mark.tier_b
    def test_the_entry_limit_event_tracks_the_difference(self):
        assert self._list(4)["reduction"] == {"events": [{
            "stage": "tool", "reason": "entry_limit", "unit": "entries",
            "limit": 4, "delivered": 4, "available": 10,
        }]}
        assert "reduction" not in self._list(10)
        assert "reduction" not in self._list(99)

    @pytest.mark.tier_b
    def test_a_cap_at_exactly_the_entry_count_is_not_truncation(self):
        result = self._list(10)
        assert result["returned_items"] == result["total_items"] == 10
        assert "reduction" not in result

    @pytest.mark.tier_b
    def test_the_cap_falls_on_the_combined_sorted_stream(self):
        """Not per list: a per-list cap would empty one while the other
        survives, and the delivered sample would stop representing the
        directory."""
        result = self._list(4)
        assert len(result["directories"]) == 2   # e00, e02
        assert len(result["files"]) == 2         # e01, e03
        assert [d["name"] for d in result["directories"]] == ["e00", "e02"]
        assert [f["name"] for f in result["files"]] == ["e01", "e03"]

    @pytest.mark.tier_b
    def test_the_cut_is_the_alphabetical_tail(self):
        """The policy stated plainly: the first N entries of the sorted stream
        are delivered, exactly like `ls | head -N`. It is deterministic and
        explainable, but it is NOT a proportional split -- a directory whose
        names happen to group by type will see the cap land on one type first.
        That is a property of the names, not a rule privileging either list."""
        result = self._list(3)
        delivered = sorted(
            [d["name"] for d in result["directories"]]
            + [f["name"] for f in result["files"]]
        )
        assert delivered == ["e00", "e01", "e02"]

    @pytest.mark.tier_b
    def test_cap_of_one_still_returns_one_entry(self):
        result = self._list(1)
        assert result["returned_items"] == 1
        assert [e["reason"] for e in result["reduction"]["events"]] == ["entry_limit"]

    @pytest.mark.tier_b
    def test_unreduced_shape_carries_only_the_listing_keys(self):
        """No reduction, no `reduction` key -- and no legacy flag (BL-128)."""
        result = self._list(0)
        assert set(result) == {
            "path", "files", "directories", "total_items", "returned_items",
        }
        assert result["path"] == "."

    @pytest.mark.tier_b
    def test_empty_directory(self):
        empty = self.workspace / "e00"
        result = self.file_ops.list_directory(
            _rp(self.workspace, "e00"), ClientLimits(max_lines=5, max_bytes=0)
        )
        assert empty.is_dir()
        assert result["total_items"] == 0
        assert result["returned_items"] == 0
        assert "reduction" not in result

    @pytest.mark.tier_b
    def test_max_bytes_does_not_cap_entries(self):
        """max_bytes is a size limit and is deliberately not the entry lever;
        bytes are bounded downstream by the worker's result budget."""
        result = self.file_ops.list_directory(
            _rp(self.workspace, "."), ClientLimits(max_lines=0, max_bytes=1)
        )
        assert result["returned_items"] == 10
        assert "reduction" not in result
