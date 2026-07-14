# BL-115 — DependsOn β+ Header Policy — Concept

**Version:** v0.1 · **Date:** 2026-07-14

## Premises (read first)
- **AI-for-AI.** Concept + handoff written by AI for AI (implementer = Claude Code for AP-1/AP-2/AP-3; Chat direct only for AP-4 trivial one-liner). Token-efficient, precise.
- **Delegation model.** Chat = PM/architect/reviewer. Every implementation AP is delegated to Claude Code via a WO (§10). Only strictly trivial doc adjustments (≤30 LOC / one file / clear pattern per master.md §Roles) may be Chat direct — in this BL, ONLY AP-4's one-line `master.md` §6 Last-Completed addition qualifies. AP-1 (docs at 8 sites across two files) → WO. AP-2 (mechanical sweep, ~40 files) → WO. AP-3 → WO iff non-empty.
- **Artifact lifecycle.** This concept persisted to `workspace/` after Mirko approval (Triangle skipped by operator authority; ChatGPT reviewed β+ policy 2026-07-14, convergent with Chat). §9 persists; WOs (§10) live as separate chat artifacts.
- **Cold-start contract.** A fresh chat implements from this doc alone. Frozen IST §2; closed decisions §4.
- **Operating constraints.** Docs + header-comment edits only. No runtime services affected. Vacuous liveness — nothing runs during a header sweep.
- **Scope is renegotiable.** §8 deferrals reopen on new info.

**Glossary:** V1.4 = current header spec (`workspace/Header_Template.md`). β+ = the policy decided in §4 (versionless for pip/npm/nuget; optional functional `@constraint` for service only). SSOT = single source of truth. World-1 = `D:\Lab` (Windows). World-2 = `Gepetto/EC/device_agents/` (Spark).

---

## 1. Context

BL-114 close-out (2026-07-14) surfaced ~40 files with stale `pip:<name>@<version>` tags in V1.4 headers (fastapi/uvicorn/httpx/pydantic), lagging the all-latest uv-resolved environment. Investigation found two diseases: (a) the V1.4 spec sanctions exact version pins that inevitably rot when lockfiles bump — a third mirror of information that `pyproject.toml` + `uv.lock` already own; (b) the spec's "CI Validation" section and multiple in-body claims (`Enforced by build_structurizr_map.py`, Tool section) reference parser/tooling that is archived in `Z_Archiv/tools_legacy/` or was never built — the enforcement claim is aspirational, not real. BL-115 corrects both: a normative policy shift (β+ — two semantic classes for `DependsOn`), a coherent honest-enforcement rewrite of Header_Template.md, and a codebase-wide sweep to align headers with the new norm.

**In scope:** V1.4 `DependsOn` semantics + grammar; codebase-wide header sweep (pip/npm/nuget suffixes stripped; service classified per entry); coherent Header_Template.md correction covering all false-enforcement sites (not only DependsOn); BL-001 andock as reopen-trigger against future drift.

---

## 2. IST — frozen ground truth (live-verified 2026-07-14 by Chat via gepetto-access; do not re-scan)

