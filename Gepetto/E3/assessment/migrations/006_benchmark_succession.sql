-- BL-158 AP-6 (WO-6-B): a Subject's benchmark may have a same-revision successor.
--
-- Schema 5 held one benchmark per (Subject, method revision); a later NEW,
-- REQUALIFY or derivation for the same Subject and revision had no row of its
-- own. The uniqueness is lifted; succession is a chain instead: every new
-- benchmark of a (Subject, revision) that already has one names the chain's
-- head as `predecessor_identity` (the rule lives in assessment_db.py, the only
-- writer), and a benchmark has at most one successor (UNIQUE below). Columns,
-- checks and the predecessor FK are unchanged; every row is copied byte for
-- byte. SQLite cannot drop a table constraint in place: build, copy, drop,
-- rename. Nothing else references benchmarks; the self-reference follows the
-- rename.

CREATE TABLE benchmarks_v6 (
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
    predecessor_identity        TEXT REFERENCES benchmarks_v6 (benchmark_identity),
    source_digest               TEXT NOT NULL,
    payload_json                TEXT NOT NULL,
    recorded_at                 TEXT NOT NULL
);

INSERT INTO benchmarks_v6 (benchmark_identity, subject_identity, method_revision, method_plan_identity,
                           qualification_evidence_mode, evidence_as_of, gate_verdict, role_suitability_class,
                           role_qualification, origin_kind, origin_run_identity, predecessor_identity,
                           source_digest, payload_json, recorded_at)
    SELECT benchmark_identity, subject_identity, method_revision, method_plan_identity,
           qualification_evidence_mode, evidence_as_of, gate_verdict, role_suitability_class,
           role_qualification, origin_kind, origin_run_identity, predecessor_identity,
           source_digest, payload_json, recorded_at FROM benchmarks;

DROP TABLE benchmarks;

ALTER TABLE benchmarks_v6 RENAME TO benchmarks;

-- At most one successor per benchmark (NULL, "no predecessor", may repeat).
CREATE UNIQUE INDEX benchmarks_one_successor ON benchmarks (predecessor_identity);
CREATE INDEX benchmarks_by_subject_revision ON benchmarks (subject_identity, method_revision);
