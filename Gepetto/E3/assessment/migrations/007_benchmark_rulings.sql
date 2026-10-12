-- BL-158 AP-7 (WO-7-B, PL ruling DP58): an adoption ruling may point at a benchmark.
--
-- Additive only: two new tables, no existing table, column or row is touched.
-- adoption_rulings binds a ruling to one run by a NOT NULL composite key, and
-- ec_handoffs to adoption_rulings, so a ruling on a benchmark (e.g. a derived
-- one with no origin run, DP45) gets its own pair. The ruling identity domain
-- is the same (assessment-adoption-ruling-v1); assessment_db.py, the only
-- writer, refuses one ruling identity in both tables, checks that the
-- benchmark names the ruling's Subject and admits only a CURRENT, QUALIFIED
-- benchmark of the current method revision.

CREATE TABLE benchmark_rulings (
    ruling_identity    TEXT PRIMARY KEY
        CHECK (length(ruling_identity) = 71 AND substr(ruling_identity, 1, 7) = 'sha256:'),
    subject_identity   TEXT NOT NULL REFERENCES subjects (subject_identity),
    ruled_on           TEXT NOT NULL,
    ruled_by           TEXT NOT NULL,
    rationale          TEXT NOT NULL,
    benchmark_identity TEXT NOT NULL REFERENCES benchmarks (benchmark_identity)
);

-- The EC Registry writes a benchmark ruling caused: the ec_handoffs shape and key.
CREATE TABLE benchmark_handoffs (
    ruling_identity    TEXT NOT NULL REFERENCES benchmark_rulings (ruling_identity),
    runtime_profile_id TEXT NOT NULL CHECK (length(runtime_profile_id) > 0),
    profile_revision   TEXT NOT NULL CHECK (length(profile_revision) = 64),
    action             TEXT NOT NULL CHECK (action IN ('CREATE', 'UPDATE')),
    handed_off_at      TEXT NOT NULL,
    PRIMARY KEY (ruling_identity, runtime_profile_id, profile_revision, action)
);

CREATE INDEX benchmark_handoffs_by_profile ON benchmark_handoffs (runtime_profile_id);
