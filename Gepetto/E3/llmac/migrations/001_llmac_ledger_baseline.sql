-- ============================================================
-- LLMAC ledger: baseline schema
-- ============================================================
-- Plain DDL/DML only. The Gepetto MigrationRunner owns transactions
-- and rejects BEGIN/COMMIT/ROLLBACK and CREATE TRIGGER; _schema_version
-- is framework-owned and must not appear here.
--
-- This file replaces the eight-step history that built the same schema
-- incrementally. That history existed to lift ONE populated database from
-- version to version; it is retired, and every fresh build paid for it --
-- including three `PRAGMA writable_schema` edits that widened a CHECK the
-- earlier steps had already written. Nothing here needs that surgery: the
-- statements below are what SQLite ends up holding, written directly.
--
-- Append-only is enforced in three independent layers: the connection
-- authorizer (INSERT-only per mode), the constraints in this file, and
-- the writer's validation. No single layer is the contract.
--
-- Projection rows are never updated. A later reading of the same
-- business identity is a NEW row bound to its own origin event; the
-- effective views at the foot of this file resolve which reading is current.
-- ============================================================


-- ============================================================
-- Meta: one canonical projector version for the whole database
-- ============================================================
-- DB-wide, never per event: a rebuild replays the full ledger with
-- exactly one projector version, so the version cannot live on a row.
--
-- Seeded at the value the projector pins TODAY. It is a property of the
-- projection logic, not of the migration count, so collapsing the history
-- does not reset it.

CREATE TABLE ledger_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

INSERT INTO ledger_meta (key, value) VALUES ('projection_schema_version', '4');

-- The lineage this schema belongs to. A version number cannot name it: version 1 here is a
-- different schema than version 1 was before the collapse, so a restore that compared only
-- numbers would accept an incompatible historical ledger. The restore gate compares this.
INSERT INTO ledger_meta (key, value) VALUES ('schema_epoch', 'llmac-baseline-2026-08');


-- ============================================================
-- ledger_admitted_event_classes — which classes this database accepts
-- ============================================================
-- Ledger metadata, not a projection: never rebuilt from the spine, never written by the
-- append path, owned by this file alone. `events.event_class` references it, so an
-- unadmitted class is refused by the database rather than by a CHECK that has to be
-- rewritten under `writable_schema` every time the list moves.
--
-- The list below is deliberately hand-written and NOT generated from the code registry.
-- A generator would derive both sides from one source, and the conformance check that
-- compares them would then assert nothing. It is worth running only while the two arrive
-- independently.
--
-- A row whose class events have referenced is never physically removed: the foreign key is
-- what makes that true, and history is the point of a ledger.

CREATE TABLE ledger_admitted_event_classes (
    event_class TEXT PRIMARY KEY
);

INSERT INTO ledger_admitted_event_classes (event_class) VALUES
    ('SPECIFICATION_AUTHORIZED'),
    ('SOURCE_FACT_INGESTED'),
    ('RUN_RECORDED'),
    ('INTERPRETATION_ADDED'),
    ('RECLASSIFICATION_AUTHORIZED'),
    ('CAMPAIGN_COLUMN_SEALED'),
    ('CANDIDATE_DECISION_SEALED'),
    ('CAMPAIGN_CELL_SEALED'),
    ('HYPOTHESIS_SEALED'),
    ('HYPOTHESIS_AUTHORIZATION_SEALED'),
    ('HYPOTHESIS_ATTEMPT_SEALED'),
    ('WINDOW_HANDOFF_SEALED'),
    ('LAUNCH_ADMISSION_SEALED'),
    ('CAMPAIGN_COMMAND_ACCEPTED'),
    ('CAMPAIGN_COMMAND_TERMINATED');


-- ============================================================
-- events — the spine; the only truth in this database
-- ============================================================
-- ledger_seq is internal ordering identity only. Every external
-- reference (supersession, projections, backup head) points at
-- event_digest, which excludes recorded_at and ledger_seq by
-- construction so re-ingestion reproduces it.
--
-- The remaining CHECK is the identity matrix, restated where no code path can
-- bypass it: content-identified classes must not carry an operation_id,
-- decision classes must. It sits outside the statement because SQLite stores
-- a CREATE body verbatim, comments included, and this one belongs to the
-- reader rather than to the database.