- **2.1 Stale pip: tag inventory (BL-114 audit, unchanged 2026-07-14; ~40 files).** Distinct stale pins: `pip:fastapi@0.104.1` (~20 files: M2/router/workerbee/file_service/tests); `pip:fastapi@0.138.2` (`http_common.py`, `http_endpoints_fileops.py`, `test_bounds.py`, `test_http_adapter.py`); `pip:uvicorn@0.24.0` (`M2/service.py`, `workerbee/__init__.py`, `workerbee/http_adapter.py`, `router/__init__.py`, `router/service.py`, `file_service/adapters/http_adapter.py`); `pip:httpx@0.27.0` / `@0.25.0` (workerbee, `router/api`+`core`, `M2/flow`, tests); `pip:pydantic@2.5.0` / `@2.5.3` / `@2` (`router/config`+`api`, `device_agents/app/*`, `file_service` ops_clients, `registry/tooling.py`). Live env (post-BL-111): fastapi 0.139.0, uvicorn 0.51.0, httpx 0.28.1, pydantic 2.13.4. Range-form tags (`pip:pydantic@>=2.0,<3.0`) are semantically satisfied but syntactically also violate β+ (still `@…`) — swept.
- **2.2 Codebase already mixed β+ / legacy.** Multiple files ship the versionless form: `Gepetto/EC/device_agents/app/main.py:24-26` (`pip:fastapi`, `pip:uvicorn`); test headers `test_adapter_parity.py:26`, `test_capability_manifest.py:28`, `test_governance_diagnostics.py:25`, `test_tool_catalog.py:26`, `test_tool_failure_contract.py:24` (`pip:pytest`). Coexistence pre-existing, unchallenged. Norm broken by the codebase itself before BL-115 opens it.
- **2.3 No active parser or DependsOn consumer.** Grep 2026-07-14: `"DependsOn"` in `*.py` returns only header comments themselves; `Header_Standard` idem; `header_parser` string exists only in `Z_Archiv/_legacy_gepetto_2.21/cordis/tools/header_parser.py` — and that legacy parser only validates that `Calls`/`DependsOn` are lists; it never splits on `@`, never references `pip:`. `build_structurizr_map.py` exists only in `Z_Archiv/tools_legacy/`. `observed_from_headers.py` and `drift_compare.py` do not exist anywhere. **Consequence: the sweep cannot break any parser or CI check because none reads `DependsOn`.** This is Fall A per the ChatGPT round.
- **2.4 Header_Template.md — sites needing change (line-hints; verify at edit time):**
  - **L44** — Rules `DependsOn` line: single-form grammar `(pip/npm/nuget/service:name@version)` sanctions the suffix universally.
  - **L45** — Rules `Calls` line: `Enforced by build_structurizr_map.py` — **false** (archived).
  - **L74–90** — Appendix Tools section: lists `build_structurizr_map.py`, `drift_compare.py`, `observed_from_headers.py` as active — all archived or absent.
  - **L215** — Calls Format section: `**Validation:** Enforced by build_structurizr_map.py` — **false**, same disease as L45.
  - **L237–267** — DependsOn Format section: single-form grammar + example block. Full rewrite for β+ two-tier.
  - **L278** — CI Validation rule #12: `type:name@version (only pip/npm/nuget/service)`. Section header `## CI Validation Rules` misleading.
  - **L366** — Complete Example: `pip:fastapi@0.104.1` (stale + non-β+) + `service:PowerShell.7.4+` (non-`@` dot-notation, violates own claimed grammar).
  - **L420–425** — V1.4 Migration section: needs β+ migration entry.
- **2.5 Template internal inconsistency (pre-existing).** L237 declares grammar `<type>:<name>@<version>` as required; L243 example `service:Ollama.Server` has no `@` and no version; L366 example `service:PowerShell.7.4+` uses dot-notation not `@`. The template violates its own claimed norm in its own examples. This is not a BL-115 finding; it is a symptom of the aspirational-not-enforced state.

---

## 3. Design

**β+ — two semantic classes for `DependsOn`.**

*Package-manager types (`pip` / `npm` / `nuget`)* are lockfile-backed. `pyproject.toml` / `package-lock.json` / `.csproj` own the *permitted constraint*; `uv.lock` / `package-lock.json` own the *resolved version*. A header-side version is a third mirror → forbidden. Grammar: `<type>:<name>`. No suffix in any form (exact, floor, range).

*Service type* carries a runtime **compatibility contract**, not a lockfile resolution. `service:PowerShell@>=7.4` means "this file uses a 7.4+ language/API feature" — semantic, provable at edit time. `@constraint` is *optional* and only appears when a functional requirement is provable; it MUST NOT mirror the observed/installed version. Grammar: `service:<name>[@<constraint>]`.

**Section rename `CI Validation Rules` → `Normative Validation Rules` + explicit enforcement-status paragraph.** The rules stay binding; the enforcement claim becomes honest. Three separated layers: norm binding · current control = review + BL-115 sweep gates · future control = BL-001 (Epoptis self-inventory) or replacement tooling.

