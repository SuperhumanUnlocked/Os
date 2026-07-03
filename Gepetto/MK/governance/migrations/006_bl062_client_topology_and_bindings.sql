-- ============================================================
-- MK Governance: BL-062 client topology + bindings rebuild
-- ============================================================
-- Path X (drop + rebuild). One migration folds every schema
-- change that ALTER cannot express into a single table rebuild,
-- then adds the new client_bindings table.
--
-- clients changes:
--   * DROP ollama_authorized (0 enforcement reads; retired)
--   * DROP allow_full_file    (0 enforcement reads; byte-ceiling
--                              gates whole-reads -- flag was inert)
--   * ADD  CHECK (... IN (0,1)) to the 4 authz flags (parity with
--          the policy flags that already had it)
--   * ADD  client_kind TEXT   (explicit topology kind; no truth
--          hidden in the client_id prefix)
--   * ADD  a row-level CHECK binding client_kind to the client_id
--          prefix (manual-edit-proof: an operator cannot set
--          kind=internal on an 'external_*' id, or vice versa)
--   * ADD  status TEXT        (soft-delete lifecycle: active|inactive)
--
-- client_bindings (new, 1:N per concept 3.2): the per-client
-- network/anchor bindings. binding_kind is constrained to the two
-- ACTIVE modes ONLY -- the reserved crypto kinds (signed_token,
-- hmac) are intentionally NOT permitted here; enabling them later
-- means lifting this CHECK plus a resolver branch (concept 3.3).
--
-- Migration runner contract: plain DDL/DML only -- no
-- BEGIN/COMMIT/ROLLBACK, no PRAGMA, no CREATE TRIGGER. The runner
-- owns the transaction (FK enforcement ON). The rebuild is
-- FK-safe: at this version NO table references clients yet
-- (client_bindings is created AFTER the rename), so the
-- drop/rename orphans nothing.
--
-- SQLite table rebuild (create-new -> copy -> drop -> rename): the
-- only way to drop columns AND add table/column CHECKs in one step.
-- ============================================================

CREATE TABLE clients_new (
    client_id               TEXT PRIMARY KEY,
    display_name            TEXT,
    client_type             TEXT NOT NULL
                            CHECK (client_type IN ('external', 'internal')),
    client_kind             TEXT NOT NULL
                            CHECK (client_kind IN ('internal', 'external')),
    visible_in_ui           INTEGER NOT NULL DEFAULT 1
                            CHECK (visible_in_ui IN (0, 1)),

    max_lines               INTEGER NOT NULL DEFAULT 0,
    max_bytes               INTEGER NOT NULL DEFAULT 0,

    read_auto_approve       INTEGER NOT NULL DEFAULT 0
                            CHECK (read_auto_approve IN (0, 1)),
    write_auto_approve      INTEGER NOT NULL DEFAULT 0
                            CHECK (write_auto_approve IN (0, 1)),

    worker_authorized       INTEGER NOT NULL DEFAULT 0
                            CHECK (worker_authorized IN (0, 1)),
    governance_authorized   INTEGER NOT NULL DEFAULT 0
                            CHECK (governance_authorized IN (0, 1)),
    registry_authorized     INTEGER NOT NULL DEFAULT 0
                            CHECK (registry_authorized IN (0, 1)),

    status                  TEXT NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'inactive')),

    description             TEXT,
    workspace_root          TEXT,
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL,
    updated_by              TEXT NOT NULL DEFAULT 'system',

    -- Prefix <-> kind consistency (manual-edit-proof). ESCAPE '\'
    -- makes '\_' a literal underscore so the check pins the exact
    -- 'internal_' / 'external_' prefix rather than the '_' wildcard.
    CHECK (
        (client_kind = 'internal'
            AND client_id LIKE 'internal\_%' ESCAPE '\')
        OR (client_kind = 'external'
            AND client_id LIKE 'external\_%' ESCAPE '\')
    )
);

INSERT INTO clients_new (
    client_id, display_name, client_type, client_kind, visible_in_ui,
    max_lines, max_bytes, read_auto_approve, write_auto_approve,
    worker_authorized, governance_authorized, registry_authorized,
    status, description, workspace_root, created_at, updated_at, updated_by
)
SELECT
    client_id,
    display_name,
    client_type,
    CASE
        WHEN client_id LIKE 'internal\_%' ESCAPE '\' THEN 'internal'
        ELSE 'external'
    END,
    visible_in_ui,
    max_lines,
    max_bytes,
    read_auto_approve,
    write_auto_approve,
    worker_authorized,
    governance_authorized,
    registry_authorized,
    'active',
    description,
    workspace_root,
    created_at,
    updated_at,
    updated_by
FROM clients;

DROP TABLE clients;

ALTER TABLE clients_new RENAME TO clients;

CREATE INDEX idx_clients_visible ON clients(visible_in_ui) WHERE visible_in_ui = 1;

CREATE TABLE client_bindings (
    client_id       TEXT NOT NULL REFERENCES clients(client_id),
    binding_kind    TEXT NOT NULL
                    CHECK (binding_kind IN ('ip_allowlist', 'process_anchor')),
    binding_value   TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'inactive')),
    PRIMARY KEY (client_id, binding_kind, binding_value)
);

CREATE INDEX idx_client_bindings_client ON client_bindings(client_id);
