# BL-109 — uv + pyproject.toml Migration (frozen versions) — Concept

**Version:** v1.0 (persisted) · **Date:** 2026-07-13 · **Status:** Triangle-approved, execution-ready

> Persisted at Triangle approval. Round-1 7 blockers resolved (ChatGPT), venv/root sub-question APPROVED by both reviewers, structure aligned to DevelopmentconceptMaster.md. Structural follow-ons (src/package/rename/container) delegated to BL-113.

## Premises (read first)

- **AI-for-AI.** Concept + handoff written by AI for AI (implementer = Claude Code). Token-efficient, extremely precise, every claim actionable or verifiable.
- **Delegation model.** Chat = PM/architect/reviewer; implementation APs delegated to Claude Code via Work Orders (§10). Chat authors WO, reviews diff, gates commit.
- **Artifact lifecycle.** This concept is persisted; its §9 is the sole persisted handoff. WOs + standalone handoffs are chat artifacts only.
- **Cold-start contract.** A zero-memory chat implements from this doc alone: do not re-run broad IST (§2) or re-litigate decisions (§4). AP-local live verification still required where it guards implementation correctness (e.g. the migration's live freeze capture).
- **Operating constraints.** The system MAY be down during this BL (single-operator dev host; no live consumers depend on uptime). No bridge/dual-source code needed — an AP may break a path and a later AP repair it, PROVIDED each commit is coherent and Golden-Path-green. **Exception (self-imposed, Decision G3):** AP-1 must not break the existing `setup.ps1`/launcher path — `requirements.txt` deletion + consumer cutover happen in the SAME commit (AP-2), so no commit leaves a dangling reference.
- **Scope renegotiable.** §8 deferred items are not hard exclusions.
- **Dependency direction.** Decided here: main-side uv adoption at frozen versions. Consumed elsewhere: BL-110 (refresh) / BL-111 (bump + Spark/World-2) / BL-112 (ruff) / BL-085 (bootstrapper) / BL-113 (container/package) all build ON this. Build order: BL-109 FIRST — uv is the tool the later steps run WITH.

**Glossary:** World 1 = main Gepetto deps (`Gepetto/requirements.txt`, Windows). World 2 = Device-Agent deps (`EC/device_agents/`, Spark aarch64, own lock). Reviewers = ChatGPT + Gemini. Project root = uv project root = `D:\Lab`.

---

## 1. Context

Spin-off of BL-081 (dissolved 2026-07-13; D1: uv adopted — 0.11.28, standards-compliant, MIT/Apache, return path via `uv export`). First step of the toolchain sweep BL-109 → 110 → 111 → 112. Trigger (σ-Pivot satisfied): operator dev-workflow modernization + BL-085 precursor + BL-036 foundation. uv 0.11.28 is current (2026-07-07) and already installed on spark-509a (aarch64, `/home/gepetto/.local/bin`).

**In scope:** migrate World 1 from `requirements.txt` + hand-freeze to `pyproject.toml` + `uv.lock` at IDENTICAL versions (pure workflow swap); adopt uv for venv build + install on Windows; update `setup.ps1`, `Start_Gepetto_Workbench.ps1`, master.md §3 Golden Paths. World 2 / Spark deploy channel stays on pip (Decision B).

---

## 2. IST — frozen ground truth (live-verified 2026-07-13; do not re-scan)

- **2.1 Project-root facts** — packages import as `Gepetto.*`; every Golden Path runs from `D:\Lab` with `$env:PYTHONPATH="D:\Lab"`. **No `pyproject.toml`/`setup.py`/`setup.cfg`** at `D:\Lab` or `D:\Lab\Gepetto` (live-verified). Two unrelated `pyproject.toml` under `workspace/Spark Playbooks/…` (NVIDIA samples — MUST stay outside uv scope). Field clear, no coexistence problem.
- **2.2 World 1 deps** (`Gepetto/requirements.txt`, loose ranges) — runtime: `fastapi>=0.104,<1.0 · uvicorn[standard]>=0.24,<1.0 · httpx>=0.27,<1.0 · pydantic>=2.0,<3.0 · pydantic-settings>=2.1,<3.0 · pyyaml>=6.0,<7.0 · mcp>=1.26,<2.0`; test-only: `pytest>=9.0,<10.0 · pytest-asyncio>=1.0,<2.0 · httpx2>=2.5,<3.0` (httpx2 = starlette 1.x TestClient dep, BL-080 T3b). No main-side lockfile today.
- **2.3 World 2** (`EC/device_agents/requirements.txt` + `requirements.lock.txt`) — own set, own lock, consumed on the Spark. Out of scope here.
- **2.4 setup.ps1** — `[2/11] Python`: probes `python3`/`python`, requires ≥3.12, winget-installs **`Python.Python.3.14`** if absent. **Live reality (AP-1a, 2026-07-13): the machine is already on Python 3.14.6** — the winget 3.14 path has already run; the ancient 3.12 target in early concept drafts is void. `[8/11] venv`: `& $PythonCmd -m venv <root>/venv`. `[9/11]`: `pip install -q -r requirements.txt`.
- **2.5 Start_Gepetto_Workbench.ps1** — `$VenvPython` defined ONCE (`$Root\venv\Scripts\python.exe`, line 56), referenced everywhere via the variable (config-loader inline `-c`, preflight checks, 5 service launches ×2 paths). A `.venv` switch = one-line change at the definition + the parallel setup.ps1 line. The v0.1 "8-literals blast radius" does not exist.
- **2.6 Deploy channel (Spark), NOT touched here** — `build.py:148-149` bundles both agent requirements files; `activate.sh` Step 5 = `python3 -m venv` + `pip install -r requirements.lock.txt`; `bundle_verify.py` is stdlib-only by contract (runs before any venv exists). This is why World 2 stays on pip in this BL.

---

## 3. Design

Pure workflow migration at frozen versions — same packages, same behavior, new toolchain; the load-bearing safety property is version identity (empty normalized freeze diff pre/post).

**Backbone:** project root = repo root `D:\Lab` (follows from the `Gepetto.*` import model — that directory must be on `sys.path`, and it already is via every Golden Path). `pyproject.toml` + `uv.lock` + `.python-version` + `.venv` all sit there; `Gepetto/` stays the flat top-level import package. Gepetto is a **virtual project** (`package=false`): uv installs its dependencies, builds no wheel. The two dependency worlds stay decoupled (no uv-workspace) — the Device-Agent's stdlib-only bootstrap and separate deploy lifecycle demand independence.

**Migration mechanism:** the live venv is NOT trusted as ground truth (orphans/manual installs possible; `uv sync` prunes non-lock packages). A clean closure is reconstructed from `requirements.txt` using the live freeze as a constraint layer, diffed under normalized package identity, unclassified deltas HARD-STOP to the operator. Only the cleaned closure becomes the migration constraint; the lock is regenerated after the constraint layer is dropped and re-verified.

**Lock stays universal** (no `environments` fence) so BL-111 (aarch64) and BL-113 (Linux containers) inherit a cross-platform lock; real Linux/ARM64 installability is verified later on the target, never derived from the Windows freeze.

**AP coherence:** `requirements.txt` deletion rides in the same commit as the `setup.ps1` cutover (no commit leaves a dangling reference). Old venv renamed aside, not deleted, until the new `.venv` proves green.

---

## 4. Decisions

| Decision | Rationale |
|---|---|
| **A — Project root = `D:\Lab`** (not `D:\Lab\Gepetto`) | Follows from `Gepetto.*` import model: the dir containing `Gepetto/` must be on `sys.path`. Option B would force a codebase-wide import rename or permanent PYTHONPATH crutch. Triangle-closed verbatim: `pyproject.toml`+`uv.lock`+`.venv` live at `D:\Lab`, `Gepetto/` stays the import package. **Most-likely-reopened-in-error #1** — a later `src/` layout moves only the package under `src/gepetto/`, NOT this root; do not conflate. |
| **B — Independent project roots; no uv workspace** | Independent deploy lifecycles, platforms (win32 vs. linux-aarch64), lockfiles, environments. Stdlib-only `bundle_verify` is an edge-constraint, not the main reason. This BL creates ONE pyproject (World 1); World 2 stays pip → BL-111. |
| **C — venv path = `.venv`** (v0.1 D3 reversed) | Adopt uv's convention. Repoint the single `$VenvPython` def + `$VenvDir` line (~2 lines, 2.5). Rejected: binding uv to `venv` via `UV_PROJECT_ENVIRONMENT` — an env var, not a persistent `[tool.uv]` key, so a bare `uv sync` silently builds `.venv`; correct path would hang on invisible process state. **Most-likely-reopened-in-error #2** — the `.venv` cost is trivial; do not resurrect the `venv`-pinning idea. |
| **D — Interpreter pinned, lock universal** | `requires-python=">=3.14,<3.15"` + `.python-version` (live **3.14.6**) + `[tool.uv] required-version="==0.11.28"` + `package=false`. **IST correction (AP-1a capture, 2026-07-13):** the live machine is ALREADY on Python 3.14.6 — the winget path (§2.4, `Python.Python.3.14`) had already run before this BL; the original v0.x assumption of 3.12 was a stale concept premise, overridden by live evidence (IST beats concept). Pinning 3.14 is what makes BL-109 a TRUE frozen-version migration: it freezes the interpreter that actually runs, not a 3.12 that exists nowhere. **NO `environments` fence** — keeps the lock cross-platform for BL-111/BL-113. **Most-likely-reopened-in-error #3** — the universal lock is deliberate; a win32 fence would silently block the later Linux path. **BL-111 consequence:** BL-111 is no longer "3.12→3.13" — the machine is already at 3.14; BL-111 becomes either moot or a deliberate move to a different 3.14 patch / 3.15, re-scoped on its card. |
| **E — Cleaned-closure migration + operator-ratified minimal bump** | Live venv may hold orphans; `uv sync` prunes to lock. Reconstruct clean closure from `requirements.txt` w/ live-freeze as constraints; normalized-identity diff; HARD STOP on unclassified delta (operator classifies direct-dep→add vs. transitive/orphan→drop). **AP-1b finding (2026-07-13):** `uv lock` honors NO transient constraint input (no `-c`, `UV_CONSTRAINT` ignored); the ONLY way to force exact live versions is the persistent `[tool.uv] constraint-dependencies` key. An unconstrained lock drifts **7 packages** upward: anyio 4.14.1→4.14.2, cffi 2.0.0→2.1.0, **fastapi 0.138.2→0.139.0**, rpds-py 2026.5.1→2026.6.3, typing-extensions 4.15.0→4.16.0, **uvicorn 0.49.0→0.51.0**, websockets 16.0→16.1. **Operator ruling: accept the drift — do NOT bake constraint-dependencies pins.** 5 are trivial patch/minor; the 2 load-bearing ones (fastapi, uvicorn) are proven safe by the FULL SUITE + live-smoke run IN AP-1b (not deferred), which explicitly exercises the two Gemini-flagged gotchas (fastapi strict Content-Type via a governed write; uvicorn proxy-header handling via all-services-behind-Caddy). **Consequence:** BL-109 is "frozen + 7 suite-verified minimal bumps", not strictly frozen — the version-identity proof is REPLACED by "suite green on the new versions". If the suite is NOT green on the drift, fall back to the constraint-dependencies pins (that failure is a finding, not a regression). BL-110 then starts from this slightly-raised floor, making the refresh smaller. Note: the "target rebuilds its env" principle (justifies A/B) holds, but the Spark's CURRENT format is `requirements*.txt`+pip — that migration is BL-111. |
| **F — `uv sync --locked` + explicit `--python` in all productive paths** | Bare `uv sync` may auto-update the lock and mutate git state. `--locked` forbids that. `--python $PythonCmd` stops uv guessing the interpreter via PATH (esp. right after a winget install). |
| **G — uv in the setup contract; coherent cutover** | (G1) `setup.ps1` gains a pre-sync step: uv absent → install 0.11.28 via official channel; **wrong version → fail-loud (version check, not mere presence — AP-1a live-found Windows on 0.11.26 while Spark was on 0.11.28; a presence-only check would have let that divergence through and the `required-version` pin would then break every uv call). The bootstrap MUST assert the exact pinned version.** (G2) Spark's manual uv install = documented observed state, NOT a BL-111 precondition; a fresh Spark must reproduce it. (G3) `requirements.txt` deleted in the SAME commit as the setup.ps1 cutover — no commit leaves setup.ps1 referencing a deleted file. |
| **H — Lockfile governance** | `pyproject.toml`+`uv.lock` git-tracked; `requirements.freeze.txt`+temp closure transient (deleted same-AP, never committed); main-side `requirements.txt` retired (kept only in `EC/device_agents/`). `uv.lock` NEVER hand-merged — on conflict, semantically merge `pyproject.toml`, regenerate lock with the pinned uv version. 0.11.28 ZIP-hardening: if lock/sync rejects a previously-accepted wheel, re-source/build-from-source — never downgrade uv. |
| **I — Header-Standard / pyproject exemption** | V1.4 Header exempts requirements/lock files but not `pyproject.toml`; a YAML front-matter would corrupt TOML. AP-1 checks whether the architecture-header builder already ignores `pyproject.toml`/`uv.lock`/`.python-version` or whether the exemption list must be extended; fix same-AP. |
| **J — Dev-dependency grouping** | `pytest`/`pytest-asyncio`/`httpx2` → `[dependency-groups] dev` (installed by `uv sync` default), not `[project.dependencies]`. Structural, belongs here not BL-110. |
| **K — Structural follow-ons delegated to BL-113** | `src/` layout, `[build-system]`+backend, `Gepetto.*`→`gepetto.*` rename, package-mode flip — all deferred to BL-113 (recorded on its card). None requires relocating this root. Rename is equally costly now or later; uv adds no lock-in on the source folder name. |

---

## 5. Affected Files

| File | Repo | Change | ~Lines |
|------|------|--------|--------|
| `pyproject.toml` | Gepetto (at `D:\Lab`) | NEW — World 1 deps, dev group, uv pins | ~40 |
| `uv.lock` | Gepetto (at `D:\Lab`) | NEW — generated | (gen) |
| `.python-version` | Gepetto (at `D:\Lab`) | NEW — live 3.12.x | 1 |
| `Gepetto/requirements.txt` | Gepetto | DELETE (same commit as setup cutover) | -20 |
| `Gepetto/setup.ps1` | Gepetto | uv-bootstrap step; venv+pip → `uv sync --locked --python`; `$VenvDir`→`.venv` | ~40 |
| `Gepetto/Start_Gepetto_Workbench.ps1` | Gepetto | `$VenvPython` def → `.venv` | ~1 |
| `.gitignore` | Gepetto | ignore `.venv/`; retire `venv/` entry if present | ~2 |
| header-builder exemption | Gepetto | +`pyproject.toml`/`uv.lock`/`.python-version` IF not already ignored (Decision I) | ~3 |
| `workspace/master.md` §3 + §6 | Gepetto | Golden Paths (Setup/Start/Run-Tests/DB-reconstruction preamble) + §6 note | ~15 |
| `Gepetto/EC/device_agents/**` | Gepetto | UNTOUCHED (context only) | 0 |

---

## 6. Work Packages

**Definition of done (per AP → BL):** no dead code (replaced code deleted in the same commit, never deferred to the collector); comments AI-optimized per master.md §Comment Rule. Commit messages single-line Conventional Commits.

**No feature branch** (operator+architect decision, 2026-07-13): not a complex/multi-repo/multi-session sub-project by the master.md branch rule; commits are few and each is coherent + suite-green; rollback via `git revert <cutover-commit>` + `uv sync` is faster than a branch merge; operating-constraint permits a briefly mixed `master`, and the BL is executed in one sitting (no need for a runnable `master` between APs). Work directly on `master`.

| AP | Title | Content | Commit |
|----|-------|---------|--------|
| **AP-1** | Project contract + frozen lock + drift-verify | Windows uv-bootstrap verified (G1); create `pyproject.toml`@`D:\Lab` (A/D/J: `requires-python>=3.14,<3.15`, deps from the AP-1a cleaned closure, `pip-audit` tree EXCLUDED, **NO constraint-dependencies pins — accept the 7-pkg minimal bump per Decision E**), `.python-version`=3.14.6; `uv lock` (7 pkgs drift up incl. fastapi 0.139.0 / uvicorn 0.51.0) + `uv lock --check`; import-gate (§7); header-exemption check (I). **FULL SUITE (3066+1) + live-smoke RUN HERE (not deferred to AP-3)** — the drift is the riskiest change of the BL, proven safe in isolation before the cutover; exercises fastapi Content-Type (governed write) + uvicorn proxy-headers (services behind Caddy). If suite NOT green → fall back to constraint-dependencies pins (finding, not regression). `requirements.txt` KEPT. No consumer cutover. | `build(uv): pyproject + uv.lock at repo root (frozen + 7 suite-verified bumps)` |
| **AP-2a** | Code cutover | Back up old venv (rename aside); setup.ps1: `$RepoRoot`=`Split-Path $PSScriptRoot` anchor + uv-bootstrap step (G1 version-checked) + REPLACE [8/11]venv & [9/11]pip blocks with `uv sync --locked --python $PythonCmd` from repo root (dead code deleted); Start_Gepetto_Workbench.ps1: `$VenvPython`→repo-root `.venv`; delete `requirements.txt` (World 1); `.gitignore` `.venv/`. **All one commit** (G3). Full suite + live-smoke; delete old-venv backup after green. **Structural key:** app-relative paths stay on `$PSScriptRoot`=`D:\Lab\Gepetto`; ONLY venv/uv anchor on repo root `D:\Lab` (`.venv` = `D:\Lab\.venv`, one level up). | `refactor(uv): cutover setup + launcher to uv, retire requirements.txt` |
| **AP-2b** | Docs cutover | master.md §3 Golden Paths → uv: Run-Tests (`uv run --locked python -m pytest` or `.venv` path, same test list + basetemp), Setup/Start venv path, DB-reconstruction preamble, any other `Gepetto\venv` reference. Separate doc commit (never mixed with code per commit discipline). | `docs(master): uv Golden Paths for BL-109 cutover` |
| **AP-3** | Live-Smoke | Start_Gepetto + health 8100/8000/8300/8200 + Caddy `/access/health` + one governed write E2E; setup-from-absent-env AND setup-on-existing-env. | — |
| **AP-4** | Findings collector | triage strays from AP-1/2; small → here, large → backlog | `chore(uv): bl-109 findings cleanup` |
| **AP-5** | Docs | master.md §6 (uv 0.11.28 observed on spark-509a, not yet in deploy path); BL-111 andock (Spark activate.sh + World 2 pyproject; first real aarch64 lock verification); tag `bl-109-uv-migration` on the final commit (no merge — direct on `master`) | `docs: bl-109 complete` |

**Rollback:** any AP going wrong → `git revert` the offending commit + `uv sync --locked` restores the prior environment in seconds (the property that makes the branch unnecessary). The renamed-aside old `venv` (AP-2) is the second net until the new `.venv` proves green.

**AP-4 findings (live, do not lose):**
- **External (repo-outside / gitignored) venv references — the cutover's blind spot [RESOLVED].** AP-2a repointed all IN-REPO tracked venv paths, but the old `D:\Lab\Gepetto\venv\Scripts\python.exe` was ALSO hardcoded in local MCP-launcher configs that no tracked-repo grep sees. **Every external MCP client that binds to Gepetto carries a hard venv path in its local start config** — a pattern, not a one-off. Confirmed + fixed: (1) **external_1** Claude Desktop MCP config (`claude_desktop_config.json`, user profile) — operator repointed `command` to `.venv` + restarted Desktop; (2) **external_2** ChatGPT tunnel (`Gepetto/EC/Tools/OpenAITunnelclient/start_chatgpt_mcp.cmd`, gitignored) — repointed to `D:\Lab\.venv\...` (takes effect on next tunnel start). Checked clean: desktop shortcut invokes `Start_Gepetto_Workbench.ps1` (script, no venv path — unaffected); no Task Scheduler entries. **Concept-gap lesson (durable):** a venv relocation must enumerate EXTERNAL consumers (Desktop MCP configs, tunnel launchers, shortcuts) living outside the tracked repo — a repo-grep is structurally blind to them. **BL-085 candidate:** replace the per-client hardcoded venv path with a stable indirect entrypoint (e.g. a `gepetto-mcp` launcher resolving the venv itself), so a future venv move never silently breaks external bindings.

**AP-1 migration detail (load-bearing procedure — verify each command against live uv 0.11.28; IST beats brief):**
1. Record live Python version + `pip freeze` (observed state).
2. Build a temp CLEAN venv on the same Python.
3. Install `requirements.txt` into it with the live-freeze as a **constraints** layer.
4. Diff clean closure vs. live-freeze under normalized identity (canonical name, lowercased, `-`/`_` folded, sorted).
5. Classify live-only packages: direct dep → add to `pyproject.toml`; transitive/orphan → drop. HARD STOP on any unclassified diff.
6. Cleaned closure → migration constraint; `uv lock`; capture locked set.
7. Drop constraint layer; `uv lock` again (pyproject changed); re-compare; `uv lock --check`.

---

## 7. Testing

**Golden-Path suite** (commit gate per AP): `cd D:\Lab; .\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto` (Admin-PowerShell; clear stale basetemp first). Baseline 3066 passed + 1 skipped. Post-cutover the runner python is `.venv`.

**BL-109 gate set:**
```
uv --version == 0.11.28          Python == 3.14.6 (live-frozen)
uv lock --check                  uv sync --locked
uv pip check                     git diff --exit-code -- uv.lock  (post-sync)
normalized freeze-identity       setup from ABSENT env  +  setup on EXISTING env
full suite 3066 + 1              live smoke: 5 health paths + 1 governed write E2E
```

**Import-gate** (proves Option A has no hidden CWD/PYTHONPATH dependency):
```powershell
cd D:\Lab
uv run --locked python -c "import Gepetto; import Gepetto.M2; import Gepetto.EC"
uv run --locked -m Gepetto.M2.service    # canonical start, NO PYTHONPATH crutch
```
If either fails, Option A is not wrong — a hidden CWD/import dependency exists that BL-109 must surface (AP-4 candidate).

**Manual verification:** run from the Windows dev host. No Spark test here (World 2 untouched); `uv sync` on the Spark target class is a BL-111 acceptance item.

---

## 8. Deferred (renegotiable, not hard exclusions)

- Device-Agent (World 2) uv migration → **BL-111** (activate.sh touched there anyway; first real aarch64 lock verification).
- Dependency version bumps → **BL-110**.
- Python interpreter bump → **BL-111**.
- ruff → **BL-112**.
- Bootstrapper vs. uv → **BL-085**.
- `src/` layout / `[build-system]` / lowercase rename / package-mode → **BL-113**.

---

## 9. Handoff (cold-start contract — the next chat resumes from here)

- **Status:** Triangle-approved, execution-ready. Blockers for AP-0: none.
- **What is decided (do not reopen):** §4. The 3 most-likely-reopened-in-error, flagged in-table: A (root ≠ later src-move), C (`.venv` not `venv`-pinning), D (universal lock, no win32 fence).
- **What is frozen ground truth (do not re-scan):** §2 — two-worlds deps, single `$VenvPython` def, no existing pyproject/setup.* at root, **live interpreter = Python 3.14.6 (AP-1a capture)**, stdlib-only bundle_verify. Read-only IST WO AP-1a was run (freeze/closure capture); its result: 46-pkg closure = exact version-identity, 23 live-only = orphaned `pip-audit` tree (excluded), 0 mismatches, live python 3.14.6.
- **What is open (verify live at implementation):** exact uv constraint-layer mechanism; whether any frozen wheel trips 0.11.28 ZIP-hardening; header-builder's current pyproject handling. (`.python-version` = 3.14.6, resolved by AP-1a; no longer open.)
- **What comes next:** AP-1 (the careful AP — cleaned-closure migration with operator HARD STOP), directly on `master` (no branch — see §6).
- **Sequencing:** AP-1 → AP-2 → AP-3 live-smoke → AP-4 findings → AP-5 docs; per-AP Golden-Path gate; operator runs git / pytest / smoke; executed in one sitting. Rollback = `git revert` + `uv sync`.
- **Baseline:** 3066 passed + 1 skipped (after BL-108); work directly on `master`.
- **Reference files:** this concept; `workspace/master.md` §3; `workspace/BacklogMaster.md` BL-109 card; downstream BL-110/111/112/085/113.

---

## 10. Work Orders (chat → Claude Code)

One WO per implementation AP (AP-3 live-smoke + AP-5 git/doc: chat does directly, no WO). WO lives only as a chat artifact — never committed.

- **Hard limit ≤ 5 KiB.** Over budget → split the AP.
- **Reference, don't restate** — point to §-anchors (§2 IST, §4 decision rows, the AP row), never re-explain concept semantics.
- **Contents:** goal (1-2 lines) · IST pointer (`file:line`/§-anchor) · 2-3 load-bearing gotchas · scope fences (what NOT to touch) · acceptance (tests/checks) · ready-to-run git block (operator commits; WO never commits).
- **Kinds:** AP-1 = implementation (writes pyproject/lock, runs migration) with an embedded read-only capture phase (the freeze/closure diff — its HARD STOP result comes back to chat before the lock is finalized). AP-2 = implementation (cutover). Both mark fences: touch only the §5 files; forbid everything under `EC/device_agents/`.
- **Executor is IST-first** — verifies live code before editing even when the WO points at a concept line (esp. the exact uv config keys, which §4 flags as verify-live).