**Broad Header_Template.md scope.** The false-enforcement disease sits at ≥3 sites (L45 Calls, L74–90 Tools, L215 Calls Validation) plus the DependsOn one. Fixing only DependsOn leaves neighbours as gleiche Lüge. Per master.md Stray-Find Cascade point 2 (in-flight AP touches same file + same disease-family → fix inline), all three sites are corrected in AP-1 with the same enforcement-status wording. Coherent template after BL-115 vs. one honest section next to two lies.

**BL-001 andock as reopen-trigger.** BL-001 (Epoptis) already carries `NEEDS-EPOPTIS-CONTRACT` and static self-inventory as open work. β+ enforcement is a natural input to Epoptis's future header parser. A 3-line andock on the BL-001 detail card prevents post-sweep drift without a new BL.

**No transitional parser.** Per §2.3 Fall A: there is no parser. ChatGPT's proposed transitional-parser AP would be built for one-time use and discarded — sinnlos. Sweep proceeds directly.

---

## 4. Decisions

| Decision | Rationale |
|---|---|
| **Policy = β+** (pip/npm/nuget versionless; service `@constraint` optional and functional-only) | Two-tier is the honest cut. α (pip-only) too narrow — npm/nuget same disease. γ (all-four versionless) discards semantic constraints without a replacement store. pyproject/lockfile SSOT for package versions; service is a compatibility contract, not a mirror. |
| **Section rename `CI Validation` → `Normative Validation Rules` + enforcement-status paragraph** | "CI Validation" without CI is a false factual claim. "Documentation-only" (earlier Chat draft) understates — the rule is binding for reviews + sweeps. Three-layer separation: norm · current control · future control. |
| **Broad Header_Template.md scope** (fix L45 + L74–90 + L215 alongside DependsOn) | Master.md Stray-Find Cascade point 2. Same file, same disease-family, one Reviewer-pass instead of two. Cheap now, expensive later. Adds ~10 LOC to AP-1. |
| **BL-001 andock, not new BL** | Enforcement-Werkzeug ist ohnehin ein Epoptis-Kind (static self-inventory slot already open). Eigener BL wäre Duplikat. |
| **No transitional parser AP** | Fall A (§2.3). Transitional parser would exist to bridge a nonexistent enforcement gap — sinnlos. |
| **Range-form tags (`pip:pydantic@>=2.0,<3.0`) also swept** | Grammar is `<type>:<name>`, not "no exact version". Any `@…` is a mirror of pyproject constraint. Consistency > selective preservation. |

**Deliberate — do not reopen absent new info:**
- Broad Header_Template.md scope. Do not narrow back to DependsOn-only "for smaller AP-1".
- No transitional parser. Do not re-add complexity that has no consumer.
- BL-001 andock over new BL. Do not spawn a duplicate.

---

## 5. Affected Files

| File | Repo | Change | ~Lines |
|---|---|---|---|
| `workspace/Header_Template.md` | Gepetto | AP-1 (via WO): β+ grammar (L44 + L237–267 + L366), section rename + enforcement paragraph (L278), false-enforcement corrections (L45, L74–90, L215), migration entry (L420–425) | ~35 |
| `workspace/BacklogMaster.md` | Gepetto | AP-1 (via WO): BL-001 detail-card andock (one new bullet, ~3 lines) | ~3 |
| **Codebase header comments across ~40 files** in `Gepetto/**` (World-1 + World-2) | Gepetto | AP-2: `pip/npm/nuget:<name>@<tail>` → `<name>`; `service:` per-entry classification | ~1–4 per file |
| `workspace/master.md` | Gepetto | AP-4: §6 Last Completed update | ~1 |

---

## 6. Work Packages

