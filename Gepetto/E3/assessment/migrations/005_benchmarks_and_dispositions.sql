-- BL-158 AP-5 (WO-5-C2): the benchmark record and the run disposition, schema 5.
--
-- Additive only: two new tables, no existing table, column or row is touched.
-- Evidence (rows) -> Benchmark (a compact snapshot per Subject and method
-- revision) -> Qualification (the rule decision). Closed value sets live in
-- assessment_db.py, the only writer, as before.

-- One benchmark per Subject and method revision; immutable once recorded.
-- The payload is the canonical `assessment-benchmark-v1` JSON (benchmark.py);
-- the columns restate what a query needs.
CREATE TABLE benchmarks (
    benchmark_identity          TEXT PRIMARY KEY
        CHECK (length(benchmark_identity) = 71 AND substr(benchmark_identity, 1, 7) = 'sha256:'),
    subject_identity            TEXT NOT NULL REFERENCES subjects (subject_identity),
    method_revision             TEXT NOT NULL CHECK (length(method_revision) > 0),
    method_plan_identity        TEXT NOT NULL,
    qualification_evidence_mode TEXT NOT NULL,
    evidence_as_of              TEXT NOT NULL,
    gate_verdict                TEXT NOT NULL,
    role_suitability_class      TEXT,
    role_qualification          TEXT NOT NULL,
    origin_kind                 TEXT NOT NULL,
    origin_run_identity         TEXT,
    predecessor_identity        TEXT REFERENCES benchmarks (benchmark_identity),
    source_digest               TEXT NOT NULL,
    payload_json                TEXT NOT NULL,
    recorded_at                 TEXT NOT NULL,
    UNIQUE (subject_identity, method_revision)
);
CREATE INDEX benchmarks_by_predecessor ON benchmarks (predecessor_identity);

-- The operator's disposition of one recorded run: ADOPT, DELETE or DEFER (no
-- row = OPEN). DEFER may later become ADOPT or DELETE; ADOPT and DELETE are
-- final. `retired_at` is set once the run's detail evidence (its scope) was
-- deleted by `retire --apply`; the run and every benchmark row stay.
CREATE TABLE run_dispositions (
    run_identity TEXT PRIMARY KEY REFERENCES qualification_runs (run_identity),
    disposition  TEXT NOT NULL,
    decided_by   TEXT NOT NULL CHECK (length(decided_by) > 0),
    rationale    TEXT NOT NULL CHECK (length(rationale) > 0),
    decided_at   TEXT NOT NULL,
    retired_at   TEXT
);
