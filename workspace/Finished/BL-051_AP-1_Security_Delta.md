# BL-051 AP-1 — Security-Delta-Matrix

**Date:** 2026-05-02
**Branch:** `feature/bl-051-governance-workspace-runtime`
**Concept Reference:** v0.8.3 §4 AP-1 (Operator Output Requirement)
**Lifecycle Stage:** Pre-Commit / Pre-Live-Migration

---

## Purpose

This document is the AP-1-required Security-Delta-Matrix per Concept
v0.8.3 §4 AP-1 ("AP-1 Output: Security-Delta-Matrix"). It documents
exactly what changes for each occupied client slot when the BL-051
Migration 003 schema addition lands and the pre-fill helper applies
the legacy global `workspace.root` value as a per-client boundary.

This is a Review Artifact, not a Schema Artifact — it lives as a
Markdown file in `workspace/` rather than a SQL comment so it can
carry tabular data and reasoning. It remains in place until AP-14
(BL-051 closure), at which point it is either archived to `Finished/`
or absorbed into the closure documentation.

---

## Scope

The matrix covers the four occupied slots only:

- `external_1` (Claude)
- `external_2` (ChatGPT)
- `internal_0` (Gepetto_UI)
- `internal_2` (Spark)

The three reserved slots (`external_3`, `internal_1`, `internal_3`)
have `display_name IS NULL` and are excluded from pre-fill by design.
They retain `workspace_root = NULL`, which AP-6 will interpret as
"no workspace assigned for client → no access" via the upcoming
`check_access` Step 0 enforcement.

---

## Pre-AP-1 State

Before Migration 003:

- `governance.db.clients` has **no** `workspace_root` column.
- The single global value lives in `service.yaml.workspace.root`,
  resolved by `AccessService.__init__` with optional ENV override
  (`GEPETTO_WORKSPACE_ROOT`). The currently configured value is
  `D:\Lab`.
- Every client uses this single global root; there is no per-client
  filesystem boundary.

---

## Post-AP-1 State

After Migration 003 + pre-fill apply (`pre-fill-workspace-root-bl051
--apply`):

- `governance.db.clients` has a new `workspace_root TEXT NULL` column.
- All four occupied slots carry `workspace_root = 'D:\Lab'`
  (the legacy global value).
- All three reserved slots carry `workspace_root = NULL`.
- `service.yaml.workspace.root` is **still authoritative for runtime
  filesystem access** until AP-6 lands. AP-1 is purely additive: the
  new column exists but no consumer reads it yet. AP-6 introduces
  the `check_access` Step 0 path-level enforcement; AP-11d retires
  the global value.

---

## Per-Client Delta

Columns:

- **Vorher Reads erlaubt** — what the client could read before AP-1.
- **Vorher Writes erlaubt** — what the client could write before AP-1.
- **Nachher Root** — value written by pre-fill apply.
- **Nachher auto-approvals** — Trust flags after AP-1
  (`read_auto_approve / write_auto_approve / allow_full_file`).
- **Delta** — net change in client capability, expressed as a
  one-word verdict.

| Client | Vorher Reads erlaubt | Vorher Writes erlaubt | Nachher Root | Nachher auto-approvals | Delta |
|---|---|---|---|---|---|
| external_1 (Claude) | global root `D:\Lab`, read=auto | global root `D:\Lab`, write=auto, allow_full_file | `D:\Lab` | read=1, write=1, allow_full_file=1 | none |
| external_2 (ChatGPT) | global root `D:\Lab`, read=require | global root `D:\Lab`, write=require, allow_full_file | `D:\Lab` | read=0, write=0, allow_full_file=1 | none |
| internal_0 (Gepetto_UI) | global root `D:\Lab`, read=auto | global root `D:\Lab`, write=require, allow_full_file | `D:\Lab` | read=1, write=0, allow_full_file=1 | none |
| internal_2 (Spark) | global root `D:\Lab`, read=auto | global root `D:\Lab`, write=require, allow_full_file | `D:\Lab` | read=1, write=0, allow_full_file=1 | none |

---

## Delta Reasoning

For every occupied slot, the post-AP-1 root value (`D:\Lab`) is
identical to the pre-AP-1 effective root (the global value). Trust
flags (`read_auto_approve`, `write_auto_approve`, `allow_full_file`)
are not touched by AP-1.

Therefore:

- **No client gains read access to anything new.**
- **No client gains write access to anything new.**
- **No client loses any access it currently has.**
- **No cross-client privilege change occurs.**

AP-1 is correctly classified as a non-disruptive additive migration:
it introduces a new boundary mechanism without changing observable
client behaviour. The boundary mechanism becomes operationally
relevant only when AP-6 lands (`check_access` Step 0 enforcement)
and AP-11d retires the global value.

Engere per-client roots (e.g. constraining `external_2` to a
narrower subdirectory) are explicitly out of scope for AP-1. They
become available via `set_workspace_root` after AP-6 establishes
the consumption surface, with operator-driven session invalidation
and change-preview workflow.

---

## Acceptance Criteria

This matrix is acceptable for AP-1 if every row reads `Delta: none`.
Any row reading `write erweitert` or `read erweitert` would require
either narrowing the pre-fill value for that slot or operator
acknowledgement before commit.

**Verdict:** All four rows show `Delta: none`. Matrix is acceptable
for AP-1 commit.

---

## Lifecycle

| Stage | Action |
|---|---|
| AP-1 | This file is created and lives in `workspace/`. |
| AP-2 to AP-13 | This file remains read-only reference material. |
| AP-14 (BL-051 Closure) | This file is either moved to `Finished/BL-051_AP-1_Security_Delta.md` or absorbed into the BL-051 closure summary in `BL-051_Concept.md` v1.0. |