CREATE TABLE events (
    ledger_seq           INTEGER PRIMARY KEY,
    event_digest         TEXT    NOT NULL UNIQUE
                                 CHECK (length(event_digest) = 64),
    payload_digest       TEXT    NOT NULL
                                 CHECK (length(payload_digest) = 64),
    event_class          TEXT    NOT NULL
                                 REFERENCES ledger_admitted_event_classes(event_class),
    event_schema_version INTEGER NOT NULL CHECK (event_schema_version >= 1),
    authority_ref        TEXT    NOT NULL CHECK (length(authority_ref) > 0),
    supersedes_event_ref TEXT    REFERENCES events(event_digest),
    operation_id         TEXT,
    payload              TEXT    NOT NULL,
    recorded_at          TEXT    NOT NULL,

    CHECK (
        (event_class IN ('SOURCE_FACT_INGESTED', 'RUN_RECORDED')
             AND operation_id IS NULL)
        OR
        (event_class NOT IN ('SOURCE_FACT_INGESTED', 'RUN_RECORDED')
             AND operation_id IS NOT NULL AND length(operation_id) > 0)
    ),

    CHECK (supersedes_event_ref IS NULL
           OR supersedes_event_ref <> event_digest)
);

CREATE INDEX idx_events_class ON events(event_class, ledger_seq);
CREATE INDEX idx_events_supersedes ON events(supersedes_event_ref);
CREATE INDEX idx_events_operation ON events(operation_id);


-- ============================================================
-- subjects — the measured thing, as one event stated it
-- ============================================================
-- A subject whose descriptor cannot be reconstructed carries the reason
-- instead: pre-ledger bundles hold the subject_id but not the fields it was
-- hashed from, and writing a descriptor anyway would key a row on an identity
-- its own content contradicts. There is no descriptor digest column, and none
-- is added: a digest without a descriptor would be the same lie.

CREATE TABLE subjects (
    origin_event_digest       TEXT    NOT NULL REFERENCES events(event_digest),
    ledger_seq                INTEGER NOT NULL,
    subject_id                TEXT    NOT NULL CHECK (length(subject_id) = 64),
    subject_descriptor        TEXT,
    descriptor_absence_reason TEXT    CHECK (descriptor_absence_reason IS NULL
                                             OR descriptor_absence_reason IN (
                                                 'NOT_RECONSTRUCTABLE')),
    device_id                 TEXT,
    startup_profile_hash      TEXT,
    PRIMARY KEY (origin_event_digest, subject_id),

    -- Exactly one of the two is present: a descriptor, or the reason there is none.
    CHECK ((subject_descriptor IS NULL) = (descriptor_absence_reason IS NOT NULL))
);

CREATE INDEX idx_subjects_reading ON subjects(subject_id, ledger_seq);

CREATE INDEX idx_subjects_absence ON subjects(descriptor_absence_reason);


-- ============================================================
-- subject_snapshots — a dated reading of a subject's mutable side
-- ============================================================

CREATE TABLE subject_snapshots (
    origin_event_digest TEXT    NOT NULL REFERENCES events(event_digest),
    ledger_seq          INTEGER NOT NULL,
    subject_id          TEXT    NOT NULL CHECK (length(subject_id) = 64),
    snapshot_digest     TEXT    NOT NULL CHECK (length(snapshot_digest) = 64),
    snapshot            TEXT    NOT NULL,
    captured_at         TEXT,
    PRIMARY KEY (origin_event_digest, subject_id, snapshot_digest)
);

CREATE INDEX idx_subject_snapshots_reading
    ON subject_snapshots(subject_id, ledger_seq);


-- ============================================================
-- campaigns
-- ============================================================

CREATE TABLE campaigns (
    origin_event_digest TEXT    NOT NULL REFERENCES events(event_digest),
    ledger_seq          INTEGER NOT NULL,
    campaign_id         TEXT    NOT NULL CHECK (length(campaign_id) = 64),
    subject_id          TEXT    NOT NULL CHECK (length(subject_id) = 64),
    suite_version       TEXT,
    capability_pack     TEXT,
    sampling_regime     TEXT,
    campaign_descriptor TEXT    NOT NULL,
    PRIMARY KEY (origin_event_digest, campaign_id)
);

CREATE INDEX idx_campaigns_reading ON campaigns(campaign_id, ledger_seq);
CREATE INDEX idx_campaigns_subject ON campaigns(subject_id);


-- ============================================================
-- runs
-- ============================================================
-- The two device digests are bound separately: an authorized descriptor
-- and the concrete observation it was checked against are different
-- facts, and one column for both would hide their mismatch.
--
-- legacy_campaign_ref is provenance only. A run that predates campaigns has
-- its campaign as a directory name, so campaign_id stays NULL and the token is
-- kept here -- deliberately no FK, because there is no campaigns row to point
-- at and there never will be one.

