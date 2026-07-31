-- ============================================================
-- LLMAC ledger: command lifecycle projections
-- ============================================================
-- Plain DDL only. The MigrationRunner owns transactions.
--
-- Work-intent is a ledger fact. Two INSERT-only projections carry it and
-- there is no status column and no UPDATE anywhere: an open command is
-- derived by anti-join (accepted with no terminated row), which is the same
-- I2 discipline the handoff head uses.
--
-- CHECK EXPANSION (concept 3.1, ruling K -- CHECK stays). `writable_schema`
-- is authorized here for exactly one thing: expanding the existing
-- `events.event_class` enumerating CHECK by the two command classes, using
-- the migration-006 procedure. A CHECK is enforced at write time and is not
-- part of the record encoding, so no page is rewritten, no child FK is
-- touched and no index is rebuilt. The alternative -- rebuilding `events` --
-- is unavailable: eight tables reference it, the runner opens with
-- foreign_keys ON, and under FK enforcement a RENAME rewrites those child
-- references regardless of legacy_alter_table. No column, FK, index,
-- projection or unrelated constraint may use this exception.
--
-- OLD class list: the seven original classes + the seven *_SEALED classes
-- (migration 006). NEW list: that list + CAMPAIGN_COMMAND_ACCEPTED and
-- CAMPAIGN_COMMAND_TERMINATED. Nothing else in the statement changes -- the
-- two other CHECKs, the self-FK and every column are copied verbatim.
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


-- Open commands are derived, never stored: accepted ANTI-JOIN terminated.
-- A status column would be a second truth that could disagree with the events.
CREATE VIEW campaign_commands_open AS
SELECT a.*
FROM campaign_commands_accepted AS a
WHERE NOT EXISTS (
    SELECT 1 FROM campaign_commands_terminated AS t
    WHERE t.command_id = a.command_id
);


-- ---------------------------------------------------------- effective views
CREATE VIEW campaign_commands_accepted_effective AS
SELECT p.* FROM campaign_commands_accepted p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;

CREATE VIEW campaign_commands_terminated_effective AS
SELECT p.* FROM campaign_commands_terminated p
JOIN events_effective ee ON ee.event_digest = p.origin_event_digest;


-- Two more projections than version 2 carried.
UPDATE ledger_meta SET value = '3' WHERE key = 'projection_schema_version';
