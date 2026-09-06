# ---
# Header_Standard: "V1.4"
# Title: "Gate Cost Timing Store Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityGateTiming.Tests"
# FilePath: "Gepetto/E3/quality/tests/test_gate_timing.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Rolling window of exactly three, delta against the most recent, basis change, comparability refusal, node-to-family fold, corruption rebuild, WAL concurrency, and the guarantee that no store failure can reach a gate."
# DocID: "bl138-quality-gate-timing-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityGateTiming"]
# DependsOn: ["pip:pytest"]
# ---

"""Proofs for the gate cost store, none of which needs a gate to run."""

from __future__ import annotations

import json
import sqlite3
import threading

import pytest

from Gepetto.E3.quality.gate_timing import (
    BASIS_CHANGED,
    MEASURED,
    NO_BASELINE,
    SCHEMA_ID,
    WINDOW,
    BatchTiming,
    _cli,
    basis_fingerprint,
    close_run,
    connect,
    fold_durations,
    read_report,
    record_batch,
    record_batch_unguarded,
    render,
    store_path,
    store_root,
)

DIGEST = "d" * 64


@pytest.fixture
def db(tmp_path):
    return tmp_path / "gate-timing.sqlite3"


def timing(
    wall: float,
    *,
    basis: str = "basis-a",
    workers: int = 12,
    serialized: bool = False,
    families: dict | None = None,
    members: dict | None = None,
    member_count: int = 1,
    provider: str = "pytest",
    gate: str = "T2",
    run_id: str | None = None,
) -> BatchTiming:
    return BatchTiming(
        run_id=run_id or f"run:{wall}",
        gate=gate,
        lane_id="1",
        privilege="standard",
        serialized=serialized,
        batch_id="batch:387facaf4f7c9fb5b6b1",
        provider=provider,
        basis=basis,
        plan_digest=DIGEST,
        catalog_digest=DIGEST,
        invocation_identity=DIGEST,
        receipt_digest=DIGEST,
        outcome="PASS",
        wall_seconds=wall,
        workers=workers,
        member_count=member_count,
        node_seconds=wall,
        node_count=3,
        families=families if families is not None else {"dev.gate_evidence_verified": (wall, 3)},
        members=members if members is not None else {
            ("dev.gate_evidence_verified", "pytest:a.py"): (wall, 3),
        },
    )


def walls(path, basis: str = "basis-a") -> list[float]:
    connection = connect(path)
    try:
        return [
            row[0] for row in connection.execute(
                "SELECT wall_seconds FROM batch_run WHERE basis=? ORDER BY batch_run_id",
                (basis,),
            )
        ]
    finally:
        connection.close()


def counts(path) -> dict[str, int]:
    connection = connect(path)
    try:
        return {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("run", "batch_run", "family_seconds", "member_seconds")
        }
    finally:
        connection.close()


class TestLocation:
    """Asserted against the REAL temp root.

    `conftest.isolated_temp_root` redirects `tempfile.gettempdir()` per test so
    the machine-global node trace cannot be shared between xdist workers. These
    two cases are the ones whose subject IS the absolute location, so they take
    `real_temp_root` -- which opts them out of that redirect. Without it they
    would assert that a `tmp_path` is outside the worktree, which proves only
    that the fixture ran.
    """

    def test_the_store_is_outside_any_worktree(self, real_temp_root):
        """MUST: the file may not live in a lane root.

        `collect_development_changeset` hashes untracked non-ignored files and
        `execute_plan_batch` probes the source identity before AND after the
        provider runs, so a database inside `D:\\Gepetto_Os` would change that
        identity mid-run and turn every gate into an EXECUTION_ERROR. Asserted
        against this repo's own root, which is the worktree that would break.
        """
        repo_root = __import__("pathlib").Path(__file__).resolve().parents[4]
        assert (repo_root / "pyproject.toml").is_file() and (repo_root / "Gepetto").is_dir(), repo_root
        assert repo_root not in store_path().parents, store_path()

    def test_the_root_is_the_sibling_of_the_t3_archive_root(self, real_temp_root):
        """One temp convention, no new configuration surface.

        `integration.py` derives its T3 archive root as
        `<gettempdir()>/gepetto-t3`; this is that root's sibling, by the same
        construction, so there is nothing new to configure or to clean up.
        """
        from pathlib import Path

        assert store_root().parent == Path(real_temp_root)
        assert store_root().name == "gepetto-gate-timing"
        assert store_path().parent == store_root()


