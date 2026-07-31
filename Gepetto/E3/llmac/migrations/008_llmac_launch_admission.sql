-- ============================================================
-- LLMAC ledger: launch admission projection
-- ============================================================
-- Plain DDL only. The MigrationRunner owns transactions.
--
-- An admission is a point-in-time derived FINDING about one handoff reading,
-- not a standing permission to start. It is keyed on the reading it judged,
-- so re-authorising never mutates: a new handoff reading takes a new
-- admission, and the pair travels together.
--
-- The two admissibility results are separate columns because they answer
-- different questions and diverge routinely: artifacts may be generated
-- while a live start is refused. The refusal reason is a closed vocabulary
-- the contract owns.
--
-- CHECK EXPANSION (concept 3.1, ruling K -- CHECK stays). `writable_schema`
-- is authorized here for exactly one thing: expanding the existing
-- `events.event_class` enumerating CHECK by LAUNCH_ADMISSION_SEALED, using
-- the migration-006/007 procedure. A CHECK is enforced at write time and is
-- not part of the record encoding, so no page is rewritten, no child FK is
-- touched and no index is rebuilt. Rebuilding `events` is unavailable:
-- eight tables reference it, the runner opens with foreign_keys ON, and
-- under FK enforcement a RENAME rewrites those child references regardless
-- of legacy_alter_table.
--
-- OLD class list: the sixteen classes migration 007 left. NEW list: those
-- sixteen + LAUNCH_ADMISSION_SEALED. Nothing else in the statement changes.
-- ============================================================


PRAGMA writable_schema = ON;

UPDATE sqlite_master
SET sql = 'CREATE TABLE events (
    ledger_seq           INTEGER PRIMARY KEY,
    event_digest         TEXT    NOT NULL UNIQUE
                                 CHECK (length(event_digest) = 64),
    payload_digest       TEXT    NOT NULL
                                 CHECK (length(payload_digest) = 64),
    event_class          TEXT    NOT NULL CHECK (event_class IN (
                                     ''SPECIFICATION_AUTHORIZED'',
                                     ''SOURCE_FACT_INGESTED'',
                                     ''RUN_RECORDED'',
                                     ''EXTRACTION_CORRECTED'',
                                     ''INTERPRETATION_ADDED'',
                                     ''RECLASSIFICATION_AUTHORIZED'',
                                     ''RETENTION_RECORDED'',
                                     ''CAMPAIGN_COLUMN_SEALED'',
                                     ''CANDIDATE_DECISION_SEALED'',
                                     ''CAMPAIGN_CELL_SEALED'',
                                     ''HYPOTHESIS_SEALED'',
                                     ''HYPOTHESIS_AUTHORIZATION_SEALED'',
                                     ''HYPOTHESIS_ATTEMPT_SEALED'',
                                     ''WINDOW_HANDOFF_SEALED'',
                                     ''LAUNCH_ADMISSION_SEALED'',
                                     ''CAMPAIGN_COMMAND_ACCEPTED'',
                                     ''CAMPAIGN_COMMAND_TERMINATED'')),
    event_schema_version INTEGER NOT NULL CHECK (event_schema_version >= 1),
    authority_ref        TEXT    NOT NULL CHECK (length(authority_ref) > 0),
    supersedes_event_ref TEXT    REFERENCES events(event_digest),
    operation_id         TEXT,
    payload              TEXT    NOT NULL,
    recorded_at          TEXT    NOT NULL,

    CHECK (
        (event_class IN (''SOURCE_FACT_INGESTED'', ''RUN_RECORDED'')
             AND operation_id IS NULL)
        OR
        (event_class NOT IN (''SOURCE_FACT_INGESTED'', ''RUN_RECORDED'')
             AND operation_id IS NOT NULL AND length(operation_id) > 0)
    ),

    CHECK (supersedes_event_ref IS NULL
           OR supersedes_event_ref <> event_digest)
)'
WHERE type = 'table' AND name = 'events';

PRAGMA writable_schema = RESET;


-- ---------------------------------------------------------- admissions
-- One admission per handoff reading. `requested_by_authority_ref` (who
-- commanded the computation) and `computed_by` (the deterministic producer
-- that performed it) are separate columns and never collapse: the operator
-- authorized the computation, not its result.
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


CREATE VIEW campaign_launch_admissions_effective AS
SELECT p.* FROM campaign_launch_admissions p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;


-- One more projection than version 3 carried.
UPDATE ledger_meta SET value = '4' WHERE key = 'projection_schema_version';
