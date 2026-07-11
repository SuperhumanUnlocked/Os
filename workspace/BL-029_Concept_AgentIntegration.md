# BL-029 — Spark Repo Integration & Agent Deployability — Concept v1.0

**Status:** APPROVED — Triangle: Gemini sign-off (v0.6), ChatGPT items integrated, formal round 3 waived by operator (2026-07-11); 4b Coding-Invariants + 4c Governance + TA quality gate passed, adjustments integrated. Ready for persist + AP-0. | **Classification:** Module `EC` · Type `FEAT` · Scope `ARCH` · Size `L` · Maturity `READY` after sign-off | **Branch:** `feature/bl-029-agent-integration` | **Baseline:** 2838 green (shifts at AP-1 per C-9)

## 0. Premises
AI-for-AI, token-efficient. Cold-start contract: a zero-memory chat implements from this doc alone. IST frozen in §2 (repo: Executor report 2026-07-11, HEAD `7d3e366`; device: IST-B audit executed and frozen 2026-07-11, §2b). Scope renegotiable. No Risks/Fallback sections — safeguards live in the relevant AP.
**Operating constraint:** Planned Spark-Agent downtime is allowed during AP-7 migration and rollback testing; no dual-running bridge. Existing LLM containers may keep running, but lifecycle operations through the agent are unavailable in the maintenance window. Every prior AP must remain non-disruptive to the live Spark.

## 1. Context & Goal
The Spark Agent + runtime profiles live in a separate repo (`D:\Lab\Spark`, remote `gepetto-spark`) solely because git push/pull was the easiest deploy channel to the DGX Spark. This blocks: BL-036 (multi-device — needs a scriptable "deploy agent to device X" primitive), BL-063 (one-system tracing), and the future automation chain.

**Goal:** The separate repo ceases to be an active repository and source of truth. The agent lives in the main repo as an identity-neutral, platform-extensible component. The operator deploys/updates agent + target-typed profile bundles to a network device via one scripted, versioned, rollback-capable channel. Spark runs afterward exactly as today. **Out of scope:** DB schema incl. client↔agent link (owner: Client-Registration BL, §8), discovery, registration, automation triggers, additional platform adapters, pull delivery (bundle keeps it possible), profile-only deployment (deferred — every bundle carries an explicit agent+profile pairing even when the agent version is unchanged), dependency tooling (BL-081 untouched).

**Gate (Step 2b): PASS** — Q3 unblocks BL-036; Q2 eliminates the two-repo split + stash/pull/reinstall cycle (master.md:344-356) incl. its root cause (P-1).

