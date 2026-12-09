-- BL-158 AP-1 (WO-1-D2, F158-12): a handoff is keyed by its action too.
--
-- Schema 2 keyed ec_handoffs by (ruling, profile, revision). A ruling restored
-- with UPDATE to a revision its CREATE produced is a legitimate second handoff,
-- yet it shared that key, so the second Registry write had no row of its own.
-- The key becomes (ruling, profile, revision, action). Columns, constraints
-- and the index are unchanged; every legacy row is copied byte for byte.
-- SQLite cannot alter a primary key in place: build, copy, drop, rename.
-- Nothing references ec_handoffs, so the rebuild touches no other table.
-- The conflict rule (same key, other handed_off_at) lives in assessment_db.py,
-- the only writer.

CREATE TABLE ec_handoffs_v4 (
    ruling_identity    TEXT NOT NULL REFERENCES adoption_rulings (ruling_identity),
    runtime_profile_id TEXT NOT NULL CHECK (length(runtime_profile_id) > 0),
    profile_revision   TEXT NOT NULL CHECK (length(profile_revision) = 64),
    action             TEXT NOT NULL CHECK (action IN ('CREATE', 'UPDATE')),
    handed_off_at      TEXT NOT NULL,
    PRIMARY KEY (ruling_identity, runtime_profile_id, profile_revision, action)
);

INSERT INTO ec_handoffs_v4 (ruling_identity, runtime_profile_id, profile_revision, action, handed_off_at)
    SELECT ruling_identity, runtime_profile_id, profile_revision, action, handed_off_at FROM ec_handoffs;

DROP TABLE ec_handoffs;

ALTER TABLE ec_handoffs_v4 RENAME TO ec_handoffs;

CREATE INDEX ec_handoffs_by_profile ON ec_handoffs (runtime_profile_id);
