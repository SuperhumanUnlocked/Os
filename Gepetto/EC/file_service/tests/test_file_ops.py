# ---
# Header_Standard: "V1.4"
# Title: "File Operations Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.FileOps"
# FilePath: "Gepetto/EC/file_service/tests/test_file_ops.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for file_ops.py: truncation and all read/write operations
#   with limit enforcement. file_ops is workspace-stateless:
#   methods consume a ResolvedPath built via the real PathResolver. Boundary
#   rejection is tested in test_path_resolver.py, not here.
# Version: "0.1.0"
# DocID: "a2b3c4d5e6f7889012345678901234ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.FileOps"
#   - "Gepetto.EC.FileService.PathResolver"
# DependsOn:
#   - "pip:pytest"
# ---

"""Unit tests for file_ops. Workspace-stateless: every path-taking method
takes a ResolvedPath resolved through the real PathResolver via _rp(), so
tests exercise the production boundary contract. Boundary-escape rejection
is covered by test_path_resolver.py, not here."""

import os
import shutil
import tempfile
from pathlib import Path

import pytest

# Import with flexible package/script handling
try:
    from .. import bounds
    from ..file_ops import (
        ClientLimits,
        FileOperations,
        effective_byte_cap,
        truncate_to_bytes_safe,
    )
    from ..path_resolver import ResolvedPath
    from ..path_resolver import resolve as _resolve_path
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    import bounds
    from file_ops import (
        ClientLimits,
        FileOperations,
        effective_byte_cap,
        truncate_to_bytes_safe,
    )
    from path_resolver import ResolvedPath
    from path_resolver import resolve as _resolve_path


def _rp(workspace, rel: str) -> ResolvedPath:
    """Build a ResolvedPath via the real PathResolver. The resolver checks the
    boundary only (not existence), so non-existent in-jail targets still yield a
    ResolvedPath and the operational FileNotFoundError surfaces from the file_ops
    method, exactly as in production.
    """
    result = _resolve_path(workspace, rel)
    assert isinstance(result, ResolvedPath), f"unexpected resolution: {result}"
    return result


def _reasons(body) -> list:
    """The reduction reasons a producer recorded, in order ([] if none)."""
    if not isinstance(body, dict):
        body = body.to_dict()
    return [e["reason"] for e in body.get("reduction", {}).get("events", [])]


class TestTruncation:

    def test_no_truncation_needed(self):
        content = "Hello World"
        result, truncated = truncate_to_bytes_safe(content, 100)
        
        assert result == content
        assert truncated is False
    
    def test_ascii_truncation(self):
        content = "Hello World" * 10
        result, truncated = truncate_to_bytes_safe(content, 50)
        
        assert len(result.encode('utf-8')) <= 50
        assert truncated is True
        assert result.startswith("Hello")
    
    def test_utf8_safe_truncation(self):
        """Truncation should not break UTF-8 encoding"""
        content = "🔒" * 100  # Each emoji is 4 bytes
        result, truncated = truncate_to_bytes_safe(content, 50)

        result.encode('utf-8')
        
        assert len(result.encode('utf-8')) <= 50
        assert truncated is True
    
    def test_mixed_utf8_truncation(self):
        content = "Hello 🌍 World 🚀" * 20
        result, truncated = truncate_to_bytes_safe(content, 100)

        result.encode('utf-8')
        
        assert len(result.encode('utf-8')) <= 100
        assert truncated is True


