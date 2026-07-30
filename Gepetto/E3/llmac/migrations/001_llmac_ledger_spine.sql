-- ============================================================
-- LLMAC ledger: append-only event spine + normalized projections
-- ============================================================
-- Plain DDL/DML only. The Gepetto MigrationRunner owns transactions
-- and rejects BEGIN/COMMIT/ROLLBACK and CREATE TRIGGER; _schema_version
-- is framework-owned and must not appear here.
--
-- Append-only is enforced in three independent layers: the connection
-- authorizer (INSERT-only per mode), the constraints in this file, and
-- the writer's validation. No single layer is the contract.
--
-- Projection rows are never updated. A later reading of the same
-- business identity is a NEW row bound to its own origin event; the
-- effective views (migration 002) resolve which reading is current.
-- ============================================================


-- ============================================================
-- Meta: one canonical projector version for the whole database
-- ============================================================
-- DB-wide, never per event: a rebuild replays the full ledger with
-- exactly one projector version, so the version cannot live on a row.

CREATE TABLE ledger_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

INSERT INTO ledger_meta (key, value) VALUES ('projection_schema_version', '1');


-- ============================================================
-- events — the spine; the only truth in this database
-- ============================================================
-- ledger_seq is internal ordering identity only. Every external
-- reference (supersession, projections, backup head) points at
-- event_digest, which excludes recorded_at and ledger_seq by
-- construction so re-ingestion reproduces it.

CREATE TABLE events (
    ledger_seq           INTEGER PRIMARY KEY,
    event_digest         TEXT    NOT NULL UNIQUE
                                 CHECK (length(event_digest) = 64),
    payload_digest       TEXT    NOT NULL
                                 CHECK (length(payload_digest) = 64),
    event_class          TEXT    NOT NULL CHECK (event_class IN (
                                     'SPECIFICATION_AUTHORIZED',
                                     'SOURCE_FACT_INGESTED',
                                     'RUN_RECORDED',
                                     'EXTRACTION_CORRECTED',
                                     'INTERPRETATION_ADDED',
                                     'RECLASSIFICATION_AUTHORIZED',
                                     'RETENTION_RECORDED')),
    event_schema_version INTEGER NOT NULL CHECK (event_schema_version >= 1),
    authority_ref        TEXT    NOT NULL CHECK (length(authority_ref) > 0),
    supersedes_event_ref TEXT    REFERENCES events(event_digest),
    operation_id         TEXT,
    payload              TEXT    NOT NULL,
    recorded_at          TEXT    NOT NULL,

    -- The identity matrix, restated where no code path can bypass it:
    -- content-identified classes must not carry an operation_id, decision
    -- classes must.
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

CREATE TABLE subjects (
    origin_event_digest  TEXT    NOT NULL REFERENCES events(event_digest),
    ledger_seq           INTEGER NOT NULL,
    subject_id           TEXT    NOT NULL CHECK (length(subject_id) = 64),
    subject_descriptor   TEXT    NOT NULL,
    device_id            TEXT,
    startup_profile_hash TEXT,
    PRIMARY KEY (origin_event_digest, subject_id)
);

CREATE INDEX idx_subjects_reading ON subjects(subject_id, ledger_seq);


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
    PRIMARY KEY (origin_event_digest, run_event_id)
);

CREATE INDEX idx_runs_reading ON runs(run_event_id, ledger_seq);
CREATE INDEX idx_runs_campaign ON runs(campaign_id);
CREATE INDEX idx_runs_subject ON runs(subject_id);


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
    PRIMARY KEY (origin_event_digest, device_id)
);

CREATE INDEX idx_devices_reading ON devices(device_id, ledger_seq);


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
