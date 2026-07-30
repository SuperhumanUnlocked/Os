-- ============================================================
-- LLMAC ledger: effective-state views
-- ============================================================
-- Plain DDL only; the MigrationRunner owns transactions.
--
-- Two independent things make a reading stale, and both are resolved
-- here rather than in any caller:
--   1. Supersession — the event itself was superseded by a later event
--      that names its digest. events_effective drops those.
--   2. Re-statement — a later effective event stated the same business
--      identity again. The highest ledger_seq per identity wins.
--
-- Superseded rows are never hidden from the base tables: the history is
-- the point. Only these views take a position on what holds now.
-- ============================================================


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


CREATE VIEW runs_effective AS
SELECT p.*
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
