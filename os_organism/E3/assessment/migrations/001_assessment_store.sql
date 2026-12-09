-- BL-157 AP-1 (WO-1-A): the Assessment store, schema 1.
--
-- Applied by Gepetto.persistence.runner.MigrationRunner, which owns the
-- transaction and refuses CREATE TRIGGER. Two consequences, both deliberate:
--   * a recorded run is immutable because the write API has no UPDATE or
--     DELETE path, not because a trigger forbids one;
--   * "the ruling's subject is the run's subject" is a composite foreign key
--     onto qualification_runs, so SQLite itself refuses a mismatch.
-- Closed value sets (roles, outcomes, terminations) live in assessment_db.py,
-- the only writer, so they have one definition.

CREATE TABLE subjects (
    subject_identity TEXT PRIMARY KEY
        CHECK (length(subject_identity) = 71 AND substr(subject_identity, 1, 7) = 'sha256:'),
    subject_json     TEXT NOT NULL
);

-- One row per distinct provenance payload: snapshot_id is the payload's own
-- identity, so a payload is stored once however many runs share it.
CREATE TABLE instrument_snapshots (
    snapshot_id  TEXT PRIMARY KEY
        CHECK (length(snapshot_id) = 71 AND substr(snapshot_id, 1, 7) = 'sha256:'),
    payload_json TEXT NOT NULL
);

CREATE TABLE qualification_runs (
    run_identity            TEXT PRIMARY KEY
        CHECK (length(run_identity) BETWEEN 1 AND 128),
    qualification_identity  TEXT NOT NULL
        CHECK (length(qualification_identity) = 71 AND substr(qualification_identity, 1, 7) = 'sha256:'),
    subject_identity        TEXT NOT NULL REFERENCES subjects (subject_identity),
    method_plan_identity    TEXT NOT NULL
        CHECK (length(method_plan_identity) = 71 AND substr(method_plan_identity, 1, 7) = 'sha256:'),
    snapshot_id             TEXT NOT NULL REFERENCES instrument_snapshots (snapshot_id),
    workload_suitability    TEXT NOT NULL,
    role_qualification      TEXT NOT NULL,
    termination_reason      TEXT NOT NULL,
    termination_stage       TEXT,
    recorded_at             TEXT NOT NULL,
    origin_evidence_locator TEXT NOT NULL,
    -- The target of the adoption_rulings composite key below.
    UNIQUE (run_identity, qualification_identity, subject_identity)
);

CREATE INDEX qualification_runs_by_qualification ON qualification_runs (qualification_identity);
CREATE INDEX qualification_runs_by_subject ON qualification_runs (subject_identity);

-- Ordered per run: ordinal is the position in the run, starting at 0.
CREATE TABLE observations (
    run_identity       TEXT    NOT NULL REFERENCES qualification_runs (run_identity),
    ordinal            INTEGER NOT NULL CHECK (ordinal >= 0),
    instrument         TEXT    NOT NULL,
    task_id            TEXT    NOT NULL,
    task_identity      TEXT    NOT NULL,
    role               TEXT    NOT NULL,
    outcome            TEXT    NOT NULL,
    disposition        TEXT    NOT NULL,
    termination        TEXT,
    -- The task result this row was published from; NULL when the instrument
    -- ended before producing one (e.g. an execution error).
    result_identity    TEXT
        CHECK (result_identity IS NULL OR (length(result_identity) = 71 AND substr(result_identity, 1, 7) = 'sha256:')),
    failure_json       TEXT,
    metrics_json       TEXT,
    evidence_refs_json TEXT    NOT NULL,
    PRIMARY KEY (run_identity, ordinal)
);

-- The existing AdoptionRuling payload, bound to the run it rules on.
CREATE TABLE adoption_rulings (
    ruling_identity        TEXT PRIMARY KEY
        CHECK (length(ruling_identity) = 71 AND substr(ruling_identity, 1, 7) = 'sha256:'),
    subject_identity       TEXT NOT NULL,
    ruled_on               TEXT NOT NULL,
    ruled_by               TEXT NOT NULL,
    rationale              TEXT NOT NULL,
    run_identity           TEXT NOT NULL,
    qualification_identity TEXT NOT NULL,
    FOREIGN KEY (run_identity, qualification_identity, subject_identity)
        REFERENCES qualification_runs (run_identity, qualification_identity, subject_identity)
);