class TestWindow:
    def test_the_window_is_exactly_three_and_the_oldest_is_evicted(self, db):
        for wall in (1.0, 2.0, 3.0):
            record_batch_unguarded(timing(wall), path=db)
        assert walls(db) == [1.0, 2.0, 3.0]

        record_batch_unguarded(timing(4.0), path=db)
        assert walls(db) == [2.0, 3.0, 4.0], "the oldest must leave, and only the oldest"

        for wall in (5.0, 6.0, 7.0):
            record_batch_unguarded(timing(wall), path=db)
        assert walls(db) == [5.0, 6.0, 7.0]
        assert len(walls(db)) == WINDOW

    def test_eviction_takes_the_dependent_rows_and_the_orphan_run_with_it(self, db):
        for wall in range(1, 11):
            record_batch_unguarded(timing(float(wall)), path=db)
        # One family row and one member row per surviving batch, and no run
        # left behind pointing at nothing.
        assert counts(db) == {
            "run": WINDOW, "batch_run": WINDOW,
            "family_seconds": WINDOW, "member_seconds": WINDOW,
        }

    def test_the_report_describes_the_window_as_it_stood_before_this_run(self, db):
        """A run is compared against the window it is joining, never against one
        it has already entered -- otherwise the newest entry is its own baseline."""
        record_batch_unguarded(timing(10.0), path=db)
        report = record_batch_unguarded(timing(12.0), path=db)
        assert report.trend == (10.0,)
        assert report.previous_seconds == 10.0

    def test_trend_is_oldest_first_and_at_most_three(self, db):
        for wall in (1.0, 2.0, 3.0, 4.0):
            report = record_batch_unguarded(timing(wall), path=db)
        assert report.trend == (1.0, 2.0, 3.0)


class TestDelta:
    def test_no_stored_run_is_no_baseline(self, db):
        report = record_batch_unguarded(timing(10.0), path=db)
        assert report.status == NO_BASELINE
        assert (report.delta, report.previous_seconds, report.trend) == (None, None, ())
        assert NO_BASELINE in render(report)

    def test_delta_is_seconds_and_percent_against_the_most_recent(self, db):
        record_batch_unguarded(timing(100.0), path=db)
        record_batch_unguarded(timing(200.0), path=db)
        report = record_batch_unguarded(timing(250.0), path=db)
        assert report.status == MEASURED
        assert report.previous_seconds == 200.0, "the MOST RECENT, not the oldest or a mean"
        assert report.delta.seconds == 50.0
        assert report.delta.percent == 25.0

    def test_a_faster_run_reports_a_negative_delta(self, db):
        record_batch_unguarded(timing(444.98), path=db)
        report = record_batch_unguarded(timing(336.57), path=db)
        assert report.delta.seconds == pytest.approx(-108.41)
        assert report.delta.percent == pytest.approx(-24.36, abs=0.01)

    def test_family_deltas_are_reported_against_the_same_previous_run(self, db):
        record_batch_unguarded(
            timing(100.0, families={"dev.a": (60.0, 3), "dev.b": (40.0, 2)}), path=db,
        )
        report = record_batch_unguarded(
            timing(130.0, families={"dev.a": (90.0, 3), "dev.b": (40.0, 2)}), path=db,
        )
        by_id = {item.family_id: item for item in report.families}
        assert by_id["dev.a"].delta.seconds == 30.0
        assert by_id["dev.a"].delta.percent == 50.0
        assert by_id["dev.b"].delta.seconds == 0.0
        # Slowest first, so the operator reads the cost driver on line one.
        assert [item.family_id for item in report.families] == ["dev.a", "dev.b"]

    def test_a_family_absent_from_the_previous_run_has_no_delta(self, db):
        record_batch_unguarded(timing(100.0, families={"dev.a": (100.0, 3)}), path=db)
        report = record_batch_unguarded(
            timing(130.0, families={"dev.a": (100.0, 3), "dev.new": (30.0, 1)}), path=db,
        )
        by_id = {item.family_id: item for item in report.families}
        assert by_id["dev.new"].previous_seconds is None
        assert by_id["dev.new"].delta is None


