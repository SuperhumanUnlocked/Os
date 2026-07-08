# BL-098 — Comment-Mass Reduction Phase 2: Test Files + Epoptis + UI Assets

**Version:** v1.1 | **Status:** APPROVED (operator go 2026-07-07; Triangle NO for mechanical batches) | **Type:** REF, CROSS
**Baseline at start:** 2791 collected (2788 passed + 3 skipped), master @ v1.95.0 — pinned live at AP-1 (`--collect-only`), not trusted from doc.

---

## 1. Goal & Genesis

BL-096 (merged 2026-07-06, v1.93.0) brought ALL Gepetto production `.py` to Comment-Rule density: −2,967 raw lines over 7 module batches, effective LOC ±0 proven per file, baseline stable throughout. Three code populations were never measured or passed:

1. **Test files** — ~124 files, ~27k effective LOC; only `test_http_adapter.py` was passed. BL-092 Table C showed 41–62% comment ratios in the top test files. Rough reclaim ~3–4k lines.
2. **Epoptis** — outside all BL-096 scan scopes (`Gepetto/*` only). Evidence of identical pre-Comment-Rule habits: 6 of 13 dead f-strings from BL-096's repo-wide grep sat in `Epoptis/assessment/`.
3. **UI web assets** — `EC/ui`: ~220 KB JavaScript in 19 files + 4 CSS, never measured (`.py`-only scans). `runtime-launch-panel.js` (42 KB) and `governance-panel.js` (31 KB) likely at/over the ~1000-line refactor trigger. S3 is v0.12.0 Active with ZERO tests → UI edits carry more risk than prod-Python did.

**Goal:** bring these populations to Comment-Rule density using the proven BL-096 machinery, measure-first, with behavior-neutrality oracles defined BEFORE any non-Python edit.

**Populations (final, locked 2026-07-07):**

| In scope | Out of scope | Reason for exclusion |
|---|---|---|
| Test files (`test_*.py`, `conftest.py`) on the suite path | `.json` (all) | **No comment channel.** Strict JSON (RFC 8259) has no `//`, `/* */`, `#`. What looks like a comment (`"_comment"`, `"__note"`) is a **data key** → String/Data fence. Tree confirms: JSON = registry backups + config, no source-JSON. |
| Epoptis `.py` (prod + tests) | Spark (`D:\Lab\Spark`) | Second repo, second toolchain (`.sh`/YAML-specs), own smoke — deferred as too costly for this pass. Own BL if pursued. |
| UI: `EC/ui` JS + CSS | PS1 launchers, workspace docs, `Z_Archiv`, `EC/Tools` (gitignored) | Unchanged from BL-096. |
| YAML: `MK/policies` — `worker_policy` / `resilience_policy` / `worker_instructions` (3 files) | — | YAML **has** a `#` channel → measuring lohnt. `config/` has ZERO yaml (json/py only); not in `EC/ui` (0). AP-1 IST-corrected: no `zones.yaml`/`worker_governance.yaml` exist (master.md §3 stale → AP-final). |

**JSONC/JSON5 caveat:** only these permit real `//` in JSON-family files (tsconfig/jsconfig/.vscode). None found in first scan; AP-1 confirms read-only with one line. If one exists → editor/build config, trivial yield, treat like UI (measure, then decide). Expectation: empty.

No code refactoring — over-1000 findings dock to BL-097, never fixed here.

## 2. The Yardstick (unchanged from BL-096 / master.md §2 Comment Rule)

Comments are **AI-for-AI**. A comment earns its lines only if it carries information the code cannot show.

**KEEP:** non-obvious invariants + cross-component contracts (wire shapes, status-code semantics, idempotency, fail-closed rules, "never raises", units, value domains) · WHY at the decision point · flow maps / state-machine overviews · semantic navigation (field-group labels mirroring a schema; case/outcome markers) · `# TODO`, `# noqa` justifications · V1.4 header blocks (exempt) · `__main__`-style entry docstrings (untouched).

**DELETE:** name-restating docstrings · step-narration (`# Call LLM`, `# 1./2./3.`, `# Parse response`) · bare provenance tags + legacy non-V1.4 changelog headers · risk-theater · decorative banners in files <400 raw lines · hand-maintained call-site indexes.

