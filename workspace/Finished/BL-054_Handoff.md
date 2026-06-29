# BL-054 — Handoff (Database Resilience & Reconstructability)

**Branch:** `feature/bl-054` · **Updated:** 2026-06-28 · **Purpose:** drop-in entry point for a new
chat. Copy this whole file into the new session. It carries the working rules + the remaining-work
map; the **state SSOT is concept §0** (`workspace/BL-054_Database_Resilience_and_Reconst.md`),
which this points back to rather than duplicating.

---

## Bootstrap (working rules — read first)

- **Repo:** Gepetto OS at `D:\Lab` (Python + SQLite). Active branch `feature/bl-054`.
- **File ops:** ALL reads/writes in `D:\Lab` via **gepetto-access** (`access_read*`, `access_edit`
  with snake_case `old_text`/`new_text`, batch 3–5 edits/call, `access_write` for new files).
  `fs-local` only as fallback. Never use container `create_file` for repo files.
- **`.ps1` / Windows-launched scripts:** keep ASCII-only — `access_edit`/`access_write` can drop the
  UTF-8 BOM, then Windows PowerShell reads the file as ANSI and chokes on Unicode punctuation
  (em-dash, arrow, smart quotes) with a cascading parser error + instant window close. Use `-`/`->`.
- **Git:** **git-local is read-only**; **Mirko executes every commit/push**. Claude supplies a
  ready-to-run `git add` + `git commit --no-verify -m "type(scope): description"` (single line) and
  never asks "shall I commit?".
- **Tests:** Claude **cannot run tests**; Mirko runs + reports. **Commit gate = full suite green**,
  verbatim:
  `.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto`
  (module runs need `$env:PYTHONPATH = "D:\Lab"`).
- **Mirko does not read code** → describe at behavior level, no diffs/code dumps in chat.
- **Language:** German prose in chat; English in code, commits, docs.
- **Triangle:** for ARCH/CROSS decisions Claude writes a complete standalone response (IST, options,
  consequences, stance, probe); Mirko relays verbatim to ChatGPT/Gemini. They read code, Mirko cannot.
- **AP rhythm:** mini-IST (read-only) → hard stop (findings + stance + open decisions) → Triangle
  where ARCH/CROSS → edits → full suite → commit. **σ-Pivot:** no infrastructure without an active
  consumer in the same commit.
- **Proactive pushback wanted** when a premise is wrong, even after a stated decision.
- **Blast radius is undercounted:** grep repo-wide before touching a shared primitive; the guard/test
  itself is the verifier, not a truncated grep (A2 lesson: grep missed a call site the guard caught).
- **SSOT docs:** `workspace/BacklogMaster.md`, `workspace/master.md`,
  `workspace/BL-054_Database_Resilience_and_Reconst.md` (**§0 = current state**).

---

## BL-054 status (one line + pointer)

**Green & committed:** L0 identity · L1 seed + structural export gate · snapshot primitive · L2
detection (`classify`) · L3 repair (`recover` CLI, Option A exact-version restore) · resilience policy
· A1 policy-disposition fix · **B2** (preflight boot automat) · **A3** (manual `snapshot --db`
producer) · **A2** (registry write-surface guard + seed-refresh contract) · **B3** (curation-event
auto-snapshot producer). **Authoritative current
state: concept §0** — do not restate it elsewhere. BL-054 closes **complete**, single `--no-ff` merge,
only when the whole chain is green.

**Split to BL-079** (depends BL-062, IDEA): owner-semantic **detectors** — `cross_db_fk`,
`required-singletons`, `data_drift`, `owner-invariants`. Not BL-054 work.

**Remaining in BL-054:** **B4** (restore-then-migrate, deferred) · **AP-7** (close).

---

## B3 — DONE (automatic snapshot producer) — full detail in concept §0

> Implemented as B3-1…B3-3b (all committed). The bullets below are the locked decisions as built;
> the authoritative current-state summary is **concept §0**. Kept here as decision history.

Constraint (FROZEN, do not relitigate): auto-snapshot only off an *intended* curation write, never
off detection; unexpected drift = fail-closed ("poisoning the well"). The producer's `classify`-gate
already enforces this (snapshots only an OK DB).

- **Trigger = curation-event ONLY.** Periodic **deferred indefinitely** (no scheduler exists in the
  repo; net-new infra, σ-Pivot violation; marginal value for a single-operator write-sparse system).
- **Granularity = tight allowlist** (not "all durable-curated"). "In a snapshot" ≠ "triggers a
  snapshot": a full-DB snapshot captures ui_values anyway; that doesn't justify a snapshot per tweak.
  - **registry triggers:** `add_instance`, `delete_instance`, `import_instances`, `update_instance`
    (it already bars `runtime_status`, so every `update_instance` is a real profile edit).
  - **registry does NOT trigger:** `update_status`, `update_runtime_ui_values`, `update_runtime_bounds`.
  - **governance triggers:** `set_approval`, `set_limits`, `set_authz_flag`, `set_workspace_root`.
  - **governance does NOT trigger:** `set_display_name`.
