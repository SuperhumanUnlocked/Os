-- ============================================================
-- LLMAC ledger: catalog read view
-- ============================================================
-- Plain DDL only. The MigrationRunner owns transactions.
--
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
-- ============================================================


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
