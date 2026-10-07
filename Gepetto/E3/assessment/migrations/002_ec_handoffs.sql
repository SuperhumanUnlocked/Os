-- BL-157 AP-3A (WO-3A-B): traceability of an adoption ruling handed to EC.
--
-- One row per Registry write that a handoff caused, bound to the ruling it
-- carried out. EC holds no E3 identity (PL ruling), so this table is the only
-- place where "this Registry profile revision came from this ruling" is kept.
-- An UNCHANGED handoff writes nothing to EC and therefore records nothing here.
-- `action` is CREATE (EC `intake`) or UPDATE (EC `intake-update`, the governed
-- update path added in BL-157 AP-3B).

CREATE TABLE ec_handoffs (
    ruling_identity    TEXT NOT NULL REFERENCES adoption_rulings (ruling_identity),
    runtime_profile_id TEXT NOT NULL CHECK (length(runtime_profile_id) > 0),
    profile_revision   TEXT NOT NULL CHECK (length(profile_revision) = 64),
    action             TEXT NOT NULL CHECK (action IN ('CREATE', 'UPDATE')),
    handed_off_at      TEXT NOT NULL,
    PRIMARY KEY (ruling_identity, runtime_profile_id, profile_revision)
);

CREATE INDEX ec_handoffs_by_profile ON ec_handoffs (runtime_profile_id);