class TestBasis:
    def test_a_changed_member_set_changes_the_fingerprint(self):
        one = basis_fingerprint(provider="pytest", members=[("f", "pytest:a.py")])
        two = basis_fingerprint(
            provider="pytest", members=[("f", "pytest:a.py"), ("f", "pytest:b.py")],
        )
        assert one != two
        # Order is not part of the identity; the member SET is.
        assert one == basis_fingerprint(provider="pytest", members=[("f", "pytest:a.py")])
        assert two == basis_fingerprint(
            provider="pytest", members=[("f", "pytest:b.py"), ("f", "pytest:a.py")],
        )

    def test_batch_form_is_part_of_the_fingerprint(self):
        base = dict(provider="full_pytest", members=[("f", "pytest:a.py")])
        assert basis_fingerprint(**base, scope=("Gepetto",)) != basis_fingerprint(**base)
        assert (
            basis_fingerprint(**base, deselected=("live",))
            != basis_fingerprint(**base, deselected=("live", "process"))
        )

    def test_a_new_basis_on_a_known_lineage_reports_basis_changed(self, db):
        for wall in (1.0, 2.0, 3.0):
            record_batch_unguarded(timing(wall, member_count=64), path=db)
        report = record_batch_unguarded(
            timing(9.0, basis="basis-b", member_count=66), path=db,
        )
        assert report.status == BASIS_CHANGED
        assert report.reason == "members 64 -> 66"
        assert (report.delta, report.trend) == (None, ())
        assert "window reset" in render(report)

    def test_the_fresh_window_starts_from_the_new_basis_alone(self, db):
        for wall in (1.0, 2.0, 3.0):
            record_batch_unguarded(timing(wall, basis="basis-a"), path=db)
        record_batch_unguarded(timing(9.0, basis="basis-b"), path=db)
        report = record_batch_unguarded(timing(10.0, basis="basis-b"), path=db)
        assert report.status == MEASURED
        assert report.trend == (9.0,), "the old basis must not leak into the new window"
        assert walls(db, "basis-a") == [1.0, 2.0, 3.0], "and the old window is left alone"

    def test_an_unknown_lineage_is_no_baseline_not_basis_changed(self, db):
        record_batch_unguarded(timing(1.0, provider="pytest"), path=db)
        report = record_batch_unguarded(
            timing(2.0, basis="other", provider="full_pytest"), path=db,
        )
        assert report.status == NO_BASELINE, "a different provider is not a changed basis"


class TestComparability:
    """The basis fixes WHAT ran; these fix HOW. AP-5 found a 4.5x that was
    entirely a serial/parallel difference, and printing it as a delta would
    report the launcher as a code regression."""

    def test_a_different_worker_count_suppresses_the_delta(self, db):
        record_batch_unguarded(timing(72.0, workers=12), path=db)
        report = record_batch_unguarded(timing(320.0, workers=1), path=db)
        assert report.status == MEASURED
        assert report.comparable is False
        assert report.delta is None
        assert report.reason == "workers 12 -> 1"
        assert "not comparable" in render(report)
        # The trend is still shown: the numbers are real, only the delta is not.
        assert report.trend == (72.0,)

    def test_a_different_serialization_suppresses_the_delta(self, db):
        record_batch_unguarded(timing(72.0, serialized=False), path=db)
        report = record_batch_unguarded(
            timing(320.0, serialized=True, workers=0), path=db,
        )
        assert report.comparable is False
        assert report.delta is None
        assert "serialized" in report.reason

    def test_an_identical_shape_stays_comparable(self, db):
        record_batch_unguarded(timing(72.0, workers=12), path=db)
        report = record_batch_unguarded(timing(90.0, workers=12), path=db)
        assert (report.comparable, report.reason) == (True, "")
        assert report.delta.seconds == 18.0