class TestFileOperations:

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations()

        self.test_file = self.workspace / "test.txt"
        self.test_file.write_text("Line 1\nLine 2\nLine 3\nLine 4\nLine 5\n")

        self.large_file = self.workspace / "large.txt"
        self.large_file.write_text("".join(f"Line {i}\n" for i in range(1, 101)))

        (self.workspace / "subdir").mkdir()
        (self.workspace / "subdir" / "nested.txt").write_text("Nested content")

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)
    
    def test_list_directory_root(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.list_directory(_rp(self.workspace, "."), limits)
        
        assert result["path"] == "."
        assert result["total_items"] == 3  # test.txt, large.txt, subdir
        assert len(result["files"]) == 2
        assert len(result["directories"]) == 1
    
    def test_list_directory_subdirectory(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.list_directory(_rp(self.workspace, "subdir"), limits)
        
        assert result["path"] == "subdir"
        assert len(result["files"]) == 1
        assert result["files"][0]["name"] == "nested.txt"
    
    def test_list_nonexistent_directory(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        
        with pytest.raises(FileNotFoundError):
            self.file_ops.list_directory(_rp(self.workspace, "nonexistent"), limits)
    
    def test_read_preview_no_limit(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_preview(_rp(self.workspace, "test.txt"), lines=3, limits=limits)
        
        assert result.lines_returned == 3
        assert result.total_lines == 5
        assert _reasons(result) == ["line_window"]
        assert "Line 1" in result.content
        assert "Line 3" in result.content
        assert "Line 4" not in result.content
    
    def test_read_preview_with_line_limit(self):
        limits = ClientLimits(max_lines=2, max_bytes=0)
        result = self.file_ops.read_preview(_rp(self.workspace, "test.txt"), lines=10, limits=limits)

        assert result.lines_returned == 2
        assert _reasons(result) == ["line_window"]
        assert "Line 1" in result.content
        assert "Line 2" in result.content
        assert "Line 3" not in result.content
    
    def test_read_preview_with_byte_limit(self):
        limits = ClientLimits(max_lines=100, max_bytes=20)
        result = self.file_ops.read_preview(_rp(self.workspace, "test.txt"), lines=10, limits=limits)

        assert len(result.content.encode('utf-8')) <= 20
        assert _reasons(result) == ["byte_limit"]
    
    def test_read_file_no_limit(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_file(_rp(self.workspace, "test.txt"), limits=limits)

        assert result.lines_returned == 5
        assert result.total_lines == 5
        assert _reasons(result) == []
        assert "Line 1" in result.content
        assert "Line 5" in result.content

    def test_read_file_ignores_max_lines(self):
        """read_file returns all lines even when max_lines is set"""
        limits = ClientLimits(max_lines=2, max_bytes=0)
        result = self.file_ops.read_file(_rp(self.workspace, "test.txt"), limits=limits)

        assert result.lines_returned == 5
        assert _reasons(result) == []
        assert "Line 5" in result.content

    def test_read_file_with_byte_limit(self):
        """read_file enforces max_bytes as the hard cap"""
        limits = ClientLimits(max_lines=0, max_bytes=20)
        result = self.file_ops.read_file(_rp(self.workspace, "test.txt"), limits=limits)

        assert len(result.content.encode('utf-8')) <= 20
        assert _reasons(result) == ["byte_limit"]

    def test_read_tail_no_limit(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_tail(_rp(self.workspace, "test.txt"), lines=2, limits=limits)
        
        assert result.lines_returned == 2
        assert result.total_lines == 5
        assert _reasons(result) == ["line_window"]
        assert "Line 4" in result.content
        assert "Line 5" in result.content
        assert "Line 1" not in result.content
    
    def test_read_tail_with_line_limit(self):
        limits = ClientLimits(max_lines=1, max_bytes=0)
        result = self.file_ops.read_tail(_rp(self.workspace, "test.txt"), lines=10, limits=limits)

        assert result.lines_returned == 1
        assert _reasons(result) == ["line_window"]
        assert "Line 5" in result.content
    
    def test_read_range_valid(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_range(_rp(self.workspace, "test.txt"), start=2, end=4, limits=limits)
        
        assert result.lines_returned == 3  # Lines 2, 3, 4
        assert "Line 2" in result.content
        assert "Line 4" in result.content
        assert "Line 1" not in result.content
        assert "Line 5" not in result.content
    
    def test_read_range_with_limit(self):
        limits = ClientLimits(max_lines=2, max_bytes=0)
        result = self.file_ops.read_range(_rp(self.workspace, "test.txt"), start=1, end=10, limits=limits)

        assert result.lines_returned == 2
        assert _reasons(result) == ["line_window"]
    
    def test_read_range_invalid(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        
        with pytest.raises(ValueError):
            self.file_ops.read_range(_rp(self.workspace, "test.txt"), start=0, end=5, limits=limits)
        
        with pytest.raises(ValueError):
            self.file_ops.read_range(_rp(self.workspace, "test.txt"), start=5, end=2, limits=limits)
    
    def test_read_nonexistent_file(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        
        with pytest.raises(FileNotFoundError):
            self.file_ops.read_preview(_rp(self.workspace, "nonexistent.txt"), lines=10, limits=limits)
    
    def test_line_window_is_recorded_as_an_event(self):
        limits = ClientLimits(max_lines=2, max_bytes=0)
        result = self.file_ops.read_preview(_rp(self.workspace, "large.txt"), lines=10, limits=limits)
        
        assert _reasons(result) == ["line_window"]


class TestEffectiveByteCap:
    """effective_byte_cap substitutes the safety ceiling for max_bytes==0."""

    def test_zero_resolves_to_ceiling(self):
        """max_bytes==0 (formerly 'unlimited') -> bounds.DEFAULT_BYTE_CEILING."""
        limits = ClientLimits(max_lines=0, max_bytes=0)
        assert effective_byte_cap(limits) == bounds.DEFAULT_BYTE_CEILING

    def test_positive_is_honoured(self):
        """A positive max_bytes is returned unchanged."""
        limits = ClientLimits(max_lines=0, max_bytes=4096)
        assert effective_byte_cap(limits) == 4096

    def test_ceiling_read_at_call_time(self, monkeypatch):
        """The ceiling is read as a module attribute at call time, so an
        env/test override takes effect without re-import."""
        monkeypatch.setattr(bounds, "DEFAULT_BYTE_CEILING", 12345)
        limits = ClientLimits(max_lines=0, max_bytes=0)
        assert effective_byte_cap(limits) == 12345

    def test_default_is_32_mib(self):
        """Default ceiling is 32 MiB when GEPETTO_READ_BYTE_CEILING is unset."""
        assert bounds.DEFAULT_BYTE_CEILING == 32 * 1024 * 1024


class TestByteCeilingEnforcement:
    """max_bytes==0 now caps at bounds.DEFAULT_BYTE_CEILING at the read sites
    (no unbounded read). Exercised with a small monkeypatched ceiling so no
    32 MiB fixture is needed; covers a whole-file read and a line-read.
    """

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations()
        # 35 bytes, comfortably over the 20-byte test ceiling below.
        self.test_file = self.workspace / "test.txt"
        self.test_file.write_text("Line 1\nLine 2\nLine 3\nLine 4\nLine 5\n")

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def test_read_file_zero_bytes_capped_at_ceiling(self, monkeypatch):
        """Whole-file read with max_bytes==0 truncates at the ceiling (the
        primary OOM site), instead of returning the file unbounded."""
        monkeypatch.setattr(bounds, "DEFAULT_BYTE_CEILING", 20)
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_file(_rp(self.workspace, "test.txt"), limits=limits)

        assert _reasons(result) == ["byte_limit"]
        assert len(result.content.encode('utf-8')) <= 20

    def test_read_preview_zero_bytes_capped_at_ceiling(self, monkeypatch):
        """A line-read site (read_preview) also caps at the ceiling when
        max_bytes==0. lines=10 exceeds the 5-line file, so the only
        truncation source is the byte ceiling."""
        monkeypatch.setattr(bounds, "DEFAULT_BYTE_CEILING", 20)
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_preview(
            _rp(self.workspace, "test.txt"), lines=10, limits=limits
        )

        assert _reasons(result) == ["byte_limit"]
        assert len(result.content.encode('utf-8')) <= 20

    def test_read_file_zero_bytes_under_ceiling_not_truncated(self):
        """With the real 32 MiB ceiling, a small file read with max_bytes==0
        is NOT byte-truncated (existing behaviour preserved)."""
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_file(_rp(self.workspace, "test.txt"), limits=limits)

        assert _reasons(result) == []
        assert "Line 5" in result.content


class TestStat:
    """access_stat: O(1) path metadata, no content read, no
    directory walk. Boundary (outside-root -> denied) is enforced upstream in
    the router; here we cover the file_ops contract: existence/type/size/mtime
    and the missing-inside-root -> exists=False result (never raises)."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations()
        self.body = "Line 1\nLine 2\nLine 3\n"
        (self.workspace / "test.txt").write_text(self.body)
        (self.workspace / "subdir").mkdir()

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def test_stat_file(self):
        result = self.file_ops.stat(_rp(self.workspace, "test.txt"))
        assert result["exists"] is True
        assert result["type"] == "file"
        # True on-disk byte size (Windows may translate \n -> \r\n on write, so
        # compare against the OS size, not the in-memory string length).
        assert result["size_bytes"] == (self.workspace / "test.txt").stat().st_size
        assert result["size_bytes"] > 0
        assert result["path"] == "test.txt"

    def test_stat_file_modified_at_is_iso8601_utc(self):
        result = self.file_ops.stat(_rp(self.workspace, "test.txt"))
        # ISO-8601 with explicit UTC offset; round-trips via fromisoformat.
        from datetime import datetime
        parsed = datetime.fromisoformat(result["modified_at"])
        assert parsed.utcoffset() is not None

    def test_stat_directory_has_null_size(self):
        """Directory: no recursive sum -> size_bytes is None (stays O(1))."""
        result = self.file_ops.stat(_rp(self.workspace, "subdir"))
        assert result["exists"] is True
        assert result["type"] == "directory"
        assert result["size_bytes"] is None
        assert result["modified_at"] is not None

    def test_stat_missing_inside_root_is_exists_false(self):
        """A path inside the root that does not exist -> exists=False, never
        FileNotFoundError (that boundary is denied, this one is not)."""
        result = self.file_ops.stat(_rp(self.workspace, "nope.txt"))
        assert result["exists"] is False
        assert result["type"] is None
        assert result["size_bytes"] is None
        assert result["modified_at"] is None
        assert result["path"] == "nope.txt"


class TestFind:
    """access_find: name/glob search — iterative os.scandir, BREADTH-FIRST,
    deterministic (per-dir alphabetical), jailed (symlinks not followed), and
    bounded (scan_ceiling / max_depth / max_results). Boundary escape at the
    root -> denied upstream; here we exercise the file_ops walk contract."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations()
        # root/ a.py b.txt  sub/{c.py,d.md}  sub2/{e.py}
        (self.workspace / "a.py").write_text("x")
        (self.workspace / "b.txt").write_text("x")
        (self.workspace / "sub").mkdir()
        (self.workspace / "sub" / "c.py").write_text("x")
        (self.workspace / "sub" / "d.md").write_text("x")
        (self.workspace / "sub2").mkdir()
        (self.workspace / "sub2" / "e.py").write_text("x")

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def test_glob_matches_recursively(self):
        r = self.file_ops.find(_rp(self.workspace, "."), pattern="*.py",
                               type_filter="any", max_results=100)
        assert r["matches"] == ["a.py", "sub/c.py", "sub2/e.py"]
        assert r["match_count"] == 3
        assert _reasons(r) == []

    def test_deterministic_order_across_runs(self):
        r1 = self.file_ops.find(_rp(self.workspace, "."), pattern="*",
                                type_filter="any", max_results=100)
        r2 = self.file_ops.find(_rp(self.workspace, "."), pattern="*",
                                type_filter="any", max_results=100)
        assert r1["matches"] == r2["matches"]
        # Breadth-first (BL-154): the whole of depth 0 -- alphabetical -- comes
        # first, then depth 1, alphabetical within each parent and with the
        # parents in the order depth 0 produced them.
        assert r1["matches"] == [
            "a.py", "b.txt", "sub", "sub2", "sub/c.py", "sub/d.md", "sub2/e.py",
        ]

    def test_type_directory_filter(self):
        r = self.file_ops.find(_rp(self.workspace, "."), pattern="*",
                               type_filter="directory", max_results=100)
        assert r["matches"] == ["sub", "sub2"]

    def test_type_file_filter(self):
        r = self.file_ops.find(_rp(self.workspace, "."), pattern="*.py",
                               type_filter="file", max_results=100)
        assert r["matches"] == ["a.py", "sub/c.py", "sub2/e.py"]

    def test_max_results_ceiling(self):
        r = self.file_ops.find(_rp(self.workspace, "."), pattern="*.py",
                               type_filter="any", max_results=2)
        assert len(r["matches"]) == 2
        assert _reasons(r) == ["result_limit"]

    def test_scan_ceiling_hard_break(self, monkeypatch):
        """The scan ceiling fires INSIDE the walk (per entry), hard-breaking
        before the whole tree is read."""
        monkeypatch.setattr(bounds, "MAX_SCANNED_ENTRIES", 2)
        r = self.file_ops.find(_rp(self.workspace, "."), pattern="*.py",
                               type_filter="any", max_results=100)
        assert r["scanned_entries"] == 2
        assert _reasons(r) == ["scan_ceiling"]

    def test_max_depth_root_only(self, monkeypatch):
        """max_depth=0 => root entries only; the un-entered real subdirs mark
        the result depth-truncated."""
        monkeypatch.setattr(bounds, "MAX_DEPTH", (0, 0))
        r = self.file_ops.find(_rp(self.workspace, "."), pattern="*.py",
                               type_filter="any", max_results=100)
        assert r["matches"] == ["a.py"]  # sub/sub2 not descended
        assert r["scanned_entries"] == 4  # a.py, b.txt, sub, sub2
        assert _reasons(r) == ["depth_limit"]

    def test_depth_cut_is_recorded_beside_an_exactly_full_result(self, monkeypatch):
        """When both max_depth and max_results trip in one walk, the single
        depth cut is recorded; the single match that exactly fills
        max_results=1 is not a cut (D8 N+1), so no result_limit event."""
        # Tree where a subdir ('0deep') sorts BEFORE the matching file ('m.py'),
        # so the depth flag is set before the results cap stops the walk.
        base = self.workspace / "prio"
        base.mkdir()
        (base / "0deep").mkdir()
        (base / "0deep" / "x.py").write_text("x")
        (base / "m.py").write_text("x")
        monkeypatch.setattr(bounds, "MAX_DEPTH", (0, 0))
        r = self.file_ops.find(_rp(self.workspace, "prio"), pattern="*.py",
                               type_filter="any", max_results=1)
        # 0deep -> hit_depth (un-entered subdir at max depth); m.py -> match #1
        # hits max_results and stops. Both flags set; max_depth wins.
        assert r["matches"] == ["prio/m.py"]
        assert _reasons(r) == ["depth_limit"]

    def test_missing_root_raises_file_not_found(self):
        """A missing (but in-jail) root raises -> router maps to denied/race."""
        with pytest.raises(FileNotFoundError):
            self.file_ops.find(_rp(self.workspace, "nope_dir"),
                               pattern="*", type_filter="any", max_results=10)

    def test_symlink_dir_not_followed_stays_in_jail(self):
        """A symlink to a directory OUTSIDE the root is never descended into,
        so no outside path can appear in matches (confinement)."""
        outside = Path(tempfile.mkdtemp())
        try:
            (outside / "secret.py").write_text("x")
            link = self.workspace / "escape"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                pytest.skip("symlink creation not permitted on this host")
            r = self.file_ops.find(_rp(self.workspace, "."), pattern="*.py",
                                   type_filter="any", max_results=100)
            # secret.py lives beyond the symlink; it must not be reachable.
            assert all("secret" not in m for m in r["matches"])
            assert "escape" not in r["matches"]  # symlink != real dir/file
        finally:
            shutil.rmtree(outside, ignore_errors=True)


class TestBreadthFirstStarvation:
    """BL-154: the walk is BREADTH-FIRST, so a bounded budget is spent across a
    level instead of being sunk into whichever subtree sorts first.

    The defect: one fat directory sorting before its siblings consumed the whole
    scan_ceiling / max_results / max_entries budget, and the search root's own
    files -- the shallowest, likeliest answer -- fell out of the result
    entirely. `find` reported match_count 0 for a file sitting in the root it
    was pointed at. These tests pin the shallow entries surviving every ceiling;
    the limit VALUES and their precedence are unchanged and covered above.
    """

    FAT = "adata"          # sorts before the root file below
    ROOT_FILE = "worker-smoke.txt"

    def _starving_root(self, tmp_path, fat_children: int):
        """F2's shape, scaled down: a fat directory that sorts first, plus one
        file in the root. Depth-first reaches the root file only after every
        child of the fat directory."""
        fat = tmp_path / self.FAT
        fat.mkdir()
        for i in range(fat_children):
            (fat / f"f{i:05d}.txt").write_text("x")
        (tmp_path / self.ROOT_FILE).write_text("x")
        return tmp_path

    # -- find -------------------------------------------------------------

    def test_find_scan_ceiling_does_not_starve_the_root_file(self, tmp_path,
                                                             monkeypatch):
        """scan_ceiling: the root's own file is found even though the fat
        directory alone holds more entries than the ceiling allows."""
        root = self._starving_root(tmp_path, fat_children=50)
        monkeypatch.setattr(bounds, "MAX_SCANNED_ENTRIES", 10)

        r = FileOperations().find(_rp(root, "."), pattern=self.ROOT_FILE,
                                  type_filter="any", max_results=20)

        assert r["matches"] == [self.ROOT_FILE]
        assert r["match_count"] == 1
        # The tree really is incomplete, so the walk still says so -- the fix is
        # WHICH entries the budget buys, not the ceiling or its reason.
        assert _reasons(r) == ["scan_ceiling"]
        assert r["scanned_entries"] == 10

    def test_find_max_results_does_not_starve_the_root_file(self, tmp_path):
        """max_results: the shallow entries fill the result, not the first five
        children of the fat directory."""
        root = self._starving_root(tmp_path, fat_children=50)

        r = FileOperations().find(_rp(root, "."), pattern="*",
                                  type_filter="any", max_results=5)

        # Depth 0 is complete and comes first: the fat dir itself, then the
        # root file. Only then does depth 1 spend what is left.
        assert r["matches"][:2] == [self.FAT, self.ROOT_FILE]
        assert r["match_count"] == 5
        assert _reasons(r) == ["result_limit"]

    def test_find_visits_every_entry_of_a_level_before_any_deeper_one(
            self, tmp_path):
        """Level order, stated directly: on a three-level tree every depth-0
        match precedes every depth-1 match, which precedes every depth-2 one."""
        (tmp_path / "a_dir").mkdir()
        (tmp_path / "a_dir" / "inner").mkdir()
        (tmp_path / "a_dir" / "inner" / "deep.txt").write_text("x")
        (tmp_path / "a_dir" / "mid.txt").write_text("x")
        (tmp_path / "b_dir").mkdir()
        (tmp_path / "b_dir" / "mid2.txt").write_text("x")
        (tmp_path / "z_root.txt").write_text("x")

        r = FileOperations().find(_rp(tmp_path, "."), pattern="*",
                                  type_filter="any", max_results=100)

        assert r["matches"] == [
            # depth 0, alphabetical
            "a_dir", "b_dir", "z_root.txt",
            # depth 1: parents in the order depth 0 produced them
            "a_dir/inner", "a_dir/mid.txt", "b_dir/mid2.txt",
            # depth 2
            "a_dir/inner/deep.txt",
        ]
        assert _reasons(r) == []
        assert r["scanned_entries"] == 7  # every entry examined, none twice

    def test_find_scanned_entries_counts_entries_examined(self, tmp_path):
        """scanned_entries keeps its meaning under the level walk: one count per
        directory entry examined, excluded dirs included (they are examined,
        then skipped)."""
        (tmp_path / "keep").mkdir()
        (tmp_path / "keep" / "x.txt").write_text("x")
        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "__pycache__" / "junk.pyc").write_text("x")
        (tmp_path / "r.txt").write_text("x")

        r = FileOperations().find(_rp(tmp_path, "."), pattern="*",
                                  type_filter="any", max_results=100)

        # Examined: __pycache__ (skipped), keep, r.txt, keep/x.txt = 4.
        # junk.pyc is never examined -- __pycache__ is not traversed.
        assert r["scanned_entries"] == 4
        assert r["matches"] == ["keep", "r.txt", "keep/x.txt"]

    # -- directory_tree ---------------------------------------------------

    def test_tree_max_entries_does_not_starve_the_root_file(self, tmp_path):
        """max_entries: the root's own file is in the tree even though the fat
        directory holds more children than the budget allows."""
        root = self._starving_root(tmp_path, fat_children=50)

        t = FileOperations().directory_tree(_rp(root, "."), max_depth=3,
                                            max_entries=10)

        names = [n["name"] for n in t["tree"]]
        assert names == [self.FAT, self.ROOT_FILE]
        assert t["entry_count"] == 10
        assert _reasons(t) == ["entry_limit"]
        # The budget left over after depth 0 went to the fat dir's children.
        assert len(t["tree"][0]["children"]) == 8

    def test_tree_keeps_its_nested_structure_and_result_keys(self, tmp_path):
        """An untruncated tree is unchanged by the level walk: same nesting,
        same keys, same per-node shape."""
        (tmp_path / "a_dir").mkdir()
        (tmp_path / "a_dir" / "inner").mkdir()
        (tmp_path / "a_dir" / "inner" / "deep.txt").write_text("xy")
        (tmp_path / "a_dir" / "mid.txt").write_text("x")
        (tmp_path / "z_root.txt").write_text("xyz")

        t = FileOperations().directory_tree(_rp(tmp_path, "."), max_depth=3,
                                            max_entries=1000)

        assert set(t) == {"path", "tree", "entry_count", "max_depth",
                          "max_entries"}
        assert t["entry_count"] == 5
        assert _reasons(t) == []
        assert t["tree"] == [
            {
                "name": "a_dir", "path": "a_dir", "type": "directory",
                "children": [
                    {
                        "name": "inner", "path": "a_dir/inner",
                        "type": "directory",
                        "children": [
                            {"name": "deep.txt", "path": "a_dir/inner/deep.txt",
                             "type": "file", "size": 2},
                        ],
                    },
                    {"name": "mid.txt", "path": "a_dir/mid.txt",
                     "type": "file", "size": 1},
                ],
            },
            {"name": "z_root.txt", "path": "z_root.txt", "type": "file",
             "size": 3},
        ]

    def test_tree_max_depth_still_bounds_the_walk(self, tmp_path):
        """max_depth is unchanged: a directory whose entries would sit deeper
        than max_depth gets no "children" key at all."""
        (tmp_path / "a_dir").mkdir()
        (tmp_path / "a_dir" / "inner").mkdir()
        (tmp_path / "a_dir" / "inner" / "deep.txt").write_text("x")
        (tmp_path / "z_root.txt").write_text("x")

        t = FileOperations().directory_tree(_rp(tmp_path, "."), max_depth=1,
                                            max_entries=1000)

        a_dir, z_root = t["tree"]
        assert "children" not in z_root                  # a file, never has one
        assert [n["name"] for n in a_dir["children"]] == ["inner"]
        assert "children" not in a_dir["children"][0]    # depth 1 == max_depth
        assert t["entry_count"] == 3                     # deep.txt never counted


class TestFindCaseSemantics:
    """access_find matches case-insensitively (BL-077 AP-7.1), identically on
    every platform, and returns entries at their real on-disk casing.

    The fold is applied to both operands of fnmatchcase rather than by calling
    fnmatch, which would delegate to the host OS convention and make the same
    pattern mean different things on Windows and Linux. These tests are written
    so that a revert to fnmatchcase(entry.name, pattern) fails them.

    Names differ in case PATTERN, never only in case: a case-only pair cannot
    coexist on a case-insensitive filesystem, so such a fixture would not be
    portable."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations()
        # Mixed casing across name and extension.
        (self.workspace / "MASTER.MD").write_text("x")
        (self.workspace / "ReadMe.Md").write_text("x")
        (self.workspace / "lower.md").write_text("x")
        (self.workspace / "Notes.TXT").write_text("x")
        # An excluded dir with a real match inside it, to prove exclusion is
        # unaffected by the fold.
        (self.workspace / "__pycache__").mkdir()
        (self.workspace / "__pycache__" / "cached.md").write_text("x")

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def _find(self, pattern, max_results=100):
        return self.file_ops.find(_rp(self.workspace, "."), pattern=pattern,
                                  type_filter="any", max_results=max_results)

    def test_lowercase_pattern_finds_mixed_case_names(self):
        """The common model behaviour: it types '*.md' and expects the .MD
        files too. Under case-sensitive matching this returned only lower.md."""
        assert self._find("*.md")["matches"] == [
            "MASTER.MD", "ReadMe.Md", "lower.md",
        ]

    def test_uppercase_glob_matches(self):
        """The fold is symmetric: an uppercase pattern is not privileged."""
        assert self._find("*MASTER*.MD")["matches"] == ["MASTER.MD"]

    def test_mixed_case_pattern_matches_regardless_of_stored_case(self):
        assert self._find("readme.md")["matches"] == ["ReadMe.Md"]
        assert self._find("README.MD")["matches"] == ["ReadMe.Md"]
        assert self._find("ReAdMe.mD")["matches"] == ["ReadMe.Md"]

    def test_returned_names_preserve_actual_casing(self):
        """The fold is a matching device only -- it must never reach the
        result. A path returned lowercased would not open."""
        matches = self._find("*.md")["matches"]
        assert "MASTER.MD" in matches
        assert "master.md" not in matches
        assert (self.workspace / "MASTER.MD").exists()

    def test_excluded_dirs_are_still_skipped(self):
        """Exclusions are exact names, not folded patterns: __pycache__ is
        neither matched nor traversed, so cached.md never surfaces."""
        matches = self._find("*")["matches"]
        assert "__pycache__" not in matches
        assert all("cached.md" not in m for m in matches)

    def test_non_matching_pattern_still_returns_nothing(self):
        """The fold widens matching; it does not make everything match."""
        r = self._find("*.py")
        assert r["matches"] == []
        assert r["match_count"] == 0
        assert _reasons(r) == []

    def test_truncation_semantics_unchanged_under_the_fold(self):
        """max_results still caps and still reports its reason -- the fold
        changed which entries match, not how the walk is bounded."""
        r = self._find("*.md", max_results=2)
        assert len(r["matches"]) == 2
        assert r["match_count"] == 2
        assert _reasons(r) == ["result_limit"]


class TestSearchContentEnrichment:
    """access_search_content count enrichment: the result_limit event via N+1,
    cost-aware total_matches (free-only), match_count unchanged. The file has 5
    matching lines followed by 5 non-matching lines so the N+1 precision (vs the
    old blind 'stopped scanning' flag) is exercised."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations()
        # 5 needles, then 5 non-matching lines.
        body = "".join(["needle\n"] * 5 + ["other\n"] * 5)
        (self.workspace / "hits.txt").write_text(body)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def _search(self, max_results):
        return self.file_ops.search_content(
            _rp(self.workspace, "."), "needle", max_results=max_results,
        )

    def test_a_cut_search_records_its_result_limit(self):
        r = self._search(max_results=3)
        assert r["match_count"] == 3           # unchanged contract
        assert len(r["matches"]) == 3
        assert _reasons(r) == ["result_limit"]
        # Cost-aware: exact total not paid on truncation.
        assert r["total_matches"] is None
        assert r["total_matches_known"] is False

    def test_exhausted_total_known_for_free(self):
        r = self._search(max_results=10)
        assert r["match_count"] == 5
        assert _reasons(r) == []
        assert r["total_matches"] == 5
        assert r["total_matches_known"] is True

    def test_exactly_max_results_is_not_truncated(self):
        """N+1 precision: exactly max_results matches (with trailing
        non-matching lines) -> no event. A cap-stop flag would have blindly
        reported a cut here."""
        r = self._search(max_results=5)
        assert r["match_count"] == 5
        assert _reasons(r) == []
        assert r["total_matches"] == 5
        assert r["total_matches_known"] is True

    def test_no_match_is_known_zero(self):
        r = self.file_ops.search_content(
            _rp(self.workspace, "."), "NOPE_xyz", max_results=20,
        )
        assert r["match_count"] == 0
        assert _reasons(r) == []
        assert r["total_matches"] == 0
        assert r["total_matches_known"] is True


class TestSearchContentCaseSemantics:
    """access_search_content case policy (BL-128 D11), identical on every
    platform: query and line compare casefolded; file_pattern matches the
    casefolded path through PurePath.match forced case-sensitive, keeping its
    right-anchored, per-component semantics. Returned paths and line_content
    keep their real casing.

    The 'ß' cases are what make these bite on Windows too: the host's own
    case-insensitive PurePath.match and str.lower() both leave 'ß' != 'ss', so
    a revert to either fails here, not only on POSIX. Names differ in case
    pattern, never only in case (see TestFindCaseSemantics)."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations()
        (self.workspace / "src").mkdir()
        (self.workspace / "src" / "Main.PY").write_text("needle\n")
        (self.workspace / "other").mkdir()
        (self.workspace / "other" / "util.py").write_text("needle\n")
        (self.workspace / "NOTES.TXT").write_text("needle\n")
        (self.workspace / "straße.md").write_text("needle\n", encoding="utf-8")
        (self.workspace / "prose.txt").write_text(
            "Hello World\nSTRASSE\nStraße\nneedle\n", encoding="utf-8",
        )

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def _search(self, query, file_pattern="*"):
        return self.file_ops.search_content(
            _rp(self.workspace, "."), query, file_pattern=file_pattern,
            max_results=100,
        )

    def _paths(self, file_pattern):
        return sorted(m["path"] for m in self._search("needle", file_pattern)["matches"])

    def _lines(self, query):
        return [m["line_content"] for m in self._search(query, "prose.txt")["matches"]]

    # -- content ---------------------------------------------------------

    def test_ascii_case_is_ignored_and_line_content_keeps_its_casing(self):
        assert self._lines("hELLO wORLD") == ["Hello World"]

    def test_sharp_s_meets_double_s_both_ways(self):
        """casefold('ß') == 'ss': one query finds both spellings."""
        assert self._lines("straße") == ["STRASSE", "Straße"]
        assert self._lines("STRASSE") == ["STRASSE", "Straße"]

    def test_casefold_hits_where_lower_misses(self):
        """'STRASSE'.lower() is not in 'straße' -- the pre-D11 str.lower()
        comparison returned only the first line here."""
        assert "strasse" not in "Straße".lower()
        assert self._lines("STRASSE") == ["STRASSE", "Straße"]

    # -- file_pattern ----------------------------------------------------

    def test_lowercase_pattern_matches_mixed_case_file(self):
        assert self._paths("*.py") == ["other/util.py", "src/Main.PY"]
        assert self._paths("*.txt") == ["NOTES.TXT", "prose.txt"]

    def test_uppercase_pattern_matches_lowercase_file(self):
        assert self._paths("UTIL.PY") == ["other/util.py"]
        assert self._paths("*.TXT") == ["NOTES.TXT", "prose.txt"]

    def test_multi_component_pattern_keeps_right_anchored_semantics(self):
        """PurePath.match stays per component: 'src/*.py' selects only the file
        whose parent is src, whatever the casing of either side."""
        assert self._paths("src/*.py") == ["src/Main.PY"]
        assert self._paths("SRC/MAIN.py") == ["src/Main.PY"]
        assert self._paths("other/*.PY") == ["other/util.py"]
        assert self._paths("*/main.py") == ["src/Main.PY"]

    def test_pattern_casefolds_like_find(self):
        """The same fold as access_find: 'STRASSE.MD' names 'straße.md'."""
        assert self._paths("STRASSE.MD") == ["straße.md"]

    def test_non_matching_pattern_still_returns_nothing(self):
        r = self._search("needle", "*.rs")
        assert r["matches"] == []
        assert r["files_searched"] == 0
        assert _reasons(r) == []


class TestSearchCoverageCounters:
    """files_searched counts files whose content was actually scanned;
    oversized and unreadable files count in files_skipped only, so the two sum
    to the files considered after file_pattern and exclusion filtering."""

    def test_unreadable_and_oversized_are_skipped_only(self, tmp_path, monkeypatch):
        (tmp_path / "ok.txt").write_text("needle\n")
        (tmp_path / "big.txt").write_bytes(b"x" * (1_048_576 + 1))
        (tmp_path / "locked.txt").write_text("needle\n")
        (tmp_path / "other.log").write_text("needle\n")   # filtered by file_pattern

        real_open = Path.open

        def failing_text_open(self, mode="r", *args, **kwargs):
            # The binary probe ('rb') succeeds; only the content read fails,
            # which is the path that used to count the file twice.
            if self.name == "locked.txt" and "b" not in mode:
                raise PermissionError("simulated open failure")
            return real_open(self, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", failing_text_open)
        r = FileOperations().search_content(
            _rp(tmp_path, "."), "needle", file_pattern="*.txt",
        )
        assert r["files_searched"] == 1
        assert r["files_skipped"] == 2
        assert r["files_searched"] + r["files_skipped"] == 3
        assert [m["path"] for m in r["matches"]] == ["ok.txt"]
        assert "reduction" not in r


class TestDefaultExcludedDirs:
    """BL-128 AP-7 (F128-07): search, tree and find skip `.venv` by default, from
    one source (fileops.DEFAULT_EXCLUDED_DIRS) that the Catalog default also
    derives from; an explicit tree exclude_patterns still replaces it whole."""

    def _workspace(self, tmp_path):
        (tmp_path / ".venv" / "lib").mkdir(parents=True)
        (tmp_path / ".venv" / "lib" / "site.py").write_text("needle\n")
        (tmp_path / "app.py").write_text("needle\n")
        return tmp_path

    def test_the_walks_read_the_contract_constant(self, tmp_path):
        """Reached through file_ops (no new import edge); the Catalog side is
        pinned by test_mcp_manifest_pilot's exclude_patterns default."""
        from .. import file_ops
        excluded = file_ops._fileops.DEFAULT_EXCLUDED_DIRS
        assert ".venv" in excluded
        for name in excluded:
            (tmp_path / name).mkdir()
            (tmp_path / name / "x.py").write_text("x")
        r = FileOperations().directory_tree(_rp(tmp_path, "."))
        assert r["tree"] == []

    def test_search_skips_venv(self, tmp_path):
        r = FileOperations().search_content(_rp(self._workspace(tmp_path), "."), "needle")
        assert [m["path"] for m in r["matches"]] == ["app.py"]

    def test_tree_skips_venv(self, tmp_path):
        r = FileOperations().directory_tree(_rp(self._workspace(tmp_path), "."))
        assert [n["name"] for n in r["tree"]] == ["app.py"]

    def test_find_skips_venv(self, tmp_path):
        r = FileOperations().find(_rp(self._workspace(tmp_path), "."), pattern="*.py",
                                  type_filter="any", max_results=20)
        assert r["matches"] == ["app.py"]

    def test_explicit_tree_exclusions_replace_the_default(self, tmp_path):
        r = FileOperations().directory_tree(
            _rp(self._workspace(tmp_path), "."), exclude_patterns=[],
        )
        assert ".venv" in [n["name"] for n in r["tree"]]

    def test_a_venv_does_not_consume_the_entry_cap(self, tmp_path):
        """The AP-X-2 O-2 shape: exactly max_entries eligible entries plus a
        `.venv` -- the cap is met, nothing eligible was withheld, no event."""
        for i in range(5):
            (tmp_path / f"f{i}.txt").write_text("x")
        (tmp_path / ".venv").mkdir()
        (tmp_path / ".venv" / "pyvenv.cfg").write_text("x")
        r = FileOperations().directory_tree(_rp(tmp_path, "."), max_entries=5)
        assert r["entry_count"] == 5
        assert "reduction" not in r


class TestCalculateFileHash:

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def test_hash_known_content(self):
        target = self.workspace / "hello.txt"
        target.write_text("hello", encoding="utf-8")
        # SHA256(b"hello") = 2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824
        # Bare hex since BL-084 AP-1 M0: the "sha256:" prefix was the second
        # spelling of a hash load_snapshot already emitted bare, and a shared
        # drift check cannot take two spellings of its operand.
        result = FileOperations.calculate_file_hash(target)
        assert result == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"

    def test_hash_empty_file(self):
        target = self.workspace / "empty.txt"
        target.write_bytes(b"")
        # SHA256(b"") = e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
        result = FileOperations.calculate_file_hash(target)
        assert result == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

    def test_hash_missing_file_raises(self):
        target = self.workspace / "nonexistent.txt"
        with pytest.raises(FileNotFoundError):
            FileOperations.calculate_file_hash(target)


class TestDeleteFile:

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations()

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def test_delete_existing_file_removes_target(self):
        target = self.workspace / "victim.txt"
        target.write_text("goodbye", encoding="utf-8")
        assert target.exists()

        result = self.file_ops.delete_file(_rp(self.workspace, "victim.txt"))

        assert not target.exists()
        assert result["path"] == "victim.txt"
        assert result["bytes_deleted"] == len(b"goodbye")

    def test_delete_returns_path_and_bytes_deleted_only(self):
        """Return dict contains exactly path and bytes_deleted (no abs_path)."""
        target = self.workspace / "small.txt"
        target.write_text("x", encoding="utf-8")

        result = self.file_ops.delete_file(_rp(self.workspace, "small.txt"))

        assert set(result.keys()) == {"path", "bytes_deleted"}

    def test_delete_missing_file_raises_and_no_side_effect(self):
        """Missing-file raise has no side effect: sibling files stay untouched."""
        (self.workspace / "sibling.txt").write_text("untouched", encoding="utf-8")
        with pytest.raises(FileNotFoundError):
            self.file_ops.delete_file(_rp(self.workspace, "nonexistent.txt"))
        assert (self.workspace / "sibling.txt").exists()

    def test_delete_directory_raises(self):
        """Directory path raises IsADirectoryError, directory is preserved."""
        target_dir = self.workspace / "mydir"
        target_dir.mkdir()
        (target_dir / "keep.txt").write_text("keep", encoding="utf-8")

        with pytest.raises(IsADirectoryError):
            self.file_ops.delete_file(_rp(self.workspace, "mydir"))

        assert target_dir.is_dir()
        assert (target_dir / "keep.txt").exists()

    def test_delete_empty_file(self):
        target = self.workspace / "empty.txt"
        target.write_bytes(b"")

        result = self.file_ops.delete_file(_rp(self.workspace, "empty.txt"))

        assert not target.exists()
        assert result["bytes_deleted"] == 0


class TestEditFilePurity:
    """Regression guard: edit_file must NOT mutate disk.

    The router calls edit_file before branching auto-approve vs pending.
    If edit_file ever writes the target, a pending edit would silently
    materialize before approval. This test pins the in-memory semantics.
    """

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.file_ops = FileOperations()

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def test_edit_file_does_not_mutate_disk(self):
        from Gepetto.EC.file_service.file_ops import EditOperation

        target = self.workspace / "sample.txt"
        original_content = "hello world"
        target.write_text(original_content, encoding="utf-8")
        original_mtime = target.stat().st_mtime_ns

        result = self.file_ops.edit_file(
            _rp(self.workspace, "sample.txt"),
            [EditOperation("world", "there")],
        )

        # Result reflects the post-edit content.
        assert result["content_after"] == "hello there"
        # Disk is untouched.
        on_disk = target.read_text(encoding="utf-8")
        assert on_disk == original_content
        # mtime unchanged (no write occurred).
        assert target.stat().st_mtime_ns == original_mtime

    def test_edit_file_absent_target_raises_not_found(self):
        """Retry-harmlessness: after a target_gone failure, a worker
        retry re-enters materialization here; an absent target raises
        FileNotFoundError (no content_after, no write), which the router maps
        to file_not_found/denied. A retry can therefore never recreate."""
        from Gepetto.EC.file_service.file_ops import EditOperation

        with pytest.raises(FileNotFoundError):
            self.file_ops.edit_file(
                _rp(self.workspace, "gone.txt"),
                [EditOperation("a", "b")],
            )


class TestReductionEvents:
    """BL-128 AP-2: every producer records `reduction.events` at its cut site,
    only when information was provably omitted (D8), and an unreduced result
    carries no `reduction` key at all. Domain counts are asserted beside the
    events only where a D8/D10 fix changed them; the legacy truncation flags
    were removed in AP-3."""

    def _events(self, body):
        if not isinstance(body, dict):
            body = body.to_dict()
        return body["reduction"]["events"]

    def _unreduced(self, body):
        if not isinstance(body, dict):
            body = body.to_dict()
        return "reduction" not in body

    # -- single-file reads -------------------------------------------------

    def test_unreduced_reads_carry_no_reduction_key(self, tmp_path):
        (tmp_path / "f.txt").write_text("a\nb\nc\n")
        ops, lim = FileOperations(), ClientLimits(max_lines=0, max_bytes=0)
        f = _rp(tmp_path, "f.txt")
        assert self._unreduced(ops.read_file(f, lim))
        assert self._unreduced(ops.read_preview(f, 10, lim))
        assert self._unreduced(ops.read_tail(f, 10, lim))
        assert self._unreduced(ops.read_range(f, 1, 3, lim))

    def test_read_file_byte_cut_is_a_byte_limit_event(self, tmp_path):
        (tmp_path / "f.txt").write_text("x" * 40)
        r = FileOperations().read_file(_rp(tmp_path, "f.txt"),
                                       ClientLimits(max_lines=0, max_bytes=10))
        assert self._events(r) == [{
            "stage": "tool", "reason": "byte_limit", "unit": "bytes",
            "limit": 10, "delivered": 10, "available": 40,
        }]

    def test_preview_events_follow_the_order_of_the_cuts(self, tmp_path):
        """Line window first, then the byte cap on what the window kept."""
        (tmp_path / "f.txt").write_text("".join(f"line {i:03d}\n" for i in range(50)))
        r = FileOperations().read_preview(_rp(tmp_path, "f.txt"), 10,
                                          ClientLimits(max_lines=0, max_bytes=20))
        assert self._events(r) == [
            {"stage": "tool", "reason": "line_window", "unit": "lines",
             "limit": 10, "delivered": 10, "available": 50},
            {"stage": "tool", "reason": "byte_limit", "unit": "bytes",
             "limit": 20, "delivered": 20, "available": 90},
        ]

    def test_tail_line_window(self, tmp_path):
        (tmp_path / "f.txt").write_text("".join(f"{i}\n" for i in range(30)))
        r = FileOperations().read_tail(_rp(tmp_path, "f.txt"), 5,
                                       ClientLimits(max_lines=0, max_bytes=0))
        assert self._events(r) == [{
            "stage": "tool", "reason": "line_window", "unit": "lines",
            "limit": 5, "delivered": 5, "available": 30,
        }]

    def test_range_withheld_by_max_lines_is_a_line_window(self, tmp_path):
        (tmp_path / "f.txt").write_text("".join(f"{i}\n" for i in range(20)))
        r = FileOperations().read_range(_rp(tmp_path, "f.txt"), 3, 12,
                                        ClientLimits(max_lines=4, max_bytes=0))
        assert self._events(r) == [{
            "stage": "tool", "reason": "line_window", "unit": "lines",
            "limit": 4, "delivered": 4, "available": 10,
        }]

    def test_range_past_eof_is_not_a_reduction(self, tmp_path):
        """D10: every existing line of the range was returned -- the lines
        beyond EOF never existed, so nothing was lost."""
        (tmp_path / "f.txt").write_text("a\nb\nc\n")
        r = FileOperations().read_range(_rp(tmp_path, "f.txt"), 2, 50,
                                        ClientLimits(max_lines=0, max_bytes=0))
        assert r.lines_returned == 2
        assert r.total_lines == 3
        assert self._unreduced(r)

    def test_range_starting_past_eof_is_not_a_reduction(self, tmp_path):
        (tmp_path / "f.txt").write_text("a\nb\nc\n")
        r = FileOperations().read_range(_rp(tmp_path, "f.txt"), 9, 20,
                                        ClientLimits(max_lines=5, max_bytes=0))
        assert r.lines_returned == 0
        assert r.total_lines == 3
        assert self._unreduced(r)

    # -- list ----------------------------------------------------------------

    def test_list_entry_limit_when_the_total_exceeds_the_cap(self, tmp_path):
        for i in range(5):
            (tmp_path / f"f{i}.txt").write_text("x")
        r = FileOperations().list_directory(_rp(tmp_path, "."),
                                            ClientLimits(max_lines=3, max_bytes=0))
        assert self._events(r) == [{
            "stage": "tool", "reason": "entry_limit", "unit": "entries",
            "limit": 3, "delivered": 3, "available": 5,
        }]

    def test_list_exactly_at_the_cap_is_not_reduced(self, tmp_path):
        for i in range(3):
            (tmp_path / f"f{i}.txt").write_text("x")
        r = FileOperations().list_directory(_rp(tmp_path, "."),
                                            ClientLimits(max_lines=3, max_bytes=0))
        assert self._unreduced(r)

    # -- search --------------------------------------------------------------

    def test_search_result_limit_needs_the_n_plus_one_match(self, tmp_path):
        (tmp_path / "hits.txt").write_text("needle\n" * 4)
        ops = FileOperations()
        cut = ops.search_content(_rp(tmp_path, "."), "needle", max_results=3)
        assert self._events(cut) == [{
            "stage": "tool", "reason": "result_limit", "unit": "matches",
            "limit": 3, "delivered": 3,
        }]
        exact = ops.search_content(_rp(tmp_path, "."), "needle", max_results=4)
        assert self._unreduced(exact)

    # -- tree ----------------------------------------------------------------

    def test_tree_entry_limit_when_another_eligible_entry_exists(self, tmp_path):
        for name in ("a.txt", "b.txt", "c.txt"):
            (tmp_path / name).write_text("x")
        t = FileOperations().directory_tree(_rp(tmp_path, "."), max_depth=3,
                                            max_entries=2)
        assert self._events(t) == [{
            "stage": "tool", "reason": "entry_limit", "unit": "entries",
            "limit": 2, "delivered": 2,
        }]

    def test_tree_an_excluded_next_entry_is_not_a_cut(self, tmp_path):
        """D8: the cap is reached, but the only entry left is an excluded
        directory -- nothing eligible was withheld (was: truncated True)."""
        (tmp_path / "a.txt").write_text("x")
        (tmp_path / "b.txt").write_text("x")
        (tmp_path / "node_modules").mkdir()
        (tmp_path / "node_modules" / "dep.js").write_text("x")
        t = FileOperations().directory_tree(_rp(tmp_path, "."), max_depth=3,
                                            max_entries=2)
        assert t["entry_count"] == 2
        assert self._unreduced(t)

    def test_tree_depth_limit_with_an_eligible_child(self, tmp_path):
        (tmp_path / "a_dir").mkdir()
        (tmp_path / "a_dir" / "deep.txt").write_text("x")
        t = FileOperations().directory_tree(_rp(tmp_path, "."), max_depth=0,
                                            max_entries=1000)
        assert "children" not in t["tree"][0]
        assert self._events(t) == [{
            "stage": "tool", "reason": "depth_limit", "unit": "depth",
            "limit": 0,
        }]

    def test_tree_depth_boundary_holding_only_excluded_dirs_is_not_a_cut(
            self, tmp_path):
        (tmp_path / "empty_dir").mkdir()
        (tmp_path / "vcs_dir").mkdir()
        (tmp_path / "vcs_dir" / ".git").mkdir()
        t = FileOperations().directory_tree(_rp(tmp_path, "."), max_depth=0,
                                            max_entries=1000)
        assert self._unreduced(t)

    def test_tree_unreadable_boundary_is_no_depth_event(self, tmp_path,
                                                        monkeypatch):
        """Indeterminate is not reclassified as empty -- and not as a cut."""
        blocked = tmp_path / "locked"
        blocked.mkdir()
        (blocked / "secret.txt").write_text("x")
        real_scandir = os.scandir

        def guarded(path="."):
            if Path(path) == blocked:
                raise PermissionError(f"denied: {path}")
            return real_scandir(path)

        monkeypatch.setattr(os, "scandir", guarded)
        t = FileOperations().directory_tree(_rp(tmp_path, "."), max_depth=0,
                                            max_entries=1000)
        assert [n["name"] for n in t["tree"]] == ["locked"]
        assert self._unreduced(t)

    def test_tree_events_are_listed_in_occurrence_order(self, tmp_path):
        """The depth probe fires on a level-0 boundary before the cap is met
        further along the same level."""
        (tmp_path / "a_dir").mkdir()
        (tmp_path / "a_dir" / "deep.txt").write_text("x")
        for name in ("b.txt", "c.txt"):
            (tmp_path / name).write_text("x")
        t = FileOperations().directory_tree(_rp(tmp_path, "."), max_depth=0,
                                            max_entries=2)
        assert [e["reason"] for e in self._events(t)] == [
            "depth_limit", "entry_limit",
        ]

    # -- find ----------------------------------------------------------------

    def test_find_exactly_max_results_is_not_a_cut(self, tmp_path):
        """D8 N+1 (was: truncated at exactly N)."""
        for name in ("a.py", "b.py"):
            (tmp_path / name).write_text("x")
        r = FileOperations().find(_rp(tmp_path, "."), pattern="*.py",
                                  type_filter="any", max_results=2)
        assert r["matches"] == ["a.py", "b.py"]
        assert self._unreduced(r)

    def test_find_result_limit_with_an_n_plus_one_match(self, tmp_path):
        for name in ("a.py", "b.py", "c.py"):
            (tmp_path / name).write_text("x")
        r = FileOperations().find(_rp(tmp_path, "."), pattern="*.py",
                                  type_filter="any", max_results=2)
        assert r["matches"] == ["a.py", "b.py"]
        assert self._events(r) == [{
            "stage": "tool", "reason": "result_limit", "unit": "matches",
            "limit": 2, "delivered": 2,
        }]

    def test_find_scan_ceiling_before_exhaustion(self, tmp_path, monkeypatch):
        for name in ("a.txt", "b.txt", "c.txt"):
            (tmp_path / name).write_text("x")
        monkeypatch.setattr(bounds, "MAX_SCANNED_ENTRIES", 2)
        r = FileOperations().find(_rp(tmp_path, "."), pattern="*",
                                  type_filter="any", max_results=100)
        assert self._events(r) == [{
            "stage": "tool", "reason": "scan_ceiling", "unit": "entries",
            "limit": 2, "delivered": 2,
        }]

    def test_find_scan_ceiling_with_only_excluded_dirs_left_is_not_a_cut(
            self, tmp_path, monkeypatch):
        (tmp_path / "a.txt").write_text("x")
        (tmp_path / "b.txt").write_text("x")
        (tmp_path / "venv").mkdir()
        (tmp_path / "venv" / "lib.py").write_text("x")
        monkeypatch.setattr(bounds, "MAX_SCANNED_ENTRIES", 2)
        r = FileOperations().find(_rp(tmp_path, "."), pattern="*",
                                  type_filter="any", max_results=100)
        assert self._unreduced(r)

    def test_find_empty_boundary_dir_is_not_a_depth_cut(self, tmp_path,
                                                        monkeypatch):
        """D8/D9 (was: any directory at the limit marked max_depth)."""
        (tmp_path / "empty_dir").mkdir()
        (tmp_path / "a.py").write_text("x")
        monkeypatch.setattr(bounds, "MAX_DEPTH", (0, 0))
        r = FileOperations().find(_rp(tmp_path, "."), pattern="*.py",
                                  type_filter="any", max_results=100)
        assert self._unreduced(r)

    def test_find_boundary_holding_only_a_symlink_is_not_a_depth_cut(
            self, tmp_path, monkeypatch):
        """find never follows a symlink, so it could never have returned one:
        a boundary dir holding only a link withholds nothing."""
        (tmp_path / "sub").mkdir()
        target = tmp_path / "target.py"
        target.write_text("x")
        try:
            (tmp_path / "sub" / "link.py").symlink_to(target)
        except (OSError, NotImplementedError):
            pytest.skip("symlink creation not permitted on this host")
        monkeypatch.setattr(bounds, "MAX_DEPTH", (0, 0))
        r = FileOperations().find(_rp(tmp_path, "."), pattern="*.py",
                                  type_filter="any", max_results=100)
        assert self._unreduced(r)

    def test_find_probe_ignores_a_link_child_deterministically(
            self, tmp_path, monkeypatch):
        """Same rule without needing symlink privilege: the probe is handed a
        child that is a link (neither a real file nor a real directory)."""
        sub = tmp_path / "sub"
        sub.mkdir()

        class _Link:
            name = "link.py"

            def is_dir(self, follow_symlinks=True):
                return follow_symlinks      # a link to a directory

            def is_file(self, follow_symlinks=True):
                return False

        class _Listing:
            def __enter__(self):
                return iter([_Link()])

            def __exit__(self, *exc):
                return False

        real_scandir = os.scandir

        def fake(path="."):
            if Path(path) == sub:
                return _Listing()
            return real_scandir(path)

        monkeypatch.setattr(os, "scandir", fake)
        monkeypatch.setattr(bounds, "MAX_DEPTH", (0, 0))
        r = FileOperations().find(_rp(tmp_path, "."), pattern="*",
                                  type_filter="any", max_results=100)
        assert r["matches"] == ["sub"]
        assert self._unreduced(r)
        # directory_tree records any entry, so the same child IS a depth cut.
        t = FileOperations().directory_tree(_rp(tmp_path, "."), max_depth=0)
        assert [e["reason"] for e in self._events(t)] == ["depth_limit"]

    def test_find_depth_limit_with_an_eligible_child(self, tmp_path,
                                                     monkeypatch):
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "b.py").write_text("x")
        monkeypatch.setattr(bounds, "MAX_DEPTH", (0, 0))
        r = FileOperations().find(_rp(tmp_path, "."), pattern="*.py",
                                  type_filter="any", max_results=100)
        assert self._events(r) == [{
            "stage": "tool", "reason": "depth_limit", "unit": "depth",
            "limit": 0,
        }]

    def test_unreduced_collections_carry_no_reduction_key(self, tmp_path):
        (tmp_path / "a.py").write_text("needle\n")
        ops = FileOperations()
        root = _rp(tmp_path, ".")
        assert self._unreduced(ops.list_directory(
            root, ClientLimits(max_lines=0, max_bytes=0)))
        assert self._unreduced(ops.search_content(root, "needle", max_results=5))
        assert self._unreduced(ops.directory_tree(root, max_depth=3))
        assert self._unreduced(ops.find(root, pattern="*.py", type_filter="any",
                                        max_results=5))


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
