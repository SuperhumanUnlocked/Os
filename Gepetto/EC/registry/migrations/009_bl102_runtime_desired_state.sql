-- ============================================================
-- S0 Registry: BL-102 AP-1 — Ollama desired-state table
-- ============================================================
-- Additive migration. Creates ``runtime_desired_state``, an
-- EC-owned Operational table that records the operator's desired
-- lifecycle intent for the Ollama daemon (the UI start/stop
-- buttons). S2 (router) is the sole writer; the accessor is
-- Gepetto/EC/registry/ollama_desired_state_store.py.
--
-- Why a new table (not runtime_instances):
--   Ollama is the Agent2-proxied daemon lane and is deliberately
--   NOT modelled in runtime_instances (see migration 008, which
--   deleted the orphan Ollama rows). runtime_instances holds
--   Worker-Bee-bound profiles with a full lifecycle state machine;
--   Ollama has neither. Desired-state is a single transient flag,
--   so it gets its own tiny table rather than reviving Ollama rows.
--
-- Baseline / recovery classification (INTENTIONAL):
--   This table is classified transient-runtime in
--   Gepetto/EC/registry/classification_manifest.yaml, all three
--   columns runtime-never-seed. It is therefore deliberately NOT
--   part of the curated git baseline: desired-state is transient
--   operator intent, not portable curated config. After a DB
--   reconstruction the table exists (this migration runs) but is
--   empty; the accessor reads an absent row as the fail-loud
--   default 'running'. That default is the whole point of excluding
--   it from the baseline.
--
-- desired value set is CLOSED to {'running','stopped'} by the CHECK
-- constraint. The accessor also enforces it in Python (defence in
-- depth); a value outside the set is a programming error.
--
-- Migration runner contract:
--   The Gepetto persistence MigrationRunner owns transactions and
--   FK pragmas. This file therefore contains plain DDL only -- no
--   BEGIN/COMMIT/ROLLBACK, no PRAGMA foreign_keys, no CREATE
--   TRIGGER. See Gepetto/persistence/runner.py docstring
--   "Migration format restrictions".
--
-- Concept reference: workspace BL-102 concept, AP-1.
-- ============================================================

CREATE TABLE runtime_desired_state (
    runtime_id TEXT PRIMARY KEY,
    desired    TEXT NOT NULL CHECK (desired IN ('running', 'stopped')),
    updated_at TEXT NOT NULL
);
