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
        assert result.truncated is True
        assert "Line 1" in result.content
        assert "Line 3" in result.content
        assert "Line 4" not in result.content
    
    def test_read_preview_with_line_limit(self):
        limits = ClientLimits(max_lines=2, max_bytes=0)
        result = self.file_ops.read_preview(_rp(self.workspace, "test.txt"), lines=10, limits=limits)

        assert result.lines_returned == 2
        assert result.truncated is True
        assert "Line 1" in result.content
        assert "Line 2" in result.content
        assert "Line 3" not in result.content
    
    def test_read_preview_with_byte_limit(self):
        limits = ClientLimits(max_lines=100, max_bytes=20)
        result = self.file_ops.read_preview(_rp(self.workspace, "test.txt"), lines=10, limits=limits)

        assert len(result.content.encode('utf-8')) <= 20
        assert result.truncated is True
    
    def test_read_file_no_limit(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_file(_rp(self.workspace, "test.txt"), limits=limits)

        assert result.lines_returned == 5
        assert result.total_lines == 5
        assert result.truncated is False
        assert "Line 1" in result.content
        assert "Line 5" in result.content

    def test_read_file_ignores_max_lines(self):
        """read_file returns all lines even when max_lines is set"""
        limits = ClientLimits(max_lines=2, max_bytes=0)
        result = self.file_ops.read_file(_rp(self.workspace, "test.txt"), limits=limits)

        assert result.lines_returned == 5
        assert result.truncated is False
        assert "Line 5" in result.content

    def test_read_file_with_byte_limit(self):
        """read_file enforces max_bytes as the hard cap"""
        limits = ClientLimits(max_lines=0, max_bytes=20)
        result = self.file_ops.read_file(_rp(self.workspace, "test.txt"), limits=limits)

        assert len(result.content.encode('utf-8')) <= 20
        assert result.truncated is True

    def test_read_tail_no_limit(self):
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_tail(_rp(self.workspace, "test.txt"), lines=2, limits=limits)
        
        assert result.lines_returned == 2
        assert result.total_lines == 5
        assert result.truncated is True
        assert "Line 4" in result.content
        assert "Line 5" in result.content
        assert "Line 1" not in result.content
    
    def test_read_tail_with_line_limit(self):
        limits = ClientLimits(max_lines=1, max_bytes=0)
        result = self.file_ops.read_tail(_rp(self.workspace, "test.txt"), lines=10, limits=limits)

        assert result.lines_returned == 1
        assert result.truncated is True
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
        assert result.truncated is True
    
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
    
    def test_truncation_marker(self):
        limits = ClientLimits(max_lines=2, max_bytes=0)
        result = self.file_ops.read_preview(_rp(self.workspace, "large.txt"), lines=10, limits=limits)
        
        assert result.truncated is True
        assert result.truncation_marker is not None
        assert "more lines" in result.truncation_marker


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

        assert result.truncated is True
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

        assert result.truncated is True
        assert len(result.content.encode('utf-8')) <= 20

    def test_read_file_zero_bytes_under_ceiling_not_truncated(self):
        """With the real 32 MiB ceiling, a small file read with max_bytes==0
        is NOT byte-truncated (existing behaviour preserved)."""
        limits = ClientLimits(max_lines=0, max_bytes=0)
        result = self.file_ops.read_file(_rp(self.workspace, "test.txt"), limits=limits)

        assert result.truncated is False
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
        assert r["truncated"] is False
        assert r["truncated_reason"] is None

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
        assert r["truncated"] is True
        assert r["truncated_reason"] == "max_results"

    def test_scan_ceiling_hard_break(self, monkeypatch):
        """The scan ceiling fires INSIDE the walk (per entry), hard-breaking
        before the whole tree is read."""
        monkeypatch.setattr(bounds, "MAX_SCANNED_ENTRIES", 2)
        r = self.file_ops.find(_rp(self.workspace, "."), pattern="*.py",
                               type_filter="any", max_results=100)
        assert r["scanned_entries"] == 2
        assert r["truncated"] is True
        assert r["truncated_reason"] == "scan_ceiling"

    def test_max_depth_root_only(self, monkeypatch):
        """max_depth=0 => root entries only; the un-entered real subdirs mark
        the result depth-truncated."""
        monkeypatch.setattr(bounds, "MAX_DEPTH", (0, 0))
        r = self.file_ops.find(_rp(self.workspace, "."), pattern="*.py",
                               type_filter="any", max_results=100)
        assert r["matches"] == ["a.py"]  # sub/sub2 not descended
        assert r["scanned_entries"] == 4  # a.py, b.txt, sub, sub2
        assert r["truncated"] is True
        assert r["truncated_reason"] == "max_depth"

    def test_truncated_reason_priority_depth_over_results(self, monkeypatch):
        """When both max_depth and max_results trip in one walk, the single
        truncated_reason is max_depth (priority max_depth > max_results)."""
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
        assert r["truncated"] is True
        assert r["truncated_reason"] == "max_depth"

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
        assert r["truncated"] is True
        assert r["truncated_reason"] == "scan_ceiling"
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
        assert r["truncated"] is True
        assert r["truncated_reason"] == "max_results"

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
        assert r["truncated"] is False
        assert r["truncated_reason"] is None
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
        assert t["truncated"] is True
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

        assert set(t) == {"path", "tree", "entry_count", "truncated",
                          "max_depth", "max_entries"}
        assert t["entry_count"] == 5
        assert t["truncated"] is False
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
        assert r["truncated"] is False

    def test_truncation_semantics_unchanged_under_the_fold(self):
        """max_results still caps and still reports its reason -- the fold
        changed which entries match, not how the walk is bounded."""
        r = self._find("*.md", max_results=2)
        assert len(r["matches"]) == 2
        assert r["match_count"] == 2
        assert r["truncated"] is True
        assert r["truncated_reason"] == "max_results"


class TestSearchContentEnrichment:
    """access_search_content count enrichment: has_more via N+1,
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

    def test_has_more_true_on_truncation(self):
        r = self._search(max_results=3)
        assert r["match_count"] == 3           # unchanged contract
        assert len(r["matches"]) == 3
        assert r["has_more"] is True
        assert r["truncated"] is True
        # Cost-aware: exact total not paid on truncation.
        assert r["total_matches"] is None
        assert r["total_matches_known"] is False

    def test_exhausted_total_known_for_free(self):
        r = self._search(max_results=10)
        assert r["match_count"] == 5
        assert r["has_more"] is False
        assert r["truncated"] is False
        assert r["total_matches"] == 5
        assert r["total_matches_known"] is True

    def test_exactly_max_results_is_not_truncated(self):
        """N+1 precision: exactly max_results matches (with trailing
        non-matching lines) -> has_more False. The old cap-stop flag would have
        blindly reported truncated True here."""
        r = self._search(max_results=5)
        assert r["match_count"] == 5
        assert r["has_more"] is False
        assert r["truncated"] is False
        assert r["total_matches"] == 5
        assert r["total_matches_known"] is True

    def test_no_match_is_known_zero(self):
        r = self.file_ops.search_content(
            _rp(self.workspace, "."), "NOPE_xyz", max_results=20,
        )
        assert r["match_count"] == 0
        assert r["has_more"] is False
        assert r["total_matches"] == 0
        assert r["total_matches_known"] is True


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


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