CREATE TABLE runs (
    origin_event_digest       TEXT    NOT NULL REFERENCES events(event_digest),
    ledger_seq                INTEGER NOT NULL,
    run_event_id              TEXT    NOT NULL,
    run_spec_id               TEXT    CHECK (run_spec_id IS NULL
                                             OR length(run_spec_id) = 64),
    campaign_id               TEXT    CHECK (campaign_id IS NULL
                                             OR length(campaign_id) = 64),
    subject_id                TEXT    CHECK (subject_id IS NULL
                                             OR length(subject_id) = 64),
    device_id                 TEXT,
    run_state                 TEXT    NOT NULL,
    run_validity              TEXT,
    invalid_reasons           TEXT,
    attempt                   INTEGER CHECK (attempt IS NULL OR attempt >= 1),
    started_at                TEXT,
    completed_at              TEXT,
    device_descriptor_digest  TEXT    CHECK (device_descriptor_digest IS NULL
                                             OR length(device_descriptor_digest) = 64),
    device_observation_digest TEXT    CHECK (device_observation_digest IS NULL
                                             OR length(device_observation_digest) = 64),
    evidence_bundle_ref       TEXT,
    legacy_campaign_ref       TEXT,
    PRIMARY KEY (origin_event_digest, run_event_id)
);

CREATE INDEX idx_runs_reading ON runs(run_event_id, ledger_seq);
CREATE INDEX idx_runs_campaign ON runs(campaign_id);
CREATE INDEX idx_runs_subject ON runs(subject_id);
CREATE INDEX idx_runs_legacy_campaign ON runs(legacy_campaign_ref);


-- ============================================================
-- run_observations — long format: one row per measured key
-- ============================================================
-- value_text always carries the canonical string form so every reading
-- is comparable in one column; value_num is the numeric projection and
-- exists exactly for the numeric kinds.

CREATE TABLE run_observations (
    origin_event_digest TEXT    NOT NULL REFERENCES events(event_digest),
    ledger_seq          INTEGER NOT NULL,
    run_event_id        TEXT    NOT NULL,
    observation_key     TEXT    NOT NULL CHECK (length(observation_key) > 0),
    value_kind          TEXT    NOT NULL CHECK (value_kind IN (
                                    'TEXT', 'INTEGER', 'REAL', 'BOOLEAN', 'JSON')),
    value_text          TEXT    NOT NULL,
    value_num           REAL,
    unit                TEXT,
    observed_at         TEXT,
    PRIMARY KEY (origin_event_digest, run_event_id, observation_key),
    CHECK ((value_kind IN ('INTEGER', 'REAL', 'BOOLEAN')) = (value_num IS NOT NULL))
);

CREATE INDEX idx_run_observations_reading
    ON run_observations(run_event_id, observation_key, ledger_seq);


-- ============================================================
-- source_artifacts — every registration, evidence or not
-- ============================================================
-- Evidence validity lives in the disposition fields, never in the event
-- class: a quarantined sidecar and a sealed record are the same class of
-- event and differ only here.

CREATE TABLE source_artifacts (
    origin_event_digest TEXT    NOT NULL REFERENCES events(event_digest),
    ledger_seq          INTEGER NOT NULL,
    artifact_ref        TEXT    NOT NULL CHECK (length(artifact_ref) > 0),
    artifact_kind       TEXT    NOT NULL CHECK (length(artifact_kind) > 0),
    content_digest      TEXT    CHECK (content_digest IS NULL
                                       OR length(content_digest) = 64),
    aggregate_digest    TEXT    CHECK (aggregate_digest IS NULL
                                       OR length(aggregate_digest) = 64),
    byte_size           INTEGER CHECK (byte_size IS NULL OR byte_size >= 0),
    file_count          INTEGER CHECK (file_count IS NULL OR file_count >= 0),
    provenance_status   TEXT    NOT NULL CHECK (provenance_status IN (
                                    'SEALED', 'UNMANIFESTED', 'RAW_REGISTERED')),
    evidence_eligible   INTEGER NOT NULL CHECK (evidence_eligible IN (0, 1)),
    ingest_disposition  TEXT    NOT NULL CHECK (ingest_disposition IN (
                                    'FACT_ACCEPTED', 'REGISTER_ONLY')),
    manifest_ref        TEXT,
    PRIMARY KEY (origin_event_digest, artifact_ref),
    CHECK (ingest_disposition <> 'REGISTER_ONLY' OR evidence_eligible = 0)
);

CREATE INDEX idx_source_artifacts_reading
    ON source_artifacts(artifact_ref, ledger_seq);
CREATE INDEX idx_source_artifacts_eligible
    ON source_artifacts(evidence_eligible, provenance_status);
CREATE INDEX idx_source_artifacts_manifest
    ON source_artifacts(manifest_ref);


