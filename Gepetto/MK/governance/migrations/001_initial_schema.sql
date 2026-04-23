-- MK Governance - initial schema
-- Concept v0.5.1 §3.5 (BL-046 Slice 1 A-2)
--
-- 7-slot client universe (external_1..3, internal_0..3) is Python-enforced
-- via Gepetto.MK.governance.slots; SQLite CHECK IN on client_id not usable
-- because SQLite cannot ALTER CHECK constraints without a full table
-- rebuild (Concept §3.4).

CREATE TABLE clients (
    client_id               TEXT PRIMARY KEY,
    display_name            TEXT,
    client_type             TEXT NOT NULL
                            CHECK (client_type IN ('external', 'internal')),
    visible_in_ui           INTEGER NOT NULL DEFAULT 1
                            CHECK (visible_in_ui IN (0, 1)),

    active_profile_id       TEXT,

    max_lines               INTEGER NOT NULL DEFAULT 0,
    max_bytes               INTEGER NOT NULL DEFAULT 0,
    allow_full_file         INTEGER NOT NULL DEFAULT 0
                            CHECK (allow_full_file IN (0, 1)),

    read_auto_approve       INTEGER NOT NULL DEFAULT 0
                            CHECK (read_auto_approve IN (0, 1)),
    write_auto_approve      INTEGER NOT NULL DEFAULT 0
                            CHECK (write_auto_approve IN (0, 1)),

    ollama_authorized       INTEGER NOT NULL DEFAULT 0,
    worker_authorized       INTEGER NOT NULL DEFAULT 0,
    governance_authorized   INTEGER NOT NULL DEFAULT 0,
    registry_authorized     INTEGER NOT NULL DEFAULT 0,

    description             TEXT,
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL,
    updated_by              TEXT NOT NULL DEFAULT 'system'
);

CREATE INDEX idx_clients_visible ON clients(visible_in_ui) WHERE visible_in_ui = 1;
