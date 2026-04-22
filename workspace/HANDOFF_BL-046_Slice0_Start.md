# Handoff — BL-046 Slice 0 (Persistence Infrastructure Concept)

**Chat:** Start of new chat for BL-046 Slice 0 concept work
**Previous chat:** BL-046 Charter development + rollback from Phase 4.1.1x BL-032
**Date:** 2026-04-20
**Status:** Charter approved and persisted. Stack rolled back to master. Ready for Slice 0 concept work.

---

## Context

**What just happened:**

The previous chat started as an attempt to execute AP-c1d (Router migration) of Phase 4.1.1x Breakout BL-032. During the attempt it became clear that BL-032's approach had fundamental structural issues — the Big-Bang schema migration had left the system in a half-migrated state, and the Router migration exposed deeper architecture weaknesses than a simple mechanical fix could address.

Rather than patching, we did a full architecture reset:

1. **Branch rollback:** Main-Repo switched from `feature/bl-032-source-of-truth` back to `master`. Spark-Repo switched from `feature/bl-032-profile-metadata` back to `main`. Feature branches retained for reference (not deleted).
2. **DB rollback:** The v2 schema DB (registry.db with `profiles` table) was archived as `registry.db.v2-bl-032` and replaced with `registry.db.pre-bl032.bak` (v1 schema, 22 profiles, the pre-BL-032 working state).
3. **Stack verified functional:** All 5 services start, 22 profiles listed correctly, master code and DB are in consistent v1 state.
4. **Charter development:** A full architecture alignment Charter was developed over multiple rounds (v0.1 → v0.6), with three Triangle Review rounds (ChatGPT + Gemini). The Charter absorbs BL-032 and BL-025, partially absorbs BL-041, and adds a Persistence category as response to the DB-mismatch incident encountered during rollback.
5. **BL-046 registered:** The Charter is governing document of new BL-046 "Gepetto Data Architecture Rebuild". BacklogMaster and master.md updated.

**Current Git state:**
- Main-Repo: on `master`, clean, 2 commits ahead of origin (BL-046 Charter + BacklogMaster/master.md updates). Needs push.
- Spark-Repo: on `main`, up-to-date with origin (+25 locally-modified env files, per design).
- Feature branches `feature/bl-032-source-of-truth` (Main) and `feature/bl-032-profile-metadata` (Spark) archived but retained.