class TestFold:
    def test_a_node_matching_two_members_is_attributed_to_both_and_counted_once(self):
        durations = {
            "t/test_lane_exec.py::TestGateDeclaration::test_a": 4.0,
            "t/test_lane_exec.py::TestBasetempOwnership::test_b": 6.0,
        }
        families, members, node_seconds, node_count = fold_durations(
            [
                ("dev.gate_declaration", "pytest:t/test_lane_exec.py::TestGateDeclaration"),
                ("dev.basetemp", "pytest:t/test_lane_exec.py::TestBasetempOwnership"),
                # A file-level member of the same file legitimately covers both.
                ("dev.whole_file", "pytest:t/test_lane_exec.py"),
            ],
            durations,
        )
        assert members[("dev.gate_declaration", "pytest:t/test_lane_exec.py::TestGateDeclaration")] == (4.0, 1)
        assert members[("dev.whole_file", "pytest:t/test_lane_exec.py")] == (10.0, 2)
        assert families == {
            "dev.gate_declaration": (4.0, 1),
            "dev.basetemp": (6.0, 1),
            "dev.whole_file": (10.0, 2),
        }
        # The batch total counts each node ONCE, so the invariant holds and the
        # gap between the two IS the overlap.
        assert (node_seconds, node_count) == (10.0, 2)
        assert sum(seconds for seconds, _ in families.values()) >= node_seconds

    def test_a_non_pytest_member_is_skipped_rather_than_raising(self):
        families, members, node_seconds, node_count = fold_durations(
            [("shared.smoke", "powershell:tools/smoke.ps1")], {"a.py::test": 1.0},
        )
        assert (families, members) == ({}, {})
        assert (node_seconds, node_count) == (0.0, 0)

    def test_an_unmatched_node_contributes_to_no_family(self):
        families, _members, node_seconds, node_count = fold_durations(
            [("f", "pytest:a.py")], {"a.py::test": 2.0, "b.py::test": 5.0},
        )
        assert families == {"f": (2.0, 1)}
        assert (node_seconds, node_count) == (2.0, 1)

    def test_the_fold_result_stores_and_reads_back(self, db):
        families, members, node_seconds, node_count = fold_durations(
            [("f", "pytest:a.py")], {"a.py::test_x": 2.0, "a.py::test_y": 3.0},
        )
        record_batch_unguarded(
            timing(9.0, families=families, members=members), path=db,
        )
        report = record_batch_unguarded(
            timing(9.0, families=families, members=members), path=db,
        )
        assert [(item.family_id, item.seconds) for item in report.families] == [("f", 5.0)]
        assert (node_seconds, node_count) == (5.0, 2)