-- ============================================================
-- devices
-- ============================================================
-- Which descriptor was authorized (device_descriptor_ref -> catalog entry
-- id@version) and what that descriptor hashed to (device_descriptor_digest)
-- are separate columns: the digest cannot name the entry it came from, and the
-- entry cannot prove which content was frozen.
--
-- No foreign key on the ref: it points at a catalog entry, which is an event
-- and not a row. Resolution is the catalog's job and refuses fail-closed.

CREATE TABLE devices (
    origin_event_digest       TEXT    NOT NULL REFERENCES events(event_digest),
    ledger_seq                INTEGER NOT NULL,
    device_id                 TEXT    NOT NULL CHECK (length(device_id) > 0),
    device_class              TEXT,
    hardware_profile_hash     TEXT,
    device_descriptor_digest  TEXT    CHECK (device_descriptor_digest IS NULL
                                             OR length(device_descriptor_digest) = 64),
    device_observation_digest TEXT    CHECK (device_observation_digest IS NULL
                                             OR length(device_observation_digest) = 64),
    device_descriptor_ref     TEXT,
    PRIMARY KEY (origin_event_digest, device_id)
);

CREATE INDEX idx_devices_reading ON devices(device_id, ledger_seq);
CREATE INDEX idx_devices_descriptor_ref ON devices(device_descriptor_ref);


-- ============================================================
-- overlay_records — an added reading of something already recorded
-- ============================================================
-- An overlay never rewrites its target. new_reading is what now holds,
-- prior_reading is what the overlay was written against.

CREATE TABLE overlay_records (
    origin_event_digest TEXT    NOT NULL REFERENCES events(event_digest),
    ledger_seq          INTEGER NOT NULL,
    overlay_kind        TEXT    NOT NULL CHECK (overlay_kind IN (
                                    'RECLASSIFICATION', 'IDENTITY_MIGRATION',
                                    'RETENTION')),
    target_kind         TEXT    NOT NULL CHECK (target_kind IN (
                                    'RUN', 'SUBJECT', 'CAMPAIGN', 'ARTIFACT')),
    target_ref          TEXT    NOT NULL CHECK (length(target_ref) > 0),
    prior_reading       TEXT,
    new_reading         TEXT    NOT NULL,
    rationale           TEXT,
    PRIMARY KEY (origin_event_digest, overlay_kind, target_kind, target_ref)
);

CREATE INDEX idx_overlay_records_reading
    ON overlay_records(target_kind, target_ref, overlay_kind, ledger_seq);


-- ============================================================
-- Campaign record projections
-- ============================================================
-- No foreign keys between these tables. A campaign record references another
-- by record_digest or by business id, and the referenced record is an event
-- that may be appended in a later transaction; an FK would turn a legal
-- append order into a database error. The orderings that MUST hold are
-- enforced at projection time, where the refusal can name the record.
--
-- Uniqueness is the concept's FINAL key matrix. Most tables keep exactly one
-- row per business id: a re-seal with identical content is already an
-- event-layer no-op, so a second row at one id could only be a divergent
-- reading of a stable identity, which is an error rather than a lineage.
-- `campaign_handoffs` is the exception and models its lineage explicitly,
-- because a window is re-read by design.
--
-- The F-2 columns (comparability_key, suite_version, task_version,
-- sampling_metadata, aggregation_rule) are schema and stay NULL until the
-- methodology that fills them exists. No writer invents them.