**CONDENSE:** `Args:/Returns:/Raises:` restating typed signatures/`Field(description=…)` → one load-bearing line keeping every contract clause · docstrings re-narrating the branch below → keep only the non-obvious clause · multi-paragraph module docstrings → keep invariants/flow map, drop header-Summary duplication.

**NEVER TOUCH (hard fence):** statements, signatures, imports, blank-line-sensitive constructs, and ALL string literals — argparse help/description, `Field(description=…)`, `json_schema_extra`, SQL, wire strings, worker system-prompts/tool texts, **YAML-in-f-string blocks**, UI-visible strings in JS. CONDENSE that would touch code: **skip + flag**, never improvise.

**Test-file rule (BL-096 AP-7):** docstrings restating the test name → DELETE; docstrings carrying the SCENARIO AS SPEC (which contract is proven, wire/status pinned, regression content) → KEEP/CONDENSE preserving the contract clause. Parametrize-id + navigation comments → KEEP. Assertions, parametrize lists, fixtures, markers = code, untouched. **Collected count is a hard gate** (pinned at AP-1).

**Route/OpenAPI rule (if FastAPI surfaces appear in Epoptis):** pure-narration route docstrings → DELETE; carries-contract → KEEP untouched; borderline → FLAG. Verify Pydantic vs stdlib dataclass per file.

**YAML rule:** whole-line and trailing `# …` comments that restate the key or narrate → DELETE; `#` carrying a non-obvious invariant/WHY (why this value, why this ordering, fail-closed note) → KEEP. A `#` inside a quoted scalar is NOT a comment → fence. Keys, values, anchors, structure = data, untouched.

## 3. Verification (per file, per batch)

**Python files** — the proven triple:
1. **Effective-LOC ±0** — effective = non-blank, non-`#`, docstring-stripped (triple-quote state machine); canonical inventory method for ALL report tables.
2. **`ast.parse` clean.**
3. **AST-code-identical after docstring strip** vs clean HEAD — independent oracle, no statement/signature/import/string-literal change. Decode BOTH sides UTF-8 (cp1252 false-mismatch lesson, BL-096 AP-6).

**YAML files** — new oracle (AP-1 deliverable, demonstrate on one round-trip):
- **Structural equality:** `yaml.safe_load(before) == yaml.safe_load(after)` — parsed data identical ⇒ no semantic change regardless of comment edits. Plus round-trip parse (no exception) on both sides.

**JavaScript / CSS files** — new oracle (AP-1 deliverable + **precondition for any UI edit**). Candidate designs for AP-1 to choose + demonstrate:
- (a) JS-AST compare via a parser (acorn/esprima: parse before/after, compare comments-stripped) + `node --check`;
- (b) minify-and-byte-compare (comment/whitespace-insensitive minifier output identical) + syntax check;
- CSS analog (comment-strip + normalize + compare). Must be as mechanical as the Python triple — no "looks fine".

**Gate per batch:** full suite green, collected count = the AP-1-pinned number. UI batches additionally: **manual smoke checklist** (S3 zero tests) — Workbench loads, chat view renders, governance tab functional, runtime-launch panel functional; checklist finalized in AP-1.

## 4. Process (two-phase orders)

Every batch = ONE Claude Code work order with a **HARD STOP** in the middle:

- **Phase A (read-only audit):** per file classify every comment block KEEP / CONDENSE (with proposed replacement) / DELETE (≤5-word reason). Grouping allowed for repetitive same-kind verdicts (count + one example); individual rows for judgment-heavy CONDENSEs and all flags. Uncertain or framework-consumed → FLAG, don't classify. Output: per-file summary (raw → projected), verdicts, flags. STOP — architect review, rulings issued.
- **Phase B (execute):** apply approved verdicts only; locate by content anchor, never Phase-A line numbers; excluded rows/un-ruled flags untouched; then verification + suite gate.