class TestCorruption:
    def test_an_unreadable_store_reports_no_baseline_and_is_rebuilt(self, db):
        record_batch_unguarded(timing(10.0), path=db)
        db.write_bytes(b"this is not a database, it is a sentence")

        report = read_report(timing(20.0), path=db)
        assert report.status == NO_BASELINE
        assert report.wall_seconds == 20.0

        # Rebuilt, and the damaged file is kept as the only evidence of what
        # damaged it rather than silently deleted.
        assert list(db.parent.glob(db.name + ".corrupt-*")), "corrupt store was not quarantined"
        assert connect(db).execute(
            "SELECT value FROM schema_meta WHERE key='schema'"
        ).fetchone()[0] == SCHEMA_ID
        assert record_batch_unguarded(timing(30.0), path=db).status == NO_BASELINE
        assert walls(db) == [30.0], "the rebuilt store starts empty and then records"

    def test_a_foreign_schema_is_quarantined_rather_than_written_into(self, db):
        connection = sqlite3.connect(db)
        connection.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute("INSERT INTO schema_meta VALUES('schema','something-else-v9')")
        connection.commit()
        connection.close()

        assert read_report(timing(5.0), path=db).status == NO_BASELINE
        assert list(db.parent.glob(db.name + ".corrupt-*"))
        assert connect(db).execute(
            "SELECT value FROM schema_meta WHERE key='schema'"
        ).fetchone()[0] == SCHEMA_ID

    def test_a_directory_in_the_files_place_is_quarantined_and_the_store_rebuilds(
        self, tmp_path,
    ):
        """Not a contrived case: `D:\\Temp` is swept by hand and by tooling, and
        anything may end up on that name. The open fails, the obstruction is
        renamed aside like any other unreadable store, and the retry succeeds --
        so this degrades to `no baseline` and a working store, not to a
        permanent outage."""
        blocked = tmp_path / "gate-timing.sqlite3"
        blocked.mkdir()
        report = record_batch_unguarded(timing(10.0), path=blocked)
        assert report.status == NO_BASELINE
        assert list(tmp_path.glob("gate-timing.sqlite3.corrupt-*"))
        assert blocked.is_file()
        assert walls(blocked) == [10.0]

    def test_a_store_that_cannot_be_opened_at_all_never_raises(self, tmp_path):
        # The parent is a FILE, so even the directory cannot be created and
        # there is nothing to quarantine. Unopenable, unfixable, and still not
        # allowed to reach the gate.
        (tmp_path / "not-a-directory").write_text("blocked", encoding="utf-8")
        blocked = tmp_path / "not-a-directory" / "gate-timing.sqlite3"
        report = record_batch(timing(10.0), path=blocked)
        assert report.status == NO_BASELINE
        assert report.reason == "store unavailable"
        assert report.wall_seconds == 10.0, "the measurement survives the store failing"
        assert read_report(timing(10.0), path=blocked).status == NO_BASELINE
        assert close_run("run:x", 1.0, path=blocked) is False

    def test_the_guarded_writer_swallows_what_the_unguarded_one_raises(self, tmp_path):
        """P8. A store defect may slow a gate down; it may never decide one.

        Both halves are asserted deliberately: the unguarded path must really
        fail, or the guarded path would be proving nothing.
        """
        (tmp_path / "not-a-directory").write_text("blocked", encoding="utf-8")
        blocked = tmp_path / "not-a-directory" / "gate-timing.sqlite3"
        with pytest.raises(OSError):
            record_batch_unguarded(timing(10.0), path=blocked)
        assert record_batch(timing(10.0), path=blocked).status == NO_BASELINE


class TestGateTotal:
    def test_the_gate_total_is_recorded_against_the_run_and_not_a_batch(self, db):
        record_batch_unguarded(timing(72.0, run_id="run:abc"), path=db)
        assert close_run("run:abc", 512.4, path=db) is True
        connection = connect(db)
        try:
            assert connection.execute(
                "SELECT gate_seconds FROM run WHERE run_id='run:abc'"
            ).fetchone()[0] == 512.4
            # The gate total covers provenance, shell resolution and basetemp
            # removal, which no batch owns, so no batch wall time moved.
            assert connection.execute(
                "SELECT wall_seconds FROM batch_run"
            ).fetchone()[0] == 72.0
        finally:
            connection.close()

    def test_closing_an_unknown_run_is_not_an_error(self, db):
        assert close_run("run:never-seen", 1.0, path=db) is True