**Definition of done (per AP → BL):** no dead code (n/a here — header-comment edits only); comments AI-optimized per master.md §Comment Rule (also n/a — we're editing V1.4 header blocks, which are structured machine-orientation and exempt from the comment cull). BL ends with a codebase whose headers reflect β+ uniformly and a Header_Template.md that is coherent throughout.

| AP | Title | Content | Commit |
|----|-------|---------|--------|
| **AP-0** | Branch | `feature/bl-115-depends-on-beta` from `master` | — |
| **AP-1** | β+ policy + honest enforcement (docs) | WO to Claude Code (§10). Fenced to `workspace/Header_Template.md` (8 sites per §2.4) + `workspace/BacklogMaster.md` (BL-001 andock). WO mandates IST-verify each line-hint before edit. Golden Path green (docs only — should be unaffected). | `docs(headers): β+ policy + honest enforcement status + BL-001 andock (BL-115)` |
| **AP-2** | Codebase sweep | WO to Claude Code (§10). Mechanical `pip/npm/nuget:<name>@<tail>` strip; per-entry `service:` classification with justification report; STOP-and-report on `service:X.<version>` dot-notation outside Header_Template.md. Non-header lines byte-identical. Golden Path green. | `chore(headers): β+ sweep — strip pip/npm/nuget version suffixes; classify service constraints (BL-115)` |
| **AP-3** | Findings Collector | Triage anything CC surfaced in AP-2 (dead pip deps not in pyproject, unexpected non-pip `@`-tags, service dot-notation edge cases). Small fixes inline; large → BL-001 andock or new card per master.md Stray-Find Cascade. Golden Path green. | `chore(headers): BL-115 findings cleanup` *(commit only if non-empty)* |
| **AP-4** | Docs + Merge | master.md §6 Last Completed update; `--no-ff` merge to master; tag `bl-115-depends-on-beta`. | `docs: BL-115 complete` |

**AP-2 mechanical detail (WO scope in §10):** fenced to header blocks only; `pip/npm/nuget:<name>@<tail>` regex-strip (tail up to quote/space/comma/bracket/EOL/YAML-scalar-end; quoting preserved byte-for-byte). `service:` per-entry: (a) `<name>` no `@` → leave; (b) `<name>@<constraint>` → leave, require justification entry in report (functional not observational); (c) `<name>.<version>` dot-notation → STOP the sweep, report, wait for Chat. Non-header lines byte-identical (verify via scoped diff before commit). `uv.lock` + both `pyproject.toml` files unchanged. Post-sweep grep `(pip|npm|nuget):[A-Za-z0-9_.-]+@` = 0.

---

## 7. Testing

**Golden-Path suite** (commit gate per AP): `cd D:\Lab; uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto`. Expected: 3070 passed + 1 skipped under Admin PowerShell (temp-cleanup). Standard-Umgebung: 3067 passed + 4 skipped acceptable.

**Automated / simulated tests:** none new. Non-code change (header comments only); no parser to test against. Suite green is proxy — if a header-comment edit accidentally hit code semantics, the suite breaks.

**Manual verification (post-AP-2):**
- Repo grep `git grep -nE '(pip|npm|nuget):[A-Za-z0-9_.-]+@' -- '*.py' '*.md' '*.yaml' '*.yml' '*.sh' '*.ps1' '*.cmd'` returns empty.
- CC's service-constraint justification list reviewed by Chat/Mirko.
- Every remaining `pip/npm/nuget:<name>` must be declared in `pyproject.toml` (World-1) or `Gepetto/EC/device_agents/pyproject.toml` (World-2). CC delivers the mapping check.
- `git diff <branch-start>..HEAD -- uv.lock pyproject.toml Gepetto/EC/device_agents/pyproject.toml` empty.

---

## 8. Deferred (renegotiable)

- **Automated β+ validation** → BL-001 (Epoptis static self-inventory / event-contract slice) or a replacement for `build_structurizr_map.py`. Trigger: BL-001 Slice pulls, or someone builds a live header-parser replacement. Andocked in BL-001 detail card by AP-1.
- **False-enforcement claims OUTSIDE Header_Template.md.** IST 2026-07-14 found none — if CC surfaces some during AP-2 (unlikely; V1.4 enforcement claims live in the template), decide via AP-3 Findings.
- **npm / nuget-specific header cleanup.** Current IST found no `npm:` or `nuget:` headers (only `pip:` and `service:`). Grammar defined for future; if CC finds any in AP-2, sweep per β+.
- **`service:` entries that turn out observational** (e.g. `service:X@1.2.3` where 1.2.3 is "the version I have installed" not "the minimum I need"). CC reports in AP-2 justification table; Chat decides case-by-case: keep (if functional) or drop suffix (if observational).

---

## 9. Handoff (cold-start contract)

- **Status:** approved by Mirko 2026-07-14 (ChatGPT reviewed β+ policy convergently; Triangle skipped by operator authority). Blockers for AP-1: none.
- **What is decided (do not reopen):** §4. Watch: (a) broad Header_Template.md scope — do not narrow to DependsOn-only; (b) no transitional parser — do not re-add; (c) BL-001 andock, not new BL.
- **What is frozen ground truth (do not re-scan):** §2 IST — parser absence, mixed-state pre-existence, template L-line inventory, BL-114 audit inventory. Chat verified 2026-07-14 via read-only `gepetto-access:access_search_content` + `access_read` runs.
- **What is open:** none for AP-1. For AP-2: whether CC will surface `service:` dot-notation entries outside Header_Template.md — the STOP-and-report gate fires; Chat decides per entry.
- **What comes next:** AP-1 (WO to Claude Code — docs edits at 8 sites per §2.4 + BacklogMaster.md BL-001 andock).
- **Sequencing:** AP-0 branch → AP-1 docs → AP-2 sweep WO → AP-3 findings (if any) → AP-4 close. Golden-Path gate per AP. Mirko runs all git.
- **Baseline:** 3070 passed + 1 skipped (per master.md §6, after BL-111 close; BL-114 kept-on-master items — cwd fix, bench harness — do not change the count). Branch `feature/bl-115-depends-on-beta` cut from current master.
- **Reference files:** this concept; `workspace/master.md` §2 (Roles) + §5 (Concept Master); `workspace/DevelopmentconceptMaster.md`; `workspace/BacklogMaster.md` BL-115 + BL-001 detail cards; `workspace/Header_Template.md`.

### Breakout sessions
None planned. If AP-2's STOP-gate fires on a hard-to-classify `service:` entry, an inline judgment call is expected, not a full breakout.

---

## 10. Work Orders (chat → Claude Code)

- **AP-0** — no WO (Chat gives git branch command; Mirko runs).
- **AP-1** — one docs WO, delivered as separate chat artifact when AP-0 closes. Coverage: fenced to `workspace/Header_Template.md` + `workspace/BacklogMaster.md`; explicit per-site edit list referencing §2.4 (WO mandates IST-verify each line-hint via `gepetto-access` before edit — line-hints may have drifted); BL-001 andock text; acceptance = Golden Path green (docs only) + repo-wide grep sanity that `pip:*@*` count is unchanged (this AP is docs only, not sweep). Approx. 3–4 KiB. References §2.4 (IST) + §3 (design) — does not restate.
- **AP-2** — one implementation WO, delivered as separate chat artifact when AP-1 closes. Coverage: fenced to header blocks; regex sweep for pip/npm/nuget; per-entry service classification with justification report; STOP-and-report on `service:X.<version>` dot-notation; Golden-Path acceptance; ready-to-run git commands. Approx. 3.5 KiB. References this concept §2.4 (IST), §3 (design), §6 (AP-2 mechanical detail) — does not restate.
- **AP-3** — Findings-Collector WO only if AP-2 delivers non-empty findings. Otherwise skipped, note in AP-4 commit.
- **AP-4** — no WO (Chat direct: one-line addition to `workspace/master.md` §6 Last-Completed entry, invokes trivial-edit exception per master.md §Roles; Mirko commits + runs merge + tag).

---

## Coding-Invariants Check (master.md Step 4b)

Docs + header-comment metadata edits only. No code semantics, no domain ownership, no contract, no DTO, no lifecycle, no SSOT-of-state touched. All applicable coding invariants pass by non-touch.

## Governance-Process Check (master.md Step 4c)

No identity / trust / approval / workspace-boundary / UI consumption / code-element-lifecycle touch. Header comments are file metadata, not runtime governance state. Pass by non-applicability.
