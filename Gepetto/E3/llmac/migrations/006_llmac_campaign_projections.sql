-- ============================================================
-- LLMAC ledger: campaign record projections
-- ============================================================
-- Plain DDL only. The MigrationRunner owns transactions.
--
-- Seven INSERT-only projections of the seven sealed campaign records. Each
-- row carries origin_event_digest + ledger_seq like every other projection:
-- the event is the truth, the row is a reading of it that a query can reach.
--
-- No foreign keys between these tables. A campaign record references another
-- by record_digest or by business id, and the referenced record is an event
-- that may be appended in a later transaction; an FK would turn a legal
-- append order into a database error. The orderings that MUST hold are
-- enforced at projection time, where the refusal can name the record.
--
-- Uniqueness is the concept's FINAL key matrix (S2b concept 3.1). Six tables
-- keep exactly one row per business id: a re-seal with identical content is
-- already an event-layer no-op, so a second row at one id could only be a
-- divergent reading of a stable identity, which is an error rather than a
-- lineage. `campaign_handoffs` is the exception and models its lineage
-- explicitly, because a window is re-read by design.
--
-- The F-2 columns (comparability_key, suite_version, task_version,
-- sampling_metadata, aggregation_rule) land as schema now and stay NULL
-- until the methodology that fills them exists. No writer invents them.
-- ============================================================


-- ---------------------------------------------------------- widen the class check
-- `events.event_class` carries a CHECK that enumerates the classes, and SQLite
-- cannot ALTER a CHECK. The usual remedy -- rebuild the table -- is not
-- available here: eight tables carry `REFERENCES events(event_digest)`, the
-- runner opens with foreign_keys ON, and under FK enforcement a RENAME rewrites
-- those child references regardless of legacy_alter_table (verified against
-- SQLite 3.50.4). `PRAGMA foreign_keys` cannot be turned off from inside the
-- runner's transaction, so a rename would leave every child pointing at a table
-- this migration then drops.
--
-- Editing the stored CREATE statement is the documented remedy for a change
-- that alters no on-disk row format: a CHECK is enforced at write time and is
-- not part of the record encoding, so no page is rewritten and no child is
-- touched. The two lines below are the whole change; RESET reloads the schema.
-- Only the class list grows. The operation_id CHECK is copied verbatim and is
-- already correct for the new classes: they are outside the content-identified
-- pair, so it requires the operation_id they carry.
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
                                     ''WINDOW_HANDOFF_SEALED'')),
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
    -- F-2: schema now, methodology backlog. Never written by this AP.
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
    -- F-2: schema now, methodology backlog. Never written by this AP.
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


-- ---------------------------------------------------------- effective views
-- Every authoritative table has one (views.EFFECTIVE_VIEWS derives the names
-- from the table list, and the estate asserts the set exists). These carry the
-- supersession join only: the re-statement clause the 002 views need does not
-- apply here, because each business key is unique by index, so a later row at
-- one identity cannot exist to be preferred.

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


-- The projector now writes seven more tables than it did at version 1.
UPDATE ledger_meta SET value = '2' WHERE key = 'projection_schema_version';