**Next pending manual operation:**
- Move `workspace/WP_BL-032.md` to `workspace/Finished/` (was in Mirko's plan, can be done before first commit).

---

## Mission for this chat

**Deliver the Slice 0 concept** for BL-046.

Slice 0 is **Persistence Infrastructure** — the binding precondition before any DB changes can be made (Charter §9). It exists because the rollback exposed that Gepetto has no secured rebuild path for its system databases. Without this concept, the next database change (adding `MK/governance.db` or modifying `EC/registry.db`) carries the same latent operational hazard that almost caused data loss during the rollback.

---

## Binding constraints from the Charter

The concept must respect these (see `workspace/BL-046_Charter.md`, Key Requirement KR-18):

1. **System databases** (MK/governance.db, EC/registry.db) must be reconstructible from Git-versioned sources.
2. **Knowledge databases** (CORDIS, Epoptis DB, etc.) are **out of scope** for this concept — they have their own lifecycle (separate WP).
3. **Data flow is unidirectional** (KR-14): Tooling → DB → Generator → Script. Never backward.
4. **Bootstrap must verify DB is on expected schema** before services start.
5. **Migration paths must be deterministic** — same inputs produce same DB state.

---

## Scope of the Slice 0 concept

Must cover:

| Topic | Question to answer |
|---|---|
| **Migration Runner** | Own minimal solution? Alembic? Something else? |
| **Schema Version Tracking** | `schema_version` table design. Single or per-store? |
| **Seed Source Format** | YAML? JSON? Per-DB directory structure in Git? |
| **Seed Content** | Full data seeds? Or schema-only + separate data migrations? |
| **Bootstrap Logic** | What happens when DB file is missing? When on old schema? When on newer schema? |
| **Start-up Integration** | How does `Start_Gepetto_Workbench.ps1` verify DB state before service launch? |
| **Categorization of Existing DBs** | Identify all system DBs in the codebase today (at minimum: EC registry). Knowledge DBs get a placeholder note only. |
| **Migration of Current State** | How does the existing `registry.db` (v1 schema, 22 profiles) get into the new infrastructure without loss? |
| **Tooling Interface** | CLI commands: `python -m gepetto.persistence migrate up`, `... status`, etc.? |

Must NOT cover (out of scope):

- MK/governance.db schema (that's Slice 1)
- EC/registry.db schema changes (that's Slice 2)
- Generator infrastructure (Slice 3)
- Any DDL beyond what's needed to express the versioning mechanism
- Knowledge databases (own separate WP)

---

## Deliverable

A concept document as chat artifact, structured roughly as:

1. **Context** — why this concept exists (refers to BL-046 Charter §9)
2. **IST Analysis** — what exists today in `Gepetto/EC/registry/` around migration/bootstrap
3. **Design Decisions** — answers to each scope question above
4. **Affected Files** — which files need creation, which modification
5. **Implementation Order** — APs within Slice 0
6. **Testing Approach** — how to verify migration correctness without risking the production DB
7. **Risks & Fallbacks** — what can go wrong and how to recover
8. **Handoff to Slice 1** — what must be true for Slice 1 (MK Governance DB) to proceed

After concept is approved (Triangle Review probably useful — Slice 0 is ARCH-scope), it gets persisted as `workspace/BL-046_Slice0_Concept.md` and implementation begins.

---

## Files to read first

| File | Purpose |
|---|---|
| `workspace/BL-046_Charter.md` | Governing document, all KRs, especially §9 and KR-18 |
| `workspace/master.md` | §3 Golden Paths (for Start_Gepetto_Workbench integration), §6 Current Ops |
| `workspace/Target_Architecture.md` | §5 store ownership constraints |
| `Gepetto/EC/registry/migrate.py` | Existing migration code — starting point for IST analysis |
| `Gepetto/EC/registry/bootstrap.py` | Existing bootstrap code |
| `Gepetto/EC/registry/data/` | Current DB state + backup files, understand filesystem layout |
| `Gepetto/EC/registry/data/backups/` | 221 JSON snapshots — existing audit mechanism, understand if reusable |

---

## Reference state for verification

To confirm the handoff is accurate, the new chat should verify (read-only):

```powershell
cd D:\Lab
git status                      # Should show: on master, 2 commits ahead
git log --oneline -5            # Most recent should be BL-046-related docs updates

cd D:\Lab\Gepetto
.\venv\Scripts\python.exe -m Gepetto.EC.registry.admin list
# Should show: 22 profiles, Schema v1 (model_id, runtime_profile_id fields)
```

```powershell
# DB file state
dir D:\Lab\Gepetto\EC\registry\data\
# Expected: registry.db (v1, active), registry.db.pre-bl032.bak, registry.db.v2-bl-032 (archived)
```

---

## Working preferences (Mirko)

- One step at a time, confirmation between steps
- Charter is binding — reference KRs when making decisions
- Triangle Review for Slice 0 concept is advised (ARCH scope) but Mirko-direct-approval acceptable if concept is uncontentious
- Pytest always with `--basetemp=C:\Temp\pytest-gepetto` (Python 3.14 + Windows workaround)
- Git commits via Mirko, `--no-verify` standard
- Branch strategy for BL-046: one branch per slice, NOT a single long-lived branch (lesson from BL-032)
- Concept-first, code-after — never let concept drift during execution

---

## Out of chat scope

These are NOT for this chat:
- Slice 1 (MK Governance DB) — requires Slice 0 complete
- Slice 2 (EC Schema changes) — requires Slice 0 + Slice 1 complete
- Assessment Center domain placement (separate WP)
- Knowledge DB lifecycle (separate WP)
- BL-041 streaming work (independent, can happen in parallel after Slice 0)

---

**End of handoff.**
