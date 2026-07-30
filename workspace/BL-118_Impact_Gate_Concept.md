# BL-118 — Deterministic Test Impact Gate — Concept

**Version:** v1.0 · **Date:** 2026-07-27 · **Status:** APPROVED — PARKED pending BL-119
(Triangle R1+R2 resolved; Gemini GO; operator waiver for R3; git ruling 2026-07-27 folded into §9. Interim branch feature/bl-118-impact-gate dissolved 2026-07-27; implementation branch/worktree re-cut after BL-119.)

**Scope addendum (operator 2026-07-30, from BL-052 T-OPT spike):** add a fail-closed JUnit-to-gate summarizer — derive six-gate PASS/FAIL from ONE full-suite run via the `tests/e3/gates.py` mapping, replacing the separate all-gates execution. Specification + proof of derivability (node-ID set equality 7,713/7,713, 0 diff both directions) in `workspace/T-OPT_Report.md` §"Double-run verdict"; aborted-collection case must report INCOMPLETE, never PASS. Measured stake: ~131 s parallel full run replaces 438 s serial gates+full.

## Premises (read first)
- **AI-for-AI.** Token-efficient, extremely precise; every claim actionable.
- **Delegation model.** Chat = PM/architect/reviewer; implementation APs go
  to the Executor via Work Orders (§10). Chat reviews diffs, gates commits.
- **Artifact lifecycle.** Persisted 2026-07-27 to workspace/ after approval
  (initially on an interim BL-118 branch, adopted into the main tree the
  same day). WOs never enter the repo.
- **Cold-start contract.** Zero-memory chat implements from this doc alone.
  Frozen ground truth §2; closed decisions §4; resumption §9. AP-local
  live verification before edits remains required.
- **Operating constraints.** Purely additive dev-time tooling; no runtime
  service touched; system stays live throughout; no bridge code needed.
- **Scope is renegotiable.** Deferred items in §8 with reopen triggers.

**Glossary:** T0–T3 = test gates per master.md §2 · selector = this tool ·
Provider A = static evidence source · sentinel = registered non-import edge ·
exemption = MK-approved permission to select nothing · ADVISORY = selector
output informs but does not authorize T1.

---

## 1. Context
BL-052 pushed the suite to 6118 tests (T3 2026-07-26); full-suite runs per
small AP are a measured scaling defect. master.md §2 introduced manual
T0/T1/T2/T3 gates; the Architecture Lead declares T1 per Work Order. BL-118
automates that declaration: given a Git diff, emit the deterministic T1
selection with a reason per selected test file, or fail closed to T3. It
does not own or weaken gate policy (MK-owned).
Strategic frame: today's human+LLM dev loop is the placeholder for the
future autonomous E³ loop (mirrored system → tests → evidence to MK).
BL-118 is E³ instrumentation operated manually today; a future BL may swap
the evidence source (Epoptis system graph) behind the seam (§3.1).
**Solo-closure rule (operator 2026-07-27):** pure mechanism, tests nothing
but itself; zero dependency on operational BLs (esp. BL-052) in either
direction; ships ADVISORY; promotion to T1 authority = future separate BL.

**In scope:** selector mechanism (Provider A), MK policy contract, seed
registries, self-contained calibration, CLI.

---

## 2. IST — frozen ground truth (live-verified 2026-07-27; do not re-scan)
Sources: Codex read-only inventory (patterns reproduced in 2.7) + targeted
live verification this session. 36 unique non-import edge patterns:
subprocess/CLI 10 · dynamic import 1 · conftest 2 · config reads 13 ·
generated/data 10 · cross-directory test-support 0 (EMPTY).

- **2.1 Global-infra edges** (→ policy pathlist, always T3)