-- ---------------------------------------------------------- columns
CREATE TABLE campaign_columns (
    column_id                TEXT    NOT NULL,
    record_digest            TEXT    NOT NULL,
    column_schema_version    INTEGER NOT NULL,
    supersedes               TEXT,
    pass_kind                TEXT    NOT NULL,
    parent_column_id         TEXT,
    platform_class           TEXT    NOT NULL,
    runtime_family           TEXT    NOT NULL,
    baseline_runtime_version TEXT,
    baseline_image_digest    TEXT,
    column_verdict           TEXT    NOT NULL,
    opened_at                TEXT,
    origin_event_digest      TEXT    NOT NULL,
    ledger_seq               INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_columns_id ON campaign_columns(column_id);
CREATE INDEX idx_campaign_columns_seq ON campaign_columns(ledger_seq);


-- ---------------------------------------------------------- candidate decisions
CREATE TABLE campaign_candidate_decisions (
    candidate_decision_id             TEXT    NOT NULL,
    record_digest                     TEXT    NOT NULL,
    candidate_decision_schema_version INTEGER NOT NULL,
    supersedes                        TEXT,
    column_id                         TEXT    NOT NULL,
    platform_class                    TEXT    NOT NULL,
    profile_variant                   TEXT,
    decision                          TEXT    NOT NULL,
    origin_event_digest               TEXT    NOT NULL,
    ledger_seq                        INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_candidate_decisions_id
    ON campaign_candidate_decisions(candidate_decision_id);
CREATE INDEX idx_campaign_candidate_decisions_column
    ON campaign_candidate_decisions(column_id);


-- ---------------------------------------------------------- cells
CREATE TABLE campaign_cells (
    cell_id               TEXT    NOT NULL,
    record_digest         TEXT    NOT NULL,
    cell_schema_version   INTEGER NOT NULL,
    supersedes            TEXT,
    column_id             TEXT    NOT NULL,
    candidate_decision_id TEXT    NOT NULL,
    runtime_target        TEXT,
    profile_variant       TEXT,
    verdict               TEXT    NOT NULL,
    -- F-2: schema now, methodology later. No writer fills these yet.
    comparability_key     TEXT,
    suite_version         TEXT,
    task_version          TEXT,
    sampling_metadata     TEXT,
    aggregation_rule      TEXT,
    origin_event_digest   TEXT    NOT NULL,
    ledger_seq            INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_cells_id ON campaign_cells(cell_id);
CREATE INDEX idx_campaign_cells_column ON campaign_cells(column_id);


-- ---------------------------------------------------------- hypotheses
-- Competing proposals at one ordinal are legal, so (cell_id, ordinal) is an
-- index and never a constraint. Exactly one of them is authorized, and the
-- authorization table is where that becomes unique.
CREATE TABLE campaign_hypotheses (
    hypothesis_id             TEXT    NOT NULL,
    record_digest             TEXT    NOT NULL,
    hypothesis_schema_version INTEGER NOT NULL,
    supersedes                TEXT,
    cell_id                   TEXT    NOT NULL,
    ordinal                   INTEGER NOT NULL,
    failure_class             TEXT,
    startup_profile_hash      TEXT    NOT NULL,
    origin_event_digest       TEXT    NOT NULL,
    ledger_seq                INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_hypotheses_id ON campaign_hypotheses(hypothesis_id);
CREATE INDEX idx_campaign_hypotheses_cell_ordinal
    ON campaign_hypotheses(cell_id, ordinal);


-- ---------------------------------------------------------- hypothesis authorizations
-- `ordinal` is not a field of the authorization record. It is resolved at
-- projection time from the hypothesis this authorization names, which is why
-- an authorization cannot be projected before its hypothesis. That resolution
-- is what makes UNIQUE(cell_id, ordinal) -- one authorized hypothesis per
-- ordinal -- enforceable at all.
CREATE TABLE campaign_hypothesis_authorizations (
    hypothesis_authorization_id  TEXT    NOT NULL,
    record_digest                TEXT    NOT NULL,
    authorization_schema_version INTEGER NOT NULL,
    supersedes                   TEXT,
    hypothesis_id                TEXT    NOT NULL,
    hypothesis_ref               TEXT    NOT NULL,
    cell_id                      TEXT    NOT NULL,
    ordinal                      INTEGER NOT NULL,
    startup_profile_hash         TEXT    NOT NULL,
    authorized_at                TEXT,
    origin_event_digest          TEXT    NOT NULL,
    ledger_seq                   INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_hypothesis_authorizations_hypothesis
    ON campaign_hypothesis_authorizations(hypothesis_id);
CREATE UNIQUE INDEX idx_campaign_hypothesis_authorizations_cell_ordinal
    ON campaign_hypothesis_authorizations(cell_id, ordinal);


-- ---------------------------------------------------------- attempts
-- A block terminates the run, not the hypothesis: the same authorized
-- hypothesis is prepared again after correction. So only CAUSAL_ATTEMPT is
-- one-per-hypothesis, and the partial index says exactly that.
CREATE TABLE campaign_attempts (
    attempt_event_id             TEXT    NOT NULL,
    record_digest                TEXT    NOT NULL,
    attempt_event_schema_version INTEGER NOT NULL,
    cell_id                      TEXT    NOT NULL,
    run_event_id                 TEXT    NOT NULL,
    hypothesis_id                TEXT    NOT NULL,
    profile_record_id            TEXT,
    startup_profile_hash         TEXT    NOT NULL,
    ordinal                      INTEGER NOT NULL,
    disposition                  TEXT    NOT NULL,
    failure_class                TEXT,
    occurred_at                  TEXT,
    -- F-2: schema now, methodology later. No writer fills these yet.
    comparability_key            TEXT,
    suite_version                TEXT,
    task_version                 TEXT,
    sampling_metadata            TEXT,
    aggregation_rule             TEXT,
    origin_event_digest          TEXT    NOT NULL,
    ledger_seq                   INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_attempts_id ON campaign_attempts(attempt_event_id);
CREATE UNIQUE INDEX idx_campaign_attempts_cell_run
    ON campaign_attempts(cell_id, run_event_id);
CREATE UNIQUE INDEX idx_campaign_attempts_run ON campaign_attempts(run_event_id);
CREATE UNIQUE INDEX idx_campaign_attempts_causal_hypothesis
    ON campaign_attempts(hypothesis_id) WHERE disposition = 'CAUSAL_ATTEMPT';


-- ---------------------------------------------------------- window handoffs
-- The one lineage-carrying projection: a window is re-read by design, so the
-- business key is the reading (record_digest) and (cell_id, visit) is only
-- the group those readings belong to. The two partial indexes are the whole
-- lineage rule -- no forks, one root per group -- and the predecessor's
-- membership in that group is checked at projection time.
CREATE TABLE campaign_handoffs (
    record_digest              TEXT    NOT NULL,
    handoff_id                 TEXT    NOT NULL,
    handoff_schema_version     INTEGER NOT NULL,
    predecessor_record_digest  TEXT,
    column_id                  TEXT    NOT NULL,
    cell_id                    TEXT    NOT NULL,
    candidate_decision_id      TEXT    NOT NULL,
    active_hypothesis_id       TEXT    NOT NULL,
    profile_record_id          TEXT,
    startup_profile_hash       TEXT    NOT NULL,
    catalog_binding_ref        TEXT,
    device_descriptor_ref      TEXT,
    visit                      TEXT    NOT NULL,
    origin_event_digest        TEXT    NOT NULL,
    ledger_seq                 INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_handoffs_record
    ON campaign_handoffs(record_digest);
CREATE INDEX idx_campaign_handoffs_group
    ON campaign_handoffs(cell_id, visit);
CREATE UNIQUE INDEX idx_campaign_handoffs_predecessor
    ON campaign_handoffs(predecessor_record_digest)
    WHERE predecessor_record_digest IS NOT NULL;
CREATE UNIQUE INDEX idx_campaign_handoffs_root
    ON campaign_handoffs(cell_id, visit)
    WHERE predecessor_record_digest IS NULL;


-- ---------------------------------------------------------- launch admissions
-- An admission is a point-in-time derived FINDING about one handoff reading,
-- not a standing permission to start. It is keyed on the reading it judged,
-- so re-authorising never mutates: a new handoff reading takes a new
-- admission, and the pair travels together.
--
-- `requested_by_authority_ref` (who commanded the computation) and
-- `computed_by` (the deterministic producer that performed it) are separate
-- columns and never collapse: the operator authorized the computation, not
-- its result. The two admissibility results are separate for the same reason
-- -- artifacts may be generated while a live start is refused.
CREATE TABLE campaign_launch_admissions (
    window_handoff_record_digest  TEXT    NOT NULL,
    record_digest                 TEXT    NOT NULL,
    admission_schema_version      INTEGER NOT NULL,
    cell_id                       TEXT    NOT NULL,
    visit                         TEXT    NOT NULL,
    catalog_resolution_event_ref  TEXT,
    descriptor_event_ref          TEXT,
    observation_event_ref         TEXT,
    requested_by_authority_ref    TEXT    NOT NULL,
    computed_by                   TEXT    NOT NULL,
    artifact_generation_admissible INTEGER NOT NULL
                                  CHECK (artifact_generation_admissible IN (0, 1)),
    live_start_admissible         INTEGER NOT NULL
                                  CHECK (live_start_admissible IN (0, 1)),
    refusal_reasons               TEXT    NOT NULL,
    computed_at                   TEXT,
    origin_event_digest           TEXT    NOT NULL,
    ledger_seq                    INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_launch_admissions_handoff
    ON campaign_launch_admissions(window_handoff_record_digest);
CREATE UNIQUE INDEX idx_campaign_launch_admissions_record
    ON campaign_launch_admissions(record_digest);
CREATE INDEX idx_campaign_launch_admissions_cell
    ON campaign_launch_admissions(cell_id, visit);


-- ============================================================
-- Command lifecycle projections
-- ============================================================
-- Work-intent is a ledger fact. Two INSERT-only projections carry it and
-- there is no status column and no UPDATE anywhere: an open command is
-- derived by anti-join (accepted with no terminated row).


-- ---------------------------------------------------------- accepted
-- The persisted intent. `command_digest` is the full command identity, so a
-- second acceptance of one id with different content is a divergence the
-- writer refuses rather than a second row this table could hold.
CREATE TABLE campaign_commands_accepted (
    command_id             TEXT    NOT NULL,
    command_digest         TEXT    NOT NULL,
    command_schema_version INTEGER NOT NULL,
    command_type           TEXT    NOT NULL,
    target_kind            TEXT    NOT NULL,
    target_id              TEXT    NOT NULL,
    authority_ref          TEXT    NOT NULL,
    preconditions          TEXT    NOT NULL,
    accepted_at            TEXT,
    origin_event_digest    TEXT    NOT NULL,
    ledger_seq             INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_commands_accepted_id
    ON campaign_commands_accepted(command_id);
CREATE INDEX idx_campaign_commands_accepted_target
    ON campaign_commands_accepted(target_kind, target_id);


-- ---------------------------------------------------------- terminated
-- Exactly one per accepted command: the unique index is that rule, and the
-- projection-time check refuses a termination of a command this ledger never
-- accepted. `produced` binds every domain-event digest the command wrote.
CREATE TABLE campaign_commands_terminated (
    command_id           TEXT    NOT NULL,
    accepted_event_ref   TEXT    NOT NULL,
    outcome              TEXT    NOT NULL
                                 CHECK (outcome IN ('COMPLETED', 'REFUSED', 'QUARANTINED')),
    refusal_reason       TEXT,
    produced             TEXT    NOT NULL,
    terminated_at        TEXT,
    origin_event_digest  TEXT    NOT NULL,
    ledger_seq           INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_campaign_commands_terminated_id
    ON campaign_commands_terminated(command_id);


-- ============================================================
-- Effective-state views
-- ============================================================
-- Two independent things make a reading stale, and both are resolved
-- here rather than in any caller:
--   1. Supersession — the event itself was superseded by a later event
--      that names its digest. events_effective drops those.
--   2. Re-statement — a later effective event stated the same business
--      identity again. The highest ledger_seq per identity wins.
--
-- Superseded rows are never hidden from the base tables: the history is
-- the point. Only these views take a position on what holds now.

CREATE VIEW events_effective AS
SELECT e.*
FROM events e
WHERE NOT EXISTS (
    SELECT 1 FROM events s WHERE s.supersedes_event_ref = e.event_digest
);


CREATE VIEW subjects_effective AS
SELECT p.*
FROM subjects p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest
WHERE p.ledger_seq = (
    SELECT MAX(q.ledger_seq)
    FROM subjects q
    JOIN events_effective qe ON qe.event_digest = q.origin_event_digest
    WHERE q.subject_id = p.subject_id
);


CREATE VIEW subject_snapshots_effective AS
SELECT p.*
FROM subject_snapshots p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest
WHERE p.ledger_seq = (
    SELECT MAX(q.ledger_seq)
    FROM subject_snapshots q
    JOIN events_effective qe ON qe.event_digest = q.origin_event_digest
    WHERE q.subject_id = p.subject_id
);


CREATE VIEW campaigns_effective AS
SELECT p.*
FROM campaigns p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest
WHERE p.ledger_seq = (
    SELECT MAX(q.ledger_seq)
    FROM campaigns q
    JOIN events_effective qe ON qe.event_digest = q.origin_event_digest
    WHERE q.campaign_id = p.campaign_id
);


-- campaign_scope is derived, never stored: it states which of the three
-- campaign situations a run is in without inventing a campaign row.
CREATE VIEW runs_effective AS
SELECT p.*,
       CASE
           WHEN p.campaign_id IS NOT NULL THEN 'CAMPAIGN_BOUND'
           WHEN p.legacy_campaign_ref IS NOT NULL THEN 'PRE_CAMPAIGN_LEGACY'
           ELSE 'UNBOUND'
       END AS campaign_scope
FROM runs p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest
WHERE p.ledger_seq = (
    SELECT MAX(q.ledger_seq)
    FROM runs q
    JOIN events_effective qe ON qe.event_digest = q.origin_event_digest
    WHERE q.run_event_id = p.run_event_id
);


CREATE VIEW run_observations_effective AS
SELECT p.*
FROM run_observations p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest
WHERE p.ledger_seq = (
    SELECT MAX(q.ledger_seq)
    FROM run_observations q
    JOIN events_effective qe ON qe.event_digest = q.origin_event_digest
    WHERE q.run_event_id = p.run_event_id
      AND q.observation_key = p.observation_key
);


CREATE VIEW source_artifacts_effective AS
SELECT p.*
FROM source_artifacts p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest
WHERE p.ledger_seq = (
    SELECT MAX(q.ledger_seq)
    FROM source_artifacts q
    JOIN events_effective qe ON qe.event_digest = q.origin_event_digest
    WHERE q.artifact_ref = p.artifact_ref
);


CREATE VIEW devices_effective AS
SELECT p.*
FROM devices p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest
WHERE p.ledger_seq = (
    SELECT MAX(q.ledger_seq)
    FROM devices q
    JOIN events_effective qe ON qe.event_digest = q.origin_event_digest
    WHERE q.device_id = p.device_id
);


-- Overlays of different kinds on the same target all stand; only a later
-- overlay of the SAME kind replaces an earlier one.
CREATE VIEW overlay_records_effective AS
SELECT p.*
FROM overlay_records p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest
WHERE p.ledger_seq = (
    SELECT MAX(q.ledger_seq)
    FROM overlay_records q
    JOIN events_effective qe ON qe.event_digest = q.origin_event_digest
    WHERE q.target_kind = p.target_kind
      AND q.target_ref = p.target_ref
      AND q.overlay_kind = p.overlay_kind
);


-- ============================================================
-- Catalog read views
-- ============================================================
-- The catalog needs no table. Its entries ARE authorizing events, so a view
-- over the spine is the whole read model: nothing to keep in step, nothing to
-- rebuild, and no second place an entry could exist without an event.
--
-- The frozen digest of an entry is its authorizing event's event_digest. It is
-- selected here rather than stored anywhere, so an entry cannot be frozen at a
-- digest its own event does not have.
--
-- SPECIFICATION_AUTHORIZED also carries the descriptor chain, which names no
-- catalog_entry_id; the NOT NULL filter is what separates the two without
-- either owning a flag about the other.

CREATE VIEW catalog_entries AS
SELECT
    e.ledger_seq                                        AS ledger_seq,
    json_extract(e.payload, '$.catalog_entry_id')       AS catalog_entry_id,
    json_extract(e.payload, '$.entry_version')          AS entry_version,
    json_extract(e.payload, '$.entry_kind')             AS entry_kind,
    json_extract(e.payload, '$.body_digest')            AS body_digest,
    e.event_digest                                      AS frozen_digest,
    e.authority_ref                                     AS authority_ref,
    e.operation_id                                      AS operation_id,
    e.recorded_at                                       AS recorded_at
FROM events e
WHERE e.event_class = 'SPECIFICATION_AUTHORIZED'
  AND json_extract(e.payload, '$.catalog_entry_id') IS NOT NULL;


-- Versions coexist: a new entry_version never hides an older one, and an old
-- binding stays resolvable at its own frozen digest forever. This view answers
-- "which version is newest" without implying the others stopped existing.
CREATE VIEW catalog_entries_latest AS
SELECT c.*
FROM catalog_entries c
WHERE c.ledger_seq = (
    SELECT MAX(q.ledger_seq)
    FROM catalog_entries q
    WHERE q.catalog_entry_id = c.catalog_entry_id
);


-- ============================================================
-- Campaign read views
-- ============================================================
-- The head of a lineage is the reading no other reading supersedes. Derived
-- by anti-join and never by MAX(ledger_seq): append order is not lineage
-- order, and a head that moved because a row arrived later would be a lie.

CREATE VIEW campaign_handoff_head AS
SELECT h.*
FROM campaign_handoffs AS h
WHERE NOT EXISTS (
    SELECT 1 FROM campaign_handoffs AS successor
    WHERE successor.predecessor_record_digest = h.record_digest
);


-- Open commands are derived, never stored: accepted ANTI-JOIN terminated.
-- A status column would be a second truth that could disagree with the events.
CREATE VIEW campaign_commands_open AS
SELECT a.*
FROM campaign_commands_accepted AS a
WHERE NOT EXISTS (
    SELECT 1 FROM campaign_commands_terminated AS t
    WHERE t.command_id = a.command_id
);


-- Every authoritative table has one (views.EFFECTIVE_VIEWS derives the names
-- from the table list, and the estate asserts the set exists). These carry the
-- supersession join only: the re-statement clause the projection views above
-- need does not apply here, because each business key is unique by index, so a
-- later row at one identity cannot exist to be preferred.

CREATE VIEW campaign_columns_effective AS
SELECT p.* FROM campaign_columns p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_candidate_decisions_effective AS
SELECT p.* FROM campaign_candidate_decisions p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_cells_effective AS
SELECT p.* FROM campaign_cells p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_hypotheses_effective AS
SELECT p.* FROM campaign_hypotheses p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_hypothesis_authorizations_effective AS
SELECT p.* FROM campaign_hypothesis_authorizations p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_attempts_effective AS
SELECT p.* FROM campaign_attempts p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_handoffs_effective AS
SELECT p.* FROM campaign_handoffs p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_launch_admissions_effective AS
SELECT p.* FROM campaign_launch_admissions p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_commands_accepted_effective AS
SELECT p.* FROM campaign_commands_accepted p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_commands_terminated_effective AS
SELECT p.* FROM campaign_commands_terminated p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;