- **Coalesce = stateless leading-skip**, `tag="auto"` only: if the latest `auto` snapshot of this DB
  is younger than the window (default **~2 min**, one constant, policy-capable later) → skip + log.
  No timer/thread/queue. Honest property: snapshots the state at the **first** event of a window, not
  the burst end; a 20-client script → one auto-snapshot after #1, the rest land at the next trigger
  post-window. Acceptable — the live DB has the truth; the **precise** post-session restore point is
  the manual `snapshot --db` (A3). Auto = *rolling recent restore point*, not "capture every change".
- **Retention = separate per tag.** Auto pruning must **never** purge `manual` / `pre_migration` /
  `preserve` snapshots. Hard floor: auto-pruning deletes only `auto`. Concrete keep-N is an impl
  sub-decision (lean: `manual`/`pre_migration` generous + rare + precious; `auto` moderate).
- **Producer contract:** extract `produce_validated_snapshot(spec, *, tag, reason, keep) -> Path|None`
  from `cmd_snapshot`, same classify-gate. A3's `cmd_snapshot` becomes its first consumer
  (`tag="manual"`); B3 hooks call it (`tag="auto"`). No duplication.
- **Failure = best-effort but visible:** snapshot failure never fails the curation write, never
  raises; logged clearly (mirrors `RegistryTooling._auto_export`). Future Epoptis material.
- **Pre vs post:** B3 = **post-success current-state** restore point. The existing pre-destructive
  JSON `_auto_export` (delete/import) stays separate — do not merge the two semantics.
- **Host→persistence direction confirmed:** trigger host-owned (write facades), mechanism
  persistence-owned (`produce_validated_snapshot`). persistence stays semantics-blind.
- **Frozen principle verified:** a semantically-bad-but-structurally-valid operator write is NOT
  corruption; `classify=OK` is correct; the auto-snapshot is exactly the rollback point *before* the
  next mistake. classify stays the golden arbiter (struct/version/identity, not semantic truth).

### B3 implementation AP-structure (3 clean commits, in order)

1. **B3-1 (refactor):** extract `produce_validated_snapshot` from `cmd_snapshot`; classify-gate kept;
   `cmd_snapshot` rewired as consumer (`tag="manual"`). Behavior-preserving → A3 tests stay green +
   new producer unit tests. σ-clean (consumer in same commit).
2. **B3-2 (fix, ⚠ shared primitive):** make `snapshot.py::_prune` **tag-aware** (keep-N per tag, not a
   shared pot). Blast radius touches `pre_migration`/`manual`/`preserve` → repo-wide grep + full
   suite. Tests: auto-pruning never deletes a foreign tag.
3. **B3-3 (feature):** coalesce (leading-skip, `tag="auto"`) in the producer + curation-event hooks in
   `RegistryTooling` (add/delete/import/update_instance) and `MK/governance/tooling.py`
   (approval/limits/authz/workspace_root), best-effort + visible log. σ-consumer = recover's snapshot
   precedence (live). Tests per trigger-site + non-trigger sites + coalesce + failure-log.
4. Concept §0 B3 → done; resolve the pre-close checklist (curation-event resolved, periodic deferred)
   — folded into B3-3 or AP-7.

### B3 impl-time open sub-decisions (settle during build, no Triangle needed)

- Concrete keep-N per tag (e.g. `manual`=3, `pre_migration`=5, `auto`=5 — confirm).
- Exact coalesce window value (~2 min default).
- Where `reason` lands (snapshot filename component vs log only).
- Hook needs the DbSpec from the persistence `DEFAULT_DB_REGISTRY` at the write-facade site —
  confirm the import direction (EC/MK facade → persistence producer) reads cleanly.

---

## Remaining after B3

- **B4 — restore-then-migrate (deferred).** Relax exact-version so a `snapshot_version < expected`
  candidate is restored then migrated forward? Needs two safeguards first: snapshot-age transparency,
  and a precedence rule vs. the committed seed (weeks-old migrated snapshot vs. recent seed — which
  wins?). Currently Option A (exact-version) holds.
- **A5 / AP-7 — close / merge.** Golden-path docs, consolidated live-smoke, reconcile concept §1–§13
  prose with §0, fold the frozen snapshot-trigger principle into the concept, single `--no-ff` merge.
  Only when the whole chain is green.

---

## Disposable chat artifacts (dissolve at AP-7, do not dock as permanent docs)

- `workspace/BL-054_Triangle_B3_Auto-Snapshot-Producer.md` — the B3 Triangle relay doc; its outcome
  is captured above + will go to concept §0. Delete at AP-7.

---

## Process / next concrete step

1. **B3** in order B3-1 → B3-2 → B3-3 (each: mini-IST → edits → full suite → commit). B3-2 before the
   hooks, else the first auto-snapshot fills the shared retention pot.
2. **B4** decision (enable restore-then-migrate or keep deferred) — likely AP-7-adjacent.
3. **AP-7 close:** golden path, consolidated live-smoke, §1–§13 reconcile, `--no-ff` merge.

**Next concrete step:** B3-1 — mini-IST on `cmd_snapshot` (Claude-authored, so short), then extract
`produce_validated_snapshot`.