class TestConcurrency:
    def test_concurrent_writers_all_land(self, db):
        """WAL smoke. Each `record_batch` opens its own connection and takes a
        BEGIN IMMEDIATE, so this really contends on the write lock; the
        busy_timeout is what makes the losers wait instead of failing."""
        record_batch_unguarded(timing(1.0, basis="warm"), path=db)
        errors: list[BaseException] = []
        results: list[str] = []
        lock = threading.Lock()

        def write(index: int) -> None:
            try:
                report = record_batch_unguarded(
                    timing(float(index), basis=f"basis-{index}", run_id=f"run:{index}"),
                    path=db,
                )
                with lock:
                    results.append(report.status)
            except BaseException as error:  # noqa: BLE001 - recorded, then asserted
                with lock:
                    errors.append(error)

        threads = [threading.Thread(target=write, args=(index,)) for index in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert not any(thread.is_alive() for thread in threads), "a writer deadlocked"
        assert errors == [], errors
        assert len(results) == 8
        connection = connect(db)
        try:
            assert connection.execute(
                "SELECT COUNT(*) FROM batch_run WHERE basis LIKE 'basis-%'"
            ).fetchone()[0] == 8
        finally:
            connection.close()

    def test_a_reader_is_not_blocked_by_an_open_write_transaction(self, db):
        """The property WAL is chosen for: the report a gate is about to print
        must not wait on another lane's write."""
        record_batch_unguarded(timing(5.0), path=db)
        writer = connect(db)
        reader = connect(db)
        try:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute(
                "INSERT INTO run(run_id, started_utc, gate, lane_id, privilege, serialized)"
                " VALUES('run:held', '2026-09-02', 'T2', '1', 'standard', 0)"
            )
            assert reader.execute(
                "SELECT wall_seconds FROM batch_run"
            ).fetchall() == [(5.0,)]
            writer.execute("ROLLBACK")
        finally:
            writer.close()
            reader.close()


class TestRender:
    def test_the_block_is_plain_text(self, db):
        """It goes to stderr beside a D8 result block whose bytes are asserted,
        and an escape sequence anywhere near that stream is a defect."""
        record_batch_unguarded(timing(100.0), path=db)
        text = render(record_batch_unguarded(timing(130.0), path=db), label="batch:x pytest")
        assert "\x1b" not in text
        assert "\r" not in text
        assert "+30.00 s" in text and "+30.0 %" in text
        assert "trend 100.00" in text

    def test_a_sub_millisecond_window_prints_its_numbers_and_not_zeros(self, db):
        """BL-138 AP-X-4 item 6, from the AP-6 WO-5 report.

        The elevated line there read `trend 0.00 / 0.00 / 0.00` beside `not
        comparable`. Those are the three stored `pytest_elevated` rows -- real
        measurements at 0.002519, 0.002040 and 0.002202 s -- flattened by a
        two-decimal format into a value the store never held. The window and
        the empty window became indistinguishable in the one line that exists
        to tell them apart.
        """
        for wall in (0.002519, 0.002040, 0.002202):
            record_batch_unguarded(
                timing(wall, workers=0, serialized=True, run_id=f"run:{wall}"),
                path=db,
            )
        report = record_batch_unguarded(timing(7.584101, workers=12), path=db)
        assert report.comparable is False, "the shape really did change"
        assert report.trend == (0.002519, 0.00204, 0.002202)
        text = render(report, label="batch:x pytest_elevated")
        assert "trend 0.00 / 0.00 / 0.00" not in text
        assert "trend 0.00252 / 0.00204 / 0.0022" in text
        assert "not comparable" in text

    def test_a_window_a_gate_can_feel_keeps_its_two_decimals(self, db):
        """The fallback is for the sub-centisecond end only; nothing an operator
        reads as a duration changes shape."""
        record_batch_unguarded(timing(100.0), path=db)
        record_batch_unguarded(timing(0.5), path=db)
        text = render(record_batch_unguarded(timing(130.0), path=db))
        assert "trend 100.00 / 0.50" in text


class TestReportCli:
    """`--report` is the diagnostic dump; it decides nothing and is re-derived
    by nobody, which is exactly why a silently truncated row would survive."""

    def test_every_selected_column_reaches_the_payload(self, db, capsys):
        record_batch_unguarded(timing(72.0, provider="pytest", gate="T2"), path=db)
        assert _cli(["--report", "--db", str(db)]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["schema"] == SCHEMA_ID
        assert [set(row) for row in payload["batches"]] == [
            {"basis", "gate", "provider", "wall_seconds", "workers"}
        ]
        assert payload["batches"][0] == {
            "basis": "basis-a", "gate": "T2", "provider": "pytest",
            "wall_seconds": 72.0, "workers": 12,
        }

    def test_a_row_that_stopped_matching_the_keys_is_refused_not_trimmed(
        self, db, monkeypatch
    ):
        """`master.md` 6.6 B905, and the reason it is in the zero-baseline.

        A non-strict `zip` answers a SELECT that has grown a column by dropping
        it from every row -- the report stays well-formed and stops being
        complete, which is the failure a diagnostic dump cannot detect in
        itself.
        """
        class _ShortRows:
            def execute(self, _sql):
                return iter([("basis-a", "T2", "pytest", 72.0, 12, "extra")])

            def close(self):
                self.closed = True

        stub = _ShortRows()
        monkeypatch.setattr(
            "Gepetto.E3.quality.gate_timing._open_or_rebuild", lambda _path: stub
        )
        with pytest.raises(ValueError):
            _cli(["--report", "--db", str(db)])
        assert stub.closed is True, "the connection is closed on the refusal too"