## 2. IST-A repo (frozen — do not re-scan)
- **Repo:** 87 tracked files. Agent = FastAPI app `agent/app/**` (~2.9k LOC), entry `app.main:app`, port 8000. Deps unpinned (fastapi, uvicorn[standard], pyyaml, pydantic, httpx, requests, pytest). 16 YAML specs read live per request; **spec_loader resolves `__file__`-relative (spec_loader.py:36) — breaks under the split layout without D-11.** 18 profile scripts (1615 LOC). `tools/` 5.9k-LOC bench harness unreferenced by deploy chain. `Archiv/` superseded. **IST correction 2026-07-11 (on-device du):** tracked but not itemized in the original inventory — `router/` (legacy pre-vNext router, operator-confirmed obsolete) and `backups/` (single tarball 2025-12-06); both classified archived-repo fate, not migrated.
- **Platform-specific surface = two touchpoints:** runtime.py shells `systemctl` (:117-161, sudoers :120,136); docker_inspector.py shells docker CLI. Rest platform-neutral.
- **Windows→Spark coupling HTTP-only** (`spark.endpoint`/`GEPETTO_SPARK_HOST`: loader.py:53,252-308; runtime.json:18,22; M2/service.py:139,169,809; runtime_manager.py:453,622; _health.py:64; _agent_helpers.py:17-39; api/ollama.py:114-316; heavy.py:288). Fold-in breaks zero functional code; master.md golden paths (184,336,344-356) + docs change.
- **Three on-device locations today:** checkout `/home/gepetto/gepetto-spark/` (systemd WD+venv), `/opt/gepetto/profiles/`, `/tmp/gepetto_run_*.json`.
- **Deviations of record:** port 8000 doubles with S2 Router (→ C-6v2); stale `D:\ai\spark` README path (fix, don't propagate); comment_inventory regenerable.

## 2b. IST-B device + P-1 (frozen — audited/classified 2026-07-11, read-only)
- **Privileges:** NOPASSWD only `systemctl {start,stop} ollama`; gepetto additionally `(ALL:ALL) ALL` password-gated → D-5v2 split.
- **Ownership:** `/opt/gepetto` root-owned 0755; only `profiles/` gepetto-owned → privileged one-time step in interactive bootstrap.
- **Unit:** installed `spark-agent.service` byte-identical to repo (no drift); active/enabled; env = PATH only (no GEPETTO_* vars) → D-11 empirically mandatory.
- **Runtime confirmed:** Ubuntu 24.04.4 aarch64; python3 3.12.3; docker 29.2.1 + NVIDIA runtime + ctk 1.19.1; live venv 78 pkgs / 4.8G — **evidence for compatible versions, NOT the lock source (D-9v2)**; agent live on :8000.
- **venv = symlink to system python** → per-release venvs isolate dependencies, not the interpreter (recorded limitation, D-4).
- **Ollama:** installed, disabled+inactive — on-demand toggle by design; not an always-on dependency.
- **Disk:** single partition, 2.0T free, shared with 1.1T hf-cache → retention rule D-4.
- **Secrets/cache confirmed** (secrets.env 0600; hf-cache present).
- **P-1 RESOLVED:** all 25 tracked deltas mode-only (+x); machine-local values already externalized in committed content (secrets.env sourcing, tilde cache path, port variable) — historical stash/pop protected exec bits, not values. Untracked `prompts/`+`results/` operator-ruled obsolete, deleted on device 2026-07-11. Fold-in source = Windows checkout at HEAD `7d3e366`, confirmed content-equal to live device. **Acceptance criterion (all deploy APs): deployed profiles run UNMODIFIED; every machine-local value arrives via env/secrets/manifest.**

## 3. Design

**D-1 Home & three-layer structure** *(amended 2026-07-11, AP-6 finding F3 — IST beats concept: the deployed launch contract `uvicorn app.main:app` @ agent root makes every agent-root sibling a TOP-LEVEL package; a sibling `platform/` shadowed stdlib `platform` and broke 3-dot relative imports on device. The seam relocated UNDER `app/` — semantics unchanged, it ships with the agent anyway; C-7 untouched; BL-036's adapter becomes `app/platform/windows/`)*: `Gepetto/EC/device_agents/`
```
app/                      # Layer 1a: platform-neutral core — ONE codebase
  platform/linux/         # Layer 1b: seam INSIDE app (deployed-launch constraint, F3) —
                          #   service_manager.py (systemctl), container_inspector.py (docker CLI)
targets/                  # Layer 2: target-TYPE deployment artifacts. dgx_spark =
  dgx_spark/              #   product class (GB10/Linux/arm64), NOT the unit.
    manifest.yaml         #   Fields: platform key, arch, agent bind host+port
    scripts/              #   (default 8000), on-device layout, prerequisite
    specs/                #   expectations. NO min_agent_version (→ profile bundle,
                          #   D-12). NO hostnames/IPs/users. Naming: "profiles" =
                          #   the whole bundle; shell scripts live in scripts/.
                          #   Consistent chain: targets/<type>/scripts → bundle
                          #   scripts/ → /opt/gepetto/profiles/current/scripts →
                          #   GEPETTO_SCRIPTS_DIR. Same for specs.
deploy/                   # Python CLI + unit TEMPLATE + bootstrap
tests/  FACT_SHEET.md
```
No agent implementation or platform logic under `targets/` (the shell scripts ARE code — they are target artifacts, not agent logic). **TA validation (quality gate, passed):** TA §3a defines device-local agents as runtime executors WITHIN EC, S2-driven over HTTP, never in the inference path — this concept implements that section; deploy channel is lifecycle-only. TA's Agent-Taxonomie ("Agent1/Agent2" per device) names Layer-3 *instances* — mapping: TA "Agent2" = deployment `agent_internal_2` on target type `dgx_spark`.

**Device binding (gitignored `deployment_targets.local.yaml`)** — keyed by free deployment name; identity = fields, never keys; **deploy-time INPUT, never the runtime source of truth on the device** (that is `identity.json`, D-8):
```yaml
spark:
  target_type: dgx_spark
  host: spark-509a
  ssh_user: gepetto
  service_user: gepetto      # explicit; defaults to ssh_user, service_group likewise —
  service_group: gepetto     #   documented default, never silently assumed
  client_id: internal_2
  agent_id: agent_internal_2
  device_id: <provisioned-stable-id>   # NEVER derived from hostname/IP
  device_name: spark-509a
```
`client_id`/`agent_id`/`device_id` mandatory for internal device deployments.

**D-2 What migrates (closed):** `agent/app/**` → `app/` + `platform/linux/`; `profiles/**`→`targets/dgx_spark/scripts/`, `agent/specs/`→`targets/dgx_spark/specs/` (stale README path fixed); FACT_SHEET migrated+updated; new deploy doc. Not migrated: `tools/`, `router/` (legacy), `backups/`, `Archiv/`, matrices/benchmark/historical ops docs → archived repo.

**D-3 CLI contract (closed):** canonical = Python CLI `python -m Gepetto.EC.device_agents.deploy`; PS at most thin wrapper.
- `build --target-type dgx_spark --output <path>` → immutable bundle + release manifest (`release_id`, `agent.version`+`platform`+`target_type`, profile-manifest: `bundle_version`+`min_agent_version`+per-profile spec/start/stop pairing, per-file sha256). Agent and profile versions separate; **every bundle = explicit agent+profile pairing** (profile-only deploy deferred).
- `deploy --target <name> --bundle <path>` → provisioned device presumed; installs exactly the supplied bundle.
- `bootstrap --target <name> --bundle <path>` → check prerequisites → create layout → write `identity.json` from binding → install unit from template → stage bundle → first activation (D-4 first-deploy semantics) → enable/start → verify.
Bundle is channel-agnostic (future pull = same artifact, docked not built).

**D-4 On-device contract (staged, atomic-window, coupled, rollback-capable, idempotent):**
```
/opt/gepetto/device-agent/releases/<release-id>/{app,platform,requirements.lock.txt,venv,release-manifest.json}
/opt/gepetto/device-agent/{current,previous} -> releases/...
/opt/gepetto/device-agent/config/identity.json          # provisioned identity (D-8)
/opt/gepetto/profiles/releases/<bundle-id>/{scripts,specs,profile-manifest.json} + {current,previous}
```
- **Per-release immutable venv**, built in staging before activation; unit execs `current/venv/bin/python`. Rollback restores code+deps together. (Limitation: venv symlinks the system interpreter — dependency isolation, not interpreter isolation.)
- **Coupled activation as ONE uninterruptible remote script on the target** (single bash unit — an SSH drop between the two flips must not leave a half state): process-bound `flock` → stop service → stage+validate BOTH (hashes, manifests, D-12 check) → flip BOTH `current` → start → verify `/health`+`/info` version match → on failure flip BOTH to `previous` → restart → release lock.
- **First deploy (no `previous`):** stage → validate → create `current` links → start → verify. On failure: stop → remove `current` links → keep staged release for diagnosis (or remove deterministically) → leave service stopped/disabled → report `FIRST_ACTIVATION_FAILED`. No rollback is claimed where no prior state exists.
- **Idempotency:** requested release+bundle already active & hashes identical → verify, report `UNCHANGED` (no rebuild, no flip). Already staged & hashes identical → reuse staging. Same ID, different hashes → hard integrity failure. Concurrent deploy → structured `DEPLOYMENT_BUSY` (flock is process-bound; an aborted process leaves no permanent lock).
- **Exec bits:** remote install chmods +x all scripts on stage — mandatory (bundles built on Windows/NTFS carry no Unix exec bits).
- **Retention:** keep `current`+`previous`; older pruned on successful deploy (~4.8G/venv, shared partition).
- Layout lives in the target manifest, not the platform seam. In-place overwrite is NOT the contract. Minimalism fence: symlinks+hashes+single-step rollback; no orchestration framework.

**D-5v2 Bootstrap & privilege split (closed):**
- **Bootstrap = INTERACTIVE** (operator present; password-gated sudo acceptable): create `/opt/gepetto/device-agent` + chown, write `identity.json`, install unit from template, `daemon-reload`, `enable`; then unprivileged: layout, per-release venv from lock (**runner uses generous timeouts — venv build of ~78 pkgs takes time; the host must not kill the remote process as idle**), first deploy, start, verify.
- **Update = NON-INTERACTIVE, exactly three NOPASSWD rules** (service name per C-12):
  `gepetto ALL=(ALL) NOPASSWD: /usr/bin/systemctl stop gepetto-device-agent, /usr/bin/systemctl start gepetto-device-agent, /usr/bin/systemctl restart gepetto-device-agent`
  No NOPASSWD cp/daemon-reload/enable — unit changes re-run the interactive bootstrap step. Operator sets the rules once (AP-7 preflight); bootstrap preflight verifies. Existing ollama rules unchanged.
- Preconditions **checked, never created**: SSH, user, python3, docker+NVIDIA toolkit, Ollama installed (on-demand, not running), secrets present, the three NOPASSWD rules. Bare-device verification = BL-036; here: clean prefix on Spark.

**D-6 Archive-last:** old repo archived only after AP-7 live smoke; golden path switches at AP-9.

**D-7 Tests (closed):** neutral core tests → Golden Path suite (baseline fixed AP-1); Linux calls via seam with mocked/injected I/O; real systemd/docker = live smoke.

**D-8 `/info` (inventory; liveness stays `/health`) — data sources CLOSED:** `/info` is constructed from exactly three on-device sources: agent fields from `current/release-manifest.json`; profile fields from `profiles/current/profile-manifest.json`; identity fields (`client_id`,`agent_id`,`device_id`,`device_name`) from provisioned `config/identity.json` (written by bootstrap; changing it is a deliberate provisioning act, never a side effect of updates). The Windows binding file is deploy input only. **Ownership (Governance R1.1.7, by effect):** `identity.json` is EC-owned operational deployment binding, ADVISORY — the authoritative owner of `client_id` remains `governance.db` (MK-owned). `identity.json` is reporting input for `/info` and NEVER an authz input; the agent derives no permissions from it. Response:
```json
{"agent_version":"1.0.0","profile_bundle_version":"2026.07.11.1","release_id":"...",
 "platform":"linux-arm64","target_type":"dgx_spark",
 "client_id":"internal_2","agent_id":"agent_internal_2","device_id":"...","device_name":"spark-509a"}
```

**D-9v2 Dependencies (closed — lock provenance):** `requirements.txt` = curated direct deps. `requirements.lock.txt` = full exact pin set, **resolved in a CLEAN Linux-ARM64 Python-3.12 environment on the target class — never on Windows, never by freezing the 78-pkg live venv** (evidence, not source). Procedure (AP-1, device-side): curate direct deps → clean temp venv on Spark → install directs → emit lock → build second clean venv from lock ONLY → run agent tests there → commit lock to main repo. Deploy/bootstrap install exclusively from the lock. No new dependency tool (BL-081 untouched).

**D-10 Profile SoT unchanged:** location+deployment change; semantics+SoT rules do not; manually curated until BL-050.

**D-11 Path contract:** `spec_loader` resolves via `GEPETTO_SPECS_DIR`, repo-local default for development. Deployed unit binds `GEPETTO_SPECS_DIR=/opt/gepetto/profiles/current/specs` and `GEPETTO_SCRIPTS_DIR=/opt/gepetto/profiles/current/scripts`.

**D-12 Compatibility guard:** `min_agent_version` lives ONLY in the profile-bundle manifest (per-bundle property, not a hardware-class property). Deploy validates it against the agent release being activated **before** any flip. **Versions follow SemVer and are compared as parsed versions, never lexicographically.** Single field, no matrix.

**D-13 Service name:** unit = `gepetto-device-agent.service` — device-neutral, uniform across all future Gepetto devices (C-5 consistency; `spark-agent` carried device identity into the generic contract). AP-7 installs the new unit, then controlled disable of the old `spark-agent.service`. Sudoers rules target the new name (D-5v2). **Lifecycle classifications (Governance R1.4):** old `spark-agent.service` = Deprecated-with-replacement (trigger: AP-7 smoke green; removal AP-9); old repo = archived per C-2 (read-only, reversible); on-device layout migration = One-shot-completed (removed after execution); deploy CLI + manifests + identity.json = Productive (consumers: operator now, Client-Registration BL later).

## 4. Decisions (closed)
| # | Decision |
|---|----------|
| C-1 | Flat import; history stays in archived repo. |
| C-2 | Archive only after proven live deploy. |
| C-3 | Profiles ride the same channel, versioned separately from agent; every bundle = explicit agent+profile pairing (profile-only deploy deferred). |
| C-4 | Persistent client↔agent model owner = Client-Registration BL; BL-036 consumes; BL-029 = deployment contract without persistence. |
| C-5 | Identity never in tree. Target folders = hardware classes; device+identity binding = local config (deploy input) + provisioned identity.json (runtime), later DB. |
| C-6v2 | Port + bind host parametrized via manifest + unit template (Spark default 8000). ProArt collision pre-solved. |
| C-7 | No adapter framework; seam only; abstraction earned at second platform. |
| C-8 | Deploy = staged, hash-validated, per-release venv, coupled single-script activation, first-deploy semantics, idempotent, flock-guarded, single-step rollback. Canonical entrypoint Python CLI. Channel: push (closed). |
| C-9 | Bootstrap mandatory + interactive (D-5v2). Core tests in Golden Path (D-7). Lock-only installs with clean-ARM64 provenance (D-9v2). |
| C-10 | Path contract D-11 + compat guard D-12 (SemVer-parsed) are part of the runnable definition. |
| C-11 | Privilege split: bootstrap interactive (all privileged one-time steps), update non-interactive with exactly three NOPASSWD rules (stop/start/restart, name per C-12). |
| C-12 | Service renamed `gepetto-device-agent.service`; old `spark-agent.service` retired in AP-7. Operator-overridable until AP-5; sudoers lines depend on it. |

## 5. Affected Files
New subtree per D-1; `.gitignore` + binding template; spec_loader env-parametrization; master.md §3 (deploy golden path, repo map, key dirs, service name); comment_inventory regenerate; **BacklogMaster.md** (AP-9). Spark repo frozen→archived. Device: one-time migration to D-4 layout + unit rename (AP-7).

## 6. Work Packages (DoD every AP: V1.4 headers on imported/new files without breaking native parser/exec format; full suite green)
| AP | Content | Exit |
|----|---------|------|
| 0 | Branch in MAIN repo only (`feature/bl-029-agent-integration`). Spark repo receives ZERO commits this BL (frozen fold-in source) → no branch there; instead freeze tag `bl-029-fold-in-source` at HEAD `7d3e366`, pushed. Old deploy path stays fully operational as fallback until AP-7 smoke (D-6). | branch + tag exist |
| 1 | P-1 satisfied (fold-in source = Windows checkout at HEAD `7d3e366`). Behavior-preserving flat import agent code+tests → `app/`+`tests/`; imports adjusted; **D-9v2 clean-ARM64 lock procedure executed device-side, lock committed**; suite integration (D-7) — new baseline fixed | suite green |
| 2 | `profiles/**`→`targets/dgx_spark/scripts/`, specs→`specs/`; target manifest (port, layout — NO min_agent_version); **D-11 env contract in spec_loader**; bundle+profile manifest schemas (min_agent_version here) + pairing/hash/schema validation | suite green |
| 3 | Extract `platform/linux/` seam; responses byte-identical; seam tests (mocked I/O) | suite green |
| 4 | `build`: versioned bundle + manifests + hashes; **remote activation as ONE uninterruptible target-side script**: per-release venv in staging, coupled flip, dual rollback, **first-deploy semantics, idempotency table, flock** | suite green; review |
| 5 | `deploy`+`bootstrap` per D-3; full binding schema incl. service_user/group; **identity.json write**; unit template (new name C-12, port/paths/D-11 env); `/info` from three sources (D-8); **generous remote-runner timeouts (venv build)** | suite green; review |
| 6 | Dry-run/local contract tests: build→validate→stage→coupled flip against local prefix; both rollback paths; **same-release no-op (UNCHANGED), conflicting-hash failure, first-install failure, stale/interrupted-deployment (flock) cases** | suite green |
| 7 | **Live deploy to Spark:** operator sets three NOPASSWD rules (C-11/C-12) → interactive bootstrap (clean prefix, then real layout incl. migration) → **old `spark-agent.service` DISABLED but unit file + old checkout KEPT (fallback = re-enable, one command; removal deferred to AP-9)** → non-interactive update-deploy proof → `/health`+`/info` match → profile start/stop via S2 → **safe rollback fault injection** | smoke green |
| 8 | Findings Collector (grab-bag) | triaged |
| 9 | Archive old repo (remote archived read-only = reversible; local folder → `Z_Archiv`); device cleanup: old unit file + old checkout `~/gepetto-spark` removed; docs: master.md + FACT_SHEET + **BacklogMaster (BL-029 card final, BL-036 dependency rewrite + ownership removal, Client-Registration card, Router→M2 deletion)**; merge `--no-ff`; tag | merged |

## 7. Testing
Per-AP gate = full Golden Path suite (baseline fixed AP-1). Live smoke AP-7 = hard merge gate. Smoke: bootstrap (clean prefix) → deploy → `/health`+`/info` version match → S2 profile start/stop → manifests → forced-failure dual rollback → idempotent re-deploy (`UNCHANGED`). AP-3 behavior-preserving: byte-identical responses.

## 8. Deferred / Docking
- **Client-Registration BL (BL-106, persistent-model OWNER):** device model (agent mandatory for internal device-clients only), discovery, client creation, naming, client↔agent link, agents table — consumes D-8 `/info` + identity.json + D-3 versioning + binding schema as ready inputs.
- **BL-036:** consumer of deploy primitive + registration model; `platform/windows/` lands there; port collision pre-solved; card cleanup at AP-9 (BL-051 gate entry deleted; BL-062 compressed to one-line consumes; BL-085 HARD + BL-058 unchanged).
- **Automation chain (docked, no home):** pull delivery over same bundle; profile-only deploy subcommand if churn warrants.
- Router→M2 thread: deleted. tools/: archived repo.
- **AP-8 findings ledger (accumulating during execution):** F1 (AP-3): `container_running` route in runtime.py holds an inline `docker inspect` subprocess — a THIRD platform touchpoint (IST-A undercount, §2 said two); move behind the seam into `container_inspector`. F2 (AP-3): legacy `Calls:` header refs `Gepetto.Spark.Agent.*` in failure.py/classifier.py/resolver.py — update to new component identity.

## 9. Handoff (cold-start)
Decided: C-1..C-12, D-1..D-13 all closed. Frozen: §2 IST-A + §2b IST-B/P-1. Approved: Triangle (Gemini v0.6 sign-off; ChatGPT items integrated; round 3 waived by operator), 4b/4c/TA gates passed 2026-07-11 (identity.json ownership fence in D-8, lifecycle classifications in D-13, TA §3a mapping in D-1 are the gate adjustments). Open: none (C-12 operator-overridable until AP-5). Next: AP-0 (branch + freeze tag). Reference: master.md §3, BacklogMaster BL-029/BL-036/BL-106, TA §3a.