| From → To |
|---|
| persistence db_registry/runner → Gepetto/EC/registry/migrations/*.sql (9), Gepetto/MK/governance/migrations/*.sql (6), Gepetto/EC/file_service/migrations/*.sql (5) |
| persistence seed → Gepetto/MK/governance/seeds/001_all_slots.sql |
| persistence/registry recovery → Gepetto/EC/registry/seeds/registry_baseline.json, Gepetto/MK/governance/seeds/governance_baseline.json |
| persistence classification → Gepetto/EC/registry/classification_manifest.yaml, Gepetto/MK/governance/classification_manifest.yaml |
| config loader + M2 service + workerbee http_adapter → Gepetto/config/runtime.json |
| MK topology loader → Gepetto/MK/governance/config/client_topology.local.template.json (live .local.json gitignored, never a diff path) |
| MK authz applier → Gepetto/MK/governance/authz_manifest.json |
| persistence → Gepetto/MK/policies/resilience_policy.yaml |
| M2 service → Gepetto/MK/policies/worker_policy.yaml (conservative; sentinel-downgrade = calibration candidate, §8) |

- **2.2 Conftest scopes** (→ structural rule)

| conftest | Scope | Mechanism |
|---|---|---|
| Gepetto/M2/tests/conftest.py | 18 test modules | autouse `_bypass_caller_gate` patches `Gepetto.M2.service._run_caller_gate`; opt-out marker `real_caller_gate` (test_bl063_ap5_caller_gate.py) |
| Gepetto/EC/file_service/tests/conftest.py | all tests in dir | `temp_workspace`, `mcp_adapter` fixtures + `create_session`/`approve_session_request` helpers |

No cross-directory fixture use; no `pytest_plugins` anywhere.

- **2.3 Sentinel seed** (12 rows; SN-5/SN-6 withdrawn, see 2.5)

| ID | Glob(s) | Owner tests | Rationale |
|---|---|---|---|
| SN-1 | Gepetto/EC/device_agents/targets/dgx_spark/specs/*.yaml (15) | Gepetto/EC/device_agents/tests/test_*.py | spec_loader glob-loads; resolver/launch behavior |
| SN-2 | Gepetto/EC/device_agents/targets/dgx_spark/scripts/*.sh | Gepetto/EC/device_agents/tests/test_*.py | runtime.py subprocess-executes; build.py hashes/pairs |
| SN-3 | Gepetto/EC/device_agents/deploy/remote/activate.sh | Gepetto/EC/device_agents/tests/test_*.py | deploy ops remote-executes |
| SN-4 | tools/llmac-run.ps1 | tests/e3/test_llmac_run_ps1.py | test runs pwsh -File against it |
| SN-7 | Gepetto/E3/llmac/snapshots/prp/*.json, .../INDEX.md, .../PROBE_PLANS.md | tests/e3/test_prp_snapshots.py, test_api_identity.py, test_artifact_identity_axis.py, test_full_log_ingest.py | tests glob/read/hash snapshots |
| SN-8a | tests/e3/fixtures/prp_init_logs/** | tests/e3/test_adapters.py, test_cli.py, test_driver.py, test_fc_probe.py, test_parsers.py | fixture bytes drive parser outcomes |
| SN-8b | tests/e3/fixtures/prp_full_logs/** | tests/e3/test_full_log_ingest.py | dito |
| SN-9 | Gepetto/EC/workerbee/profiles/execution_profiles.yaml | Gepetto/EC/workerbee/tests/test_*.py | yaml-loaded profiles |
| SN-10 | Gepetto/EC/file_service/config/service.yaml | Gepetto/EC/file_service/tests/test_*.py | service+http_adapter yaml-load |
| SN-11 | Gepetto/EC/router/config/router.yaml | Gepetto/EC/router/tests/test_*.py | service+loader yaml-load |
| SN-12 | Gepetto/MK/policies/worker_instructions.yaml | Gepetto/M2/tests/test_*.py | M2 service yaml-load |
| SN-13 | Gepetto/EC/device_agents/targets/dgx_spark/manifest.yaml | Gepetto/EC/device_agents/tests/test_*.py | binding+build read target metadata |

AP-4 verifies every owner glob resolves to ≥1 existing file at head before
seeding (drift check doubles as seed validation).

- **2.4 Non-diff-reachable targets** (documentation only — never Git paths):
taskkill / nvidia-smi / docker CLI / ssh+scp+systemctl remotes /
~/.cache/gepetto/capabilities/capability_store.json /
deployment_targets.local.yaml (gitignored).

- **2.5 Epoptis/assessment = LEGACY (operator 2026-07-27).** Being replaced
by BL-052 (E³ GATE), deleted afterwards. Live-verified: zero `def test_`
across 12 .py files under Gepetto/Epoptis; Gepetto/Epoptis absent from T3
suite roots (master.md §3 Golden Path). Consequences: SN-5 (prompts/
system_prompt.txt) and SN-6 (assessments/*.py via importlib in
assessments/__init__.py — repo's only dynamic import, ImportError silently
swallowed) are WITHDRAWN from the seed; no test-gap BL (module on death
row); until deletion, changes there hit empty-selection/UNKNOWN → T3
(conservative, practically free). Do not "fix" this gap.

- **2.6 Standalone dev harness without owning tests:**
scripts/bench_granian.py, scripts/smoke_granian_compat.py (BL-114
heritage; subprocess-launch uvicorn/granian; no test imports them).
Changes hit empty-selection → T3; no exemption seeded (§4 D14).

- **2.7 Verbatim search patterns (reproducibility):**
`subprocess\.|os\.system|sys\.executable|python\s+-m|pwsh|powershell` ·
`importlib|__import__|pkgutil|entry_points?|getattr\s*\(` ·
config/data names as in 2.1/2.3 ·
`read_text\(|read_bytes\(|open\(|yaml\.safe_load|json\.load|glob\(|rglob\(|iterdir\(` ·
`@pytest\.fixture|pytest_plugins|usefixtures|pytestmark` ·
`from (tests|Gepetto\..*\.tests)` .
Negative: os.system, __import__, pkgutil, entry-points, getattr-module-
resolution, dotenv/.env readers — all EMPTY.
Gepetto/EC/file_service/test_support.py + Gepetto/EC/registry/
test_support.py are production-package modules with ordinary static
imports (graph-visible; not sentinel material).

---

## 3. Design

- **3.1 Provider seam.** Module boundary (no plugin framework/registry/
config switch): `EdgeModel = {node, edge(from→to), kind ∈ {import,
structural, sentinel}, origin, rationale}`. Selection side (engine,
triggers, tier, reasons, output) never sees evidence internals. Exactly one
provider today. [Invariants: #1 consumers see only EdgeModel/DiffSpec/
ImpactPolicy contracts; #9 provider swappable behind stable contract.]

- **3.2 DiffSpec (typed input; determinism).**
`DiffSpec { base_commit_sha, head_commit_sha, diff_mode = two_dot,
parent_selection: int|None, conflict_resolution_declared: bool }`
Committed-only v1 (no staged/dirty/untracked). CLI resolves refs → SHAs;
JSON carries resolved SHAs. `conflict_resolution_declared=true → T3`
(caller/WO declares; Provider A cannot infer historical conflict
resolution — honest limitation, the flag is part of the deterministic
input). Additionally: merge commit at head with >1 parent → T3 unless
parent_selection. Renames: old+new path classified; copies: new; deletions
classified normally — stale consumers surface as unresolved internal
imports at head → T3. Determinism identity = (base_sha, head_sha,
diff_mode, parent_selection, conflict_flag, policy_digest,
sentinels_digest) ⇒ byte-identical output. repo_root is NOT part of the
identity; all output paths repo-relative with `/`, lexicographically
sorted (paths, selected, reasons); canonical JSON: sorted keys, UTF-8,
`\n`, trailing newline.

- **3.3 ImpactPolicy (MK-owned).** Canonical asset
`Gepetto/MK/policies/impact_policy.yaml`; read surface
`Gepetto/MK/policies/impact_policy.py` → frozen typed `ImpactPolicy`
(narrow MK-read pattern; E³ never parses master.md, never hardcodes
policy). Fields: `policy_version`, `suite_roots[]` (= T3 Golden Path
roots), `test_file_patterns[]` (default `test_*.py`), `threshold{ratio:
0.60}`, `global_infra_globs[]` (2.1), `exemptions[] {id, glob, owner,
rationale, since}` — **ships empty** (D14). Digests for policy and
sentinels = sha256 over the **git blob bytes at head_sha** (commit-bound;
line-ending-safe; no bespoke YAML canonicalization). `policy_version` +
both digests in every JSON output. Threshold denominator: selected test
FILES / collected test FILES at head (collection = test_file_patterns
under suite_roots). master.md §2 references this asset as threshold truth
(AP-9), not vice versa. [Invariants: #2, #8.]

- **3.4 Path taxonomy (first match wins).**

| Class | Condition | Handling |
|---|---|---|
| global-infra | policy global_infra_globs | T3 |
| exemption | policy exemptions (empty at ship) | ignore, logged in reasons |
| conftest | filename conftest.py | structural: entire directory subtree; repo-/package-root level ⇒ effectively T3 |
| test file | test_file_patterns under suite_roots AND terminal test module | selects itself |
| python source | *.py incl. test-support modules under test dirs | import graph, reverse-transitive |
| sentinel | sentinels.yaml glob | registry owner tests |
| UNKNOWN | anything else | T3 |

Final selection = union of import ∪ structural ∪ sentinel evidence over
all changed paths.

- **3.5 Import graph semantics (Provider A, stdlib ast).** Graph spans
Gepetto/, tests/, scripts/ at head. Absolute + relative imports; edges
also for `TYPE_CHECKING`, function-local and try/except-guarded imports
(over-selection permitted). Package import = edge to `__init__.py`;
statically resolvable `__init__` re-exports propagate edges to submodules;
unresolvable re-export chain → T3. `from X import *` → T3. Internal import
resolving to no repo file at head → T3. External (stdlib/pip) ignored.
Namespace dirs resolved as packages.

- **3.6 Empty-selection rule.** Changed python source whose unioned
evidence reaches zero owning test files → T3, unless an exemption matches.
Structural under-selection is thereby impossible in every taxonomy class.

- **3.7 Registries & drift.** `Gepetto/E3/impact/sentinels.yaml`
(E³-owned evidence): {id, globs, owner_tests, rationale, since}.
Exemptions live in the MK policy asset (permission semantics ⇒ MK).
Drift check each run, both registries: glob matches nothing OR referenced
owner/test path absent at head → hard error → T3.

- **3.8 Output contract.** Human: reason chain per selected file
(`selected: <test> ← <kind>: <chain>`). Machine: canonical JSON
{schema_version, base_sha, head_sha, diff_mode, parent_selection,
conflict_resolution_declared, tier, selected[], reasons[],
selection_ratio, provider, sentinels_digest, policy_version,
policy_digest}. Plus copy-paste pytest command. ADVISORY banner until a
future promotion BL removes it.

---

## 4. Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | Own stdlib-ast walker | zero deps; Provider-A internal; repo needs only standard-import resolution (2.7 negatives) |
| D2 | Sentinel registry Gepetto/E3/impact/sentinels.yaml + mandatory drift check | evidence is E³'s; drift check kills rot; alternative (comments in code) undiscoverable |
| D3 | Selection unit = test files | honest resolution of static evidence; node-level needs observed evidence → Provider B |
| D4 | Taxonomy §3.4, UNKNOWN→T3, terminal-test-file rule | under-selection structurally impossible; support modules flow to the graph (Gemini R1) |
| D5 | Threshold 0.60 as MK policy datum; denominator = collected test files at head | inherits master.md §2; file-based = consistent with D3; changes = evidenced policy edit |
| D6 | Home Gepetto/E3/impact/; mechanism E³, policy MK via impact_policy.yaml + typed read surface | E³ = future autonomous dev loop (GATE precedent); MK owns gate semantics; no second policy truth |
| D7 | Seam = module boundary, single provider, no plugin machinery | one consumer today; YAGNI on framework |
| D8 | IST primacy: selection basis = repo state at head SHA; future observed evidence may only narrow with proven freshness, static wins on staleness; tests always run against IST | operator ruling; observed evidence is necessarily past; determinism from git |
| D9 | DiffSpec committed-only v1; canonical serialization §3.2; repo_root outside determinism identity; digests = git blob bytes at head | clone-independent byte stability (ChatGPT R2-F4) |
| D10 | Empty-selection rule §3.6 as hard trigger | closes the silent-zero-selection hole (ChatGPT R1-F4) |
| D11 | No "ignore" taxonomy class for non-diff targets; repo-file exemptions only via versioned MK registry | non-diff targets can't appear in diffs; bypass surface removed (ChatGPT R1-F5) |
| D12 | Solo closure: ADVISORY end-state; self-testing only; zero BL-052 coupling; promotion = future separate BL | operator ruling 2026-07-27 |
| D13 | conflict_resolution_declared as explicit DiffSpec input, true→T3; multi-parent merge→T3 additionally | trees carry no conflict provenance; declared flag = deterministic + honest (ChatGPT R2-F5) |
| D14 | exemptions[] ships EMPTY; every exemption = future evidenced MK policy edit | no policy invention at seed time (ChatGPT R2-F6); ADVISORY makes T3 noise free |

Most likely to be reopened in error: D12 (temptation to "just pilot it on
one BL-052 AP" — deliberate: solo closure), D14 (temptation to pre-exempt
docs — deliberate: evidence first), D3 (temptation node-precision —
deliberate: static evidence can't honestly deliver it).

---

## 5. Affected Files

| File | Repo | Change | ~Lines |
|------|------|--------|--------|
| Gepetto/MK/policies/impact_policy.yaml | Gepetto | new | ~60 |
| Gepetto/MK/policies/impact_policy.py | Gepetto | new typed loader/read surface | ~120 |
| Gepetto/E3/impact/__init__.py | Gepetto | new | ~10 |
| Gepetto/E3/impact/edge_model.py | Gepetto | new (EdgeModel, DiffSpec DTOs) | ~90 |
| Gepetto/E3/impact/taxonomy.py | Gepetto | new | ~120 |
| Gepetto/E3/impact/ast_graph.py | Gepetto | new | ~250 |
| Gepetto/E3/impact/structural.py | Gepetto | new | ~60 |
| Gepetto/E3/impact/sentinels.py | Gepetto | new loader + drift | ~100 |
| Gepetto/E3/impact/sentinels.yaml | Gepetto | new seed (2.3) | ~70 |
| Gepetto/E3/impact/engine.py | Gepetto | new (union, triggers, tier) | ~180 |
| Gepetto/E3/impact/output.py | Gepetto | new (reasons, canonical JSON, pytest cmd) | ~120 |
| Gepetto/E3/impact/cli.py | Gepetto | new | ~100 |
| tests/e3/impact/ | Gepetto | new tests + synthetic-diff fixtures | ~900 |
| workspace/master.md | Gepetto | §2 edit: selector ADVISORY note + policy-asset ref | ~3 |

---

## 6. Work Packages

| AP | Title | Content | Commit |
|----|-------|---------|--------|
| AP-0 | Branch | re-cut AFTER BL-119: feature/bl-118-impact-gate from master; worktree per BL-119 contract rules | — |
| AP-1 | ImpactPolicy | MK asset + typed loader/read surface (interface first) | feat(impact): MK impact policy contract |
| AP-2 | Contracts | DiffSpec + EdgeModel + taxonomy classifier | feat(impact): diffspec, edge model, taxonomy |
| AP-3 | Graph | AST walker + reverse-transitive closure + §3.5 edge cases | feat(impact): static import graph |
| AP-4 | Registries | structural rules + sentinel loader + dual drift checks + seed sentinels.yaml (2.3, glob-verified) | feat(impact): sentinels and structural rules |
| AP-5 | Engine | union, empty-selection, triggers, tier + reasons/JSON/pytest output + CLI | feat(impact): selection engine and cli |
| AP-6 | Calibration | synthetic diffs: 3 risk edges (migrations tree, specs/scripts, M2 conftest), ≥1 per taxonomy class, every trigger; byte-stability double-run; ratio logging | test(impact): synthetic calibration suite |
| AP-7 | Live-Smoke | CLI read-only on a real historical commit pair from master history; verify classification completeness, canonical output, double-run byte-identity | — |
| AP-8 | Findings collector | triage implementation finds per cascade (2.5 gap explicitly NOT a finding — legacy) | chore(impact): bl-118 findings cleanup |
| AP-9 | Docs + Merge | execute LAST after master-sync (git ruling §9); master.md one-liner (ADVISORY + policy ref); BacklogMaster card delete; --no-ff merge + tag | docs: bl-118 complete |

---

## 7. Testing
**T0:** new/changed tests in tests/e3/impact during each AP inner loop.
**T1 (per-AP commit gate):** tests/e3/impact scoped; APs 1+4 add
Gepetto/MK-adjacent sentinel: no existing MK test consumes policies/*.yaml
schemas (2.1) — declare none affected, T1 = scoped suite.
**T2 Domain:** tests/e3 complete at AP-5 and AP-6 checkpoints (E³ =
semantic owner).
**T3 Full:** Golden Path per master.md §3 at AP-9 merge (mandatory
merge/tag trigger). No other T3 trigger expected — all files new except a
3-line master.md edit.
**Automated:** acceptance asserts byte-stable repeat selection on identical
DiffSpec; every §3 trigger fires in ≥1 synthetic case; relative/alias/
re-export/wildcard/support-module edges; drift detection both registries;
empty-selection rule; no coverage DB, no prior run required; Golden Path
untouched.
**Manual:** AP-7 smoke from ProArt (control host); no Spark involvement.
**Gate concurrency (git ruling):** no canonical gates concurrently with
other worktrees; scoped runs in the BL-118 worktree use the worktree-
specific basetemp pair defined by BL-119 (pytest-exec-bl118 /
pytest-scoped-bl118 under the canonical Temp root).

---

## 8. Deferred (renegotiable, with reopen triggers)

| Item | Reopen trigger |
|---|---|
| Epoptis evidence provider (own BL; freshness criterion = its core design question) | Epoptis system-graph capability exists |
| Node-level selection | observed-evidence provider lands |
| Promotion ADVISORY → T1 authority (own BL; evidence design decided there) | operator judges organic usage evidence sufficient |
| Staged/dirty diff mode | demonstrated workflow need |
| worker_policy.yaml sentinel downgrade | calibration evidence |
| Docs/harness exemptions (workspace/*.md, scripts/bench_*) | T3-noise evidence during ADVISORY use → MK policy edit |
| CI daemon, flaky-test mgmt, removal of merge/tag Full Gates | never in scope |

---

## 9. Handoff (cold-start contract)
- **Status:** v1.0 APPROVED — PARKED pending BL-119 (Triangle R1+R2
  incorporated; ChatGPT R2 finding 1 rejected with live evidence:
  Coding_Invariants.md v1.0 §2 = mental check at Step 4b, "No separate
  gate table in the concept"; DevelopmentconceptMaster.md contains no
  invariants section. Gemini GO. Operator waived R3.) Interim branch +
  worktree dissolved 2026-07-27 after adopting this file into the main
  tree. Blockers: BL-052 merge, then BL-119 (repo hygiene) — both must
  complete before AP-0.
- **Decided (do not reopen):** §4, esp. D12/D14/D3 (flagged there).
- **Frozen (do not re-scan):** §2. Producing scans: Codex non-import
  inventory + targeted verifications 2026-07-27 (Epoptis test count,
  template/invariants documents).
- **Open:** none blocking beyond the two sequencing blockers above.
  Non-blocking: OI-2 residue in Coding_Invariants.md (says "Step 2c",
  final §2 says 4b) = one-line doc finding for any closeout.
- **Next:** after BL-119 closes: AP-0 (re-cut branch + worktree), then
  AP-1 via Work Order.
- **Sequencing & git ruling (operator + ChatGPT, 2026-07-27):**
  - Sequence: BL-052 merge → BL-119 → BL-118 AP-0..AP-9.
  - BL-118 runs in its own worktree on feature/bl-118-impact-gate,
    created per BL-119 contract rules (worktree↔branch exclusivity;
    D:\Lab stays with the then-active mainline work). AP commits ONLY
    in the BL-118 branch.
  - APs strictly 0→9; T1 per AP; T2 at AP-5/AP-6; T3 at AP-9.
  - No canonical gates concurrently across worktrees; scoped runs use
    the BL-119-defined worktree basetemp pair.
  - First finished merges first (checkout master in either worktree,
    `--no-ff` merge + tag, checkout back). Second branch merges current
    master INTO its feature branch (`git merge master` — no rebase of
    published AP commits), resolves only shared-doc/baseline deltas,
    reruns its full final gate, then own `--no-ff` merge + tag.
  - Pre-merge check for the second BL: `git diff --name-only master...HEAD`
    + `git diff --check master...HEAD`; AP-9 doc edits executed last,
    after the master-sync.
  - Baseline arithmetic after sync: previous branch baseline + tests
    introduced by merged BL = synchronized baseline + own BL tests =
    expected final count. Green gate + explainable delta decide, not the
    frozen absolute number.
  - Mirko runs all git/pytest/smoke commands.
- **Baseline:** T3 = 6118 passed + 21 skipped (2026-07-26, pre-fork);
  subject to sync arithmetic above.
- **Reference files:** this concept · workspace/master.md §2/§3 ·
  workspace/Coding_Invariants.md v1.0 · BacklogMaster.md cards BL-118 +
  BL-119 (BL-118 card deleted at AP-9).

---

## 10. Work Orders (chat → Executor)
One WO per AP-1..AP-6 + AP-8 (AP-0/AP-7/AP-9 = chat/operator directly).
≤5 KiB. **Reference, don't restate:** point to §2 IST subsection, §3
design subsection, and the AP row by anchor; repeat only 2-3 load-bearing
gotchas, scope fences, acceptance commands, and the ready-to-run git block
(single-line Conventional Commit; Executor never commits). Two kinds
marked: read-only IST vs implementation. Fences mandatory. Working
directory for all BL-118 WOs: the BL-118 worktree (never the mainline
worktree). No WO touches Spark. Reviewer ≠ implementer (review sits in
chat).
