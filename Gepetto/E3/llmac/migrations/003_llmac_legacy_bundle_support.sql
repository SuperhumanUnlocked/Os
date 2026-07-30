-- ============================================================
-- LLMAC ledger: legacy-bundle support
-- ============================================================
-- Plain DDL/DML only. The MigrationRunner owns transactions and
-- rejects BEGIN/COMMIT/ROLLBACK and CREATE TRIGGER.
--
-- Two changes, both forced by pre-ledger evidence:
--
-- 1. A subject whose descriptor cannot be reconstructed. The bundles
--    carry the subject_id but not the fields it was hashed from, and
--    no composition of what they do carry reproduces it. Writing a
--    descriptor anyway would key a row on an identity its own content
--    contradicts, so subject_descriptor becomes nullable and a NULL
--    must say why. There is no descriptor digest column, and none is
--    added: a digest without a descriptor would be the same lie.
--
-- 2. A run that predates campaigns. Its campaign exists only as a
--    directory name, so runs.campaign_id stays NULL and the token is
--    kept as provenance in legacy_campaign_ref -- deliberately no FK,
--    because there is no campaigns row to point at and there will
--    never be one.
--
-- subjects is rebuilt rather than altered: SQLite cannot relax a NOT
-- NULL column in place. The dependent views are dropped first, because
-- ALTER TABLE ... RENAME refuses while a view references a table that
-- the rebuild has already dropped.
-- ============================================================


DROP VIEW subjects_effective;

DROP VIEW runs_effective;


CREATE TABLE subjects_rebuilt (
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

INSERT INTO subjects_rebuilt (
    origin_event_digest, ledger_seq, subject_id, subject_descriptor,
    descriptor_absence_reason, device_id, startup_profile_hash
)
SELECT origin_event_digest, ledger_seq, subject_id, subject_descriptor,
       NULL, device_id, startup_profile_hash
FROM subjects;

DROP TABLE subjects;

ALTER TABLE subjects_rebuilt RENAME TO subjects;

CREATE INDEX idx_subjects_reading ON subjects(subject_id, ledger_seq);

CREATE INDEX idx_subjects_absence ON subjects(descriptor_absence_reason);


ALTER TABLE runs ADD COLUMN legacy_campaign_ref TEXT;

CREATE INDEX idx_runs_legacy_campaign ON runs(legacy_campaign_ref);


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