Executor discipline: Plan Mode; branch check before start; resumable at FILE boundaries (never leave a file half-edited); executor NEVER commits — report ends with a ready-to-run git block for the operator. Code-issue finds (bugs, dead code, duplication) surface as FLAGS in the Phase-A report (audit is read-only, fixes nothing). Disposition is ruled at the HARD STOP: trivial + unambiguous (dead f-string, dead code) → Phase B removes it in a commit SEPARATE from the comment commit (AST-oracle integrity); cross-cutting or decision-open (dup across files, latent bug, doc-vs-code discrepancy, andockt to another BL) → backlog. No running findings list, no separate collector AP — the Phase-A stop IS the disposition point (per-BL decision, deviates from the template's penultimate-collector default).

Work-order template = BL-096 AP-6/AP-7 orders: Goal → IST-first pointer → standing rules → batch fences → Phase A/B → Acceptance (verification + suite command) → context safety → report-back + git block. **≤5 KiB.**

## 5. AP Structure

- **AP-0 — Branch:** `feature/bl-098-comment-mass-phase2` (Main repo only). One branch, one commit per batch, single `--no-ff` merge + tag at close. Concept persisted + committed here.
- **AP-1 — Measurement (read-only, the plannability + gate-pin AP):**
  (a) all test files (`test_*.py` + `conftest.py`) on the suite path — ratio + size ranking;
  (b) all Epoptis `.py` (prod AND tests) — same tables; note FastAPI/argparse surfaces + Epoptis' own test/verification story;
  (c) `EC/ui` JS/CSS with a JS-aware counter (`//`, `/* */`, JSDoc) — ratio + size ranking; over-1000 candidates flagged → dock to BL-097;
  (d) in-scope YAML = the 3 `MK/policies/*.yaml` (`config/` has none) — `#`-comment ratio + size; confirm no JSONC files exist.
  Plus: **JS/CSS oracle + YAML oracle defined and each demonstrated on one file round-trip**, UI smoke checklist drafted, and **collected count pinned** (`--collect-only`). AP-1 report sets the batch plan and corrects the reclaim estimate.
- **AP-2…N — Batches** (order set by AP-1 measured yield; expected: test files by module first — `file_service` tests are the largest cluster, `test_workspace_root_per_client.py` at ~1000 raw is a threshold callout → report post-pass — then Epoptis, then YAML, then **UI LAST** (highest risk; needs oracle + checklist proven; UI edit is a separate operator go/no-go after AP-1).
- **AP-final — Close:** live smoke (full Gepetto restart + health checks + one governed read via MCP + one live Epoptis CLI run (`preflight`/`runner`) + UI checklist), BacklogMaster/master.md updates (BL-097 dock-ins, master.md §3 YAML-filename correction + the matching stale `zones`/`worker_models` reference in `worker_instructions.yaml` codebase_overview block scalar (AP-7 FLAG 3), baseline confirmation, Last Completed), `--no-ff` merge + tag. No findings triage here — dispositions were decided at each AP's stop.

## 6. Expectation Management (calibrated from BL-096)

Contract-dense modules yielded 4–7% of raw; scaffold-heavy ones 12–20%. Test files sit between (scenario-spec docstrings are keepers; name-restaters are mass). Do NOT chase a number: the deliverable is Comment-Rule density with zero behavior risk, not a line quota. An honest "already dense, −2%" is a valid batch result (BL-096 precedent: `governance_vocab.py` untouched, `seed_validation.py` all-KEEP).

## 7. Invariant / Governance Notes

Comment-only edits, effective LOC ±0, zero statement/string change → **Coding Invariants (4b) not at risk** by construction; **Governance Process (4c) N/A** (no identity/trust/approval/workspace-boundary/UI-governance-consumption/code-lifecycle touch). No separate gate tables.

## 8. Handoff (cold-start contract)

**Decided (don't reopen):** JSON out (no comment channel) · Spark out (own BL if pursued) · YAML in (MK/policies + config, `#`-comments only, safe_load oracle) · UI in but edit-go/no-go deferred to post-AP-1 · Triangle NO for mechanical batches.
**Frozen:** the yardstick (§2) and the Python triple (§3) are BL-096-proven — don't re-derive.
**Open:** JS/CSS + YAML oracle designs (AP-1 chooses) · UI go/no-go (post-AP-1) · batch order (AP-1 yield).
**Next:** AP-1 measurement.
**Baseline:** 2791 collected @ v1.95.0 (pin live at AP-1).
**Reference:** BL-096 concept + `feature/bl-096-comment-mass` git history (order templates); master.md §2 Comment Rule.
