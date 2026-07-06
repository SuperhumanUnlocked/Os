# BL-087 — ChatGPT Desktop Integration via Secure MCP Tunnel

**Status:** concept, pre-branch. Transport live-proven. Stufe 1 = first AP after Triangle approval. Open checkpoints B/C close during the Stufe-1 live run. `workspace_root`/`tunnel_id`/runtime-key are machine-local, never committed.

## Executive summary

ChatGPT joins Gepetto as a second external MCP client (`external_2`) over OpenAI's **Secure MCP Tunnel**: the local `tunnel-client` daemon reaches Gepetto's *existing* stdio MCP adapter via `--mcp.command`, so ChatGPT consumes the same manifest-driven tool projection as Claude (`external_1`). **No HTTP-MCP server, no SDK bump, no REST bridge, no format wrapper, no launcher change.** Work splits into **Stufe 1** (code-neutral: provision `external_2` via existing CLI mutators + tunnel smoke, read+write, reversible) and **Stufe 2** (code: a `set-visible` CLI mutator for Governance-tab steerability, annotation projection *iff* the live scan needs it, and a small **manual** desktop-linkable tunnel-start file). Tunnel **UI start/stop → BL-094** (needs BL-036/Agent_1). Spare-client cleanup → **BL-079**.

```
ChatGPT (Desktop/Web)
  |  MCP over HTTPS (outbound; server stays private)
  v
OpenAI hosted tunnel endpoint
  |  tunnel-client long-polls + forwards JSON-RPC
  v
tunnel-client.exe          (local daemon, --mcp.command)
  |  spawns child, injects external_2 ENV (via .cmd wrapper OR profile; see C)
  v
python -m ...mcp_adapter   (existing stdio adapter, ACCESS_CLIENT_ID=external_2, anchor chatgpt-01)
  |  same manifest-driven 15 tools as external_1; shared OperationRouter/AccessService
  v
governance per operation: workspace_root + anchor + read/write auto-approve posture
```

Phase 2 of the adapter/tool split (Phase 1 = BL-090). Consumes BL-062 (identity/`process_anchor`) and BL-090 (manifest-driven MCP projection); does not re-solve either.

## Premises

- **Delegation:** implementation APs → Claude Code (Work Order); Mirko commits and runs all live/tunnel/ChatGPT steps (no agent can act in the OpenAI account).
- **Capability-preserving:** exposes BL-090's existing read + governed write + delete to a second client; redefines no tool.
- **Cost — observed-null, not proven:** the runtime key is a tunnel control-plane credential, not a paid inference key; the operator has no billing info on file, so a billable route would fail rather than charge. Treat a successful read/write as a *positive signal*, not an acceptance proof (OpenAI pricing may change).

**Glossary:** S1 = file service (EC). MCP adapter = `mcp_adapter.py` stdio server. `tunnel-client` = OpenAI's local outbound daemon (Go, v0.0.10). external_1 = Claude. external_2 = ChatGPT. Anchor = `ACCESS_ADAPTER_ANCHOR` env, matched to `process_anchor` in `governance.db`.

---

## 0. Setup (do once)

| Purpose | URL |
|---|---|
| Create/manage tunnel → **tunnel_id** | `https://platform.openai.com/settings/organization/tunnels` |
| **Runtime API key** (restricted: Tunnels Read + Use) | `https://platform.openai.com/settings/organization/api-keys` |
| ChatGPT connector settings (Developer Mode) | `https://chatgpt.com/#settings/Connectors` |

- The Platform tunnels download link **redirects to the GitHub release** (`openai/tunnel-client`) — GitHub is the source. Not the pypi `tunnel-client` (unrelated package). Not `go get` (SDK only).
- The runtime key is a **control-plane handshake credential** (Tunnels Read+Use), not an inference key. Its full value shows **once at creation**; the list view is masked and fails with `401`.
- The tunnel must be associated with the **ChatGPT workspace** where the connector is created, or it won't appear in the picker.

**Install (Windows, verified):** download the `windows-amd64` zip + `SHA256SUMS.txt` from the v0.0.10 release, verify the hash, expand. Verified reference (v0.0.10 windows-amd64) SHA256 `5e64a056f1d96786da0a6f8db1da5f5f4a03fd19a90d951a25cf2ca8d9093d00`; re-verify against the release's own `SHA256SUMS.txt` for any other version — never skip.

**v0.0.10 CLI quirks (differ from OpenAI onboarding docs):** `help <topic>` and bare `quickstart` error; use `--help` / `run --help` for authoritative flags. Embedded stub = `run --embedded-mcp-stub`. `--mcp.command` expects `command=<path>`. Health/UI default port `8080` **collides with Caddy (S4)** → use `--health.listen-addr 127.0.0.1:8085`.

---

## 1. Context

ChatGPT integrates over **MCP** (not the OpenAI function-calling API), so it consumes the same manifest-driven projection as external_1 — no format wrapper. The one genuinely-open question (how ChatGPT's remote MCP reaches Gepetto's stdio-only server) is resolved: the tunnel-client reaches a private MCP server **over stdio** via `--mcp.command`, spawning the existing adapter as a child. So external_2 enters as a **stdio external** — identical shape to external_1 — and the BL-062 AP-4 `process_anchor` gate applies unchanged (NOT re-opened).

## 2. IST — ground truth

### 2.1 Gepetto side (file:line)

- Bundled `mcp` = **1.28.1**; `FastMCP` has `streamable_http_app()`+`sse_app()` → an HTTP-MCP fallback (A2) would need no SDK bump. Not needed for A1.
- stdio adapter: `Gepetto/EC/file_service/adapters/mcp_adapter.py` → `main()` (`:1029`) reads `ACCESS_CLIENT_ID`, builds `MCPAdapter`, `register_tools`, `mcp.run()`.
- **Env contract:** `ACCESS_CLIENT_ID` (fatal if unset, `:1032`→`:163`); `ACCESS_ADAPTER_ANCHOR` (external-only, fail-closed, `:207`, matched vs. active `client_bindings`, BL-062 AP-4); `PYTHONPATH` = repo root. Optional `GEPETTO_MCP_DEBUG` (`:183`).
- external_1 launch reference: `claude_desktop_mcp.json.template` — `<repo>/venv/Scripts/python.exe -m Gepetto.EC.file_service.adapters.mcp_adapter`, env `ACCESS_CLIENT_ID`+`ACCESS_ADAPTER_ANCHOR`+`PYTHONPATH`.
- external_2 anchor already provisioned (BL-062 AP-6): `process_anchor = chatgpt-01`, active. **But** `display_name`/`workspace_root` are unset — see §3.6 (hard blockers).
- `access_poll` = MCP `tool` exposure-kind (BL-090 AP-2) → write-approve loop works over MCP. (A REST bridge would not expose poll as a tool — a decisive reason B was rejected.)
- **MCP has no per-client tool allowlist:** `register_tools` (`:1015`) registers all 15 tools unconditionally; `worker_policy.yaml` is worker/S5-only. `denied_tools`/`allowed_tools`/BL-093 are irrelevant to the MCP path.

### 2.2 OpenAI / tunnel side (doc-cited research)

- Credential = Platform runtime key (`CONTROL_PLANE_API_KEY`, Tunnels Read+Use) + tunnel_id. Not a subscription token, not an inference key.
- Billing: ChatGPT-app tool calls run on the ChatGPT subscription; no per-token API billing for that surface (OpenAI never states it in one sentence — verify on first use).
- Transport modes: `--mcp.command` (stdio, spawns child) vs `--mcp.server-url` (HTTP). Both in v0.0.10.
- Child-env injection: not a documented first-class flag → a wrapper that sets env then launches is the sanctioned pattern (or the profile, see C).
- Surface: Developer Mode + MCP app + Tunnel connection confirmed on the **Windows Desktop app** (operator-verified), web-first setup.
- Auth modes: None / OAuth / Mixed. "No Auth" = ChatGPT sends no user credential; it does not disable Gepetto's own gate. OAuth would require Gepetto to be an OAuth resource server (not present today).
- Tool annotations: ChatGPT expects `readOnlyHint`/`destructiveHint`/`openWorldHint`; missing/null *may* be a scan validation error → Checkpoint B (the stub scanned fine without them, so severity unconfirmed — the live Gepetto scan decides).

### 2.3 Proven facts (live, 2026-07-05)

Full chain proven: **ChatGPT -> OpenAI -> tunnel -> local MCP -> tool scan -> schema render.** The stub connector "Gepetto Access" scanned its 3 tools with correct schemas. Binary SHA-verified. Port 8085 (8080 taken by Caddy). Credential pitfall recorded: a masked (list-view) key yields `401`; copy the full value shown once at creation.

**Stufe-1 live results (2026-07-06):** end-to-end proven with the real Gepetto adapter as external_2 — 15 tools scanned, `access_read` on `workspace/master.md` returned content (auto-approved), `access_write` correctly routed through `pending_confirmation` -> manual approve -> execute (write=0 posture holds over the tunnel). Checkpoints B (no annotation reject) and C (`--mcp.command` needs **forward-slash paths** on the live CLI) both closed.

**Operational invariants (live, load-bearing for the Golden Path):**
1. **Order: tunnel first, then create the connector.** The connector fetches the tool list **once at creation**, against the then-running server. `Manage -> Refresh` only re-checks the connection; it does **not** re-pull the tool list. (A connector created against the stub kept calling stub tool names -> `Unknown tool` even after Refresh, while the real adapter ran fine.)
2. **Tool-list refresh gap:** adding a Gepetto tool later is NOT auto-reflected in ChatGPT; the connector must be recreated. -> Observability issue, own backlog item (not BL-087).
3. **Chat scope:** only chats opened **after** a successful connector start load the tools. Pre-existing chats have no access.

**S1-5 concurrency (2026-07-06) — FAIL, surfaced a pre-existing governance defect (NOT a BL-087 blocker):** two governed requests pending at once (external_1 + external_2) did not coexist — the second displaced the first from the approval hub, and toggling approval-mode mid-pending froze the client. Read + single write/delete-approve all correct **sequentially**. This is a governance-core concurrency bug, not tunnel-specific — split to **BL-095**. **Stufe-1 verdict: GO for Stufe 2**, with a **sequential-only operating constraint** (no parallel governed writes across clients until BL-095 lands; record in master.md Golden Path).

---

## 3. Design

### 3.1 Transport (live-decided)

**A1 — Secure Tunnel → `--mcp.command` → existing stdio `mcp_adapter.py` as external_2.** Reuses the live-proven adapter, the BL-090 projection, and the shared executor/governance. Gepetto code delta ≈ 0.

| Option | Verdict | Reason |
|---|---|---|
| **A1** stdio via `--mcp.command` | **CHOSEN** | no bump; same projection as external_1; `access_poll` stays a tool; AP-4 gate unchanged; code ≈ 0 |
| A2 local HTTP-MCP via `--mcp.server-url` | fallback | `mcp` 1.28.1 supports it (no bump) but adds an entrypoint+port+bootstrap; only if A1 fails |
| A3 public HTTPS MCP | rejected | needless exposure; the tunnel exists to avoid it |
| B MCP-over-REST bridge | rejected | breaks `access_poll` tool exposure; re-forks the BL-090 declaration |

### 3.2 Identity (consumed, not rebuilt)

external_2 = stdio external → the spawned adapter presents `ACCESS_CLIENT_ID=external_2` + `ACCESS_ADAPTER_ANCHOR=chatgpt-01`, matched against the active binding. Anchor mismatch → fail-closed. This is the substantive protection, independent of the ChatGPT auth mode: even a No-Auth connector is gated by Gepetto's anchor + governance per call.

### 3.3 Wrapper — or none (C)

`--mcp.command` needs the adapter launched with `PYTHONPATH` + `ACCESS_CLIENT_ID=external_2` + `ACCESS_ADAPTER_ANCHOR=chatgpt-01`. Two shapes, decided at C:
- **Wrapper:** an ASCII `.cmd` (never `.ps1` — PS-5.1 encoding fragility, the BL-085 disease), git-tracked as a `.template` with placeholders (`{{REPO_ROOT}}`/`{{VENV_PYTHON}}`/`{{ANCHOR}}`), instantiated machine-local. No hard paths in the repo.
- **No wrapper:** if the tunnel-client profile (`init --profile`, gitignored) injects child ENV natively, drop the wrapper and put ENV in the profile.

**Checkpoint C** (S1-3): on the live CLI resolve (a) does `--mcp.command "command=<path>"` survive quoting, and (b) can the profile inject child ENV? (b)=yes → no wrapper.

### 3.4 Auth mode — solo → No Authentication (D closed)

Workspace is solo (operator confirmed) → **No Authentication**. Safe because the tunnel is outbound-only + bound to the operator's key/workspace, and Gepetto gates every op via anchor + `check_access`. **Persist to master.md:** if the OpenAI workspace ever becomes shared, No-Auth is insufficient → migrate to OAuth (downstream BL).

### 3.5 Restriction model

No MCP tool-list restriction (all 15 always offered). What gates external_2 = the per-client `clients` row, enforced per-op by `AccessService.check_access`: `workspace_root` + `read_auto_approve`/`write_auto_approve` + sessions/confirmation. A read-only posture, if wanted, is `write_auto_approve` + workspace scoping, not a shortened tool list. For this BL: `read_auto_approve=1`, `write_auto_approve=0` → writes route to the Hub workflow.

### 3.6 external_2 provisioning + visibility

`visible_in_ui` is a **UI-roster projection only** (`store.py:105`); it does not gate access. The real blockers are three `clients`-row facts:

| Fact | Current | Severity | Lever |
|---|---|---|---|
| `display_name` | `None` | **HARD** — adapter refuses init (`mcp_adapter.py:192`) + `check_access` denies `unoccupied_slot` (`:605`) | `client set-name external_2 "ChatGPT"` |
| `workspace_root` | `None` | **HARD** — `check_access` denies `no_workspace_assigned` (`:609`) | set to external_1's stored value verbatim (live `d:\Lab`) |
| `read/write_auto_approve` | `0/0` | soft — routes to manual Hub | `client set-approval` → read=1, write=0 |
| `visible_in_ui` | `0` | UI-only | **no CLI mutator exists** → build one (S2-1) |

The DoD wants external_2 steerable in the **Governance tab** like external_1/internal_2. Gap: there is **no `set-visible` mutator** (`cli.py` has set-name/set-approval/set-authz/… but no visibility setter) and topology carries no visibility field. → S2-1 builds a `client set-visible` CLI mutator (not a topology field — roster/visibility semantics belong to BL-079). **Do NOT raw-`UPDATE` the DB.**

**Governance-tab render (verified `governance-panel.js:513-544`):** filters clients only on `is_bound && visible_in_ui` (no `internal_` filter — that one is in the RuntimeLauncher = BL-094) and renders a generic `Client|Read|Write|Workspace Root` table; a comment names `external_2` as a placeholder awaiting visibility. So `set-visible` alone is expected to surface external_2 with full controls, no UI code — live UI check is the gate.

### 3.7 Not in scope

No ChatGPT widget/UI-bundle (tool-only). No OAuth resource-server (unless workspace becomes shared). No A2 unless A1 fails live. No changes to tool declaration/manifest (BL-090) or identity contract (BL-062). No spare-client deletion or fleet drift-check (BL-079). No launcher edit / auto-start (BL-094).

---

## 4. Decisions

| Decision | Rationale |
|---|---|
| **A1** (tunnel → stdio `--mcp.command`) | live-proven; reuses adapter+projection+executor; `access_poll` stays a tool; code ≈ 0 |
| external_2 identity consumed from BL-062 (`chatgpt-01`), AP-4 gate unchanged | stdio external = same shape as external_1 |
| Wrapper = ASCII `.cmd.template`, or dropped if the profile injects ENV (C) | BL-085 encoding fence; leaner if the profile suffices |
| **No MCP tool-list restriction** — per-op authz governs | MCP offers all 15; `worker_policy`/`denied_tools` are worker-only (BL-093 moot) |
| Solo → **No Authentication** | tunnel + Gepetto gate suffice; OAuth only if shared (downstream) |
| `set-visible` = **CLI mutator only**, not a topology field | topology/roster visibility semantics belong to BL-079 |
| Annotations projected from BL-090 `mcp_hint` **iff the live scan requires** | conditional; `read_only`→RO:true, `write`→both false, `destructive`→destructive:true, `openWorldHint:false` |
| tunnel-client home = `EC/Tools/OpenAITunnelclient/` (self-contained external interface) | **whole dir gitignored** (binary + credentials + wrappers + start files + log) — clean machine-local separation from Gepetto (operator decision 2026-07-06). Committed `runtime.json` carries only the relative default path key |
| Health/UI port ≠ 8080 (Caddy) → 8085 | live collision |

---

## 5. Affected files

| Item | Repo? | Change |
|---|---|---|
| `Gepetto/EC/Tools/OpenAITunnelclient/` (new dir) | **gitignored (whole dir)** | self-contained external interface: `tunnel-client.exe` (fetched+SHA), `tunnel.env` (machine-local credentials), `start_chatgpt_mcp.cmd` (adapter wrapper), `start_tunnel.cmd` + `start_tunnel.vbs` (background/windowless start), `stop_tunnel.cmd`, `status_tunnel.cmd` (running? + last log lines), `tunnel.log`. None tracked |
| `config/runtime.json` + `.gitignore` | committed | key `paths.tunnel_client_bin` = relative default `EC/Tools/OpenAITunnelclient/tunnel-client.exe` (auto-resolved by `loader.py`); `.gitignore` ignores the **whole** `Gepetto/EC/Tools/OpenAITunnelclient/` dir. No credential/tunnel_id in committed files |
| `config/loader.py` + prereq check | Gepetto | **tolerant** missing-binary handling (warn, not fatal like caddy `Start_Gepetto_Workbench.ps1:201-217`) — a missing tunnel must never block Gepetto boot (external_1 doesn't need it) |
| (start files, all inside the gitignored dir above) | machine-local | `start_tunnel.vbs` launches hidden/detached -> `start_tunnel.cmd` (loads `tunnel.env`, runs tunnel with **forward-slash** `--mcp.command` path, logs to `tunnel.log`); `stop_tunnel.cmd` kills it; `start_chatgpt_mcp.cmd` is the adapter wrapper the tunnel spawns. Wrapper may be dropped if the profile injects ENV (C) |
| `mcp_adapter.py` | Gepetto | B — only IF the live scan rejects on missing annotations (project from `mcp_hint`); else untouched |
| governance CLI (`cli.py`+`tooling.py`) | Gepetto/MK | S2-1 — `client set-visible` mutator + tooling fn + tests |
| `governance.db` external_2 row | live (CLI mutators) | S1-1 — `set-name`/`set-workspace-root`/`set-approval`; anchor already active |
| `runtime.local.json` / ENV | machine-local (gitignored) | `CONTROL_PLANE_API_KEY` + tunnel_id + profile name + optional health port |
| `master.md` §3 (+ security fence) | Gepetto | Golden Path "Start ChatGPT tunnel (external_2)" — §0 URLs/install + §10 recipe + fence (No-Auth = solo only; shared ⇒ OAuth) |
| `BacklogMaster.md` | Gepetto | BL-087 close (BL-094 already created) |

Governance-tab UI render: **no code expected** (§3.6) — untouched unless the live check fails.

---

## 6. Work Packages

DoD per AP: no dead code; Golden-Path green where Gepetto code changes; live-smoke (Mirko runs) where the tunnel/ChatGPT surface is touched. Stufe-1 APs open **after Triangle approval** (the live work to date is pre-concept IST).

### Stufe 1 — test integration (code-neutral, reversible)

Code-neutral ≠ state-neutral: S1-1 **mutates live governance state** via owned CLI mutators. Reversible (re-run the mutators to prior values, or `client deactivate external_2`); capture `client inspect external_2` first.

| AP | Title | Content | Gate |
|----|-------|---------|------|
| S1-0 | Branch | `feature/bl-087` from master | — |
| S1-1 | Provision external_2 | `set-name "ChatGPT"` (clears `unoccupied_slot`), `set-workspace-root` = external_1's value verbatim (clears `no_workspace_assigned`), `set-approval` read=auto/write=workflow. Both HARD gates must clear before any tunnel run | `client inspect external_2` |
| S1-2 | Local wrapper self-test | run the `.cmd` standalone (no tunnel): stdio server waits on stdin; immediate error → Gepetto/ENV, caught before OpenAI | adapter comes up clean |
| S1-3 | Tunnel + scan | stop stub; `tunnel-client run` with the wrapper (resolve C); ChatGPT connector Refresh → 15 Gepetto tools incl. `access_poll`; annotations accepted, no scan reject (B) | tools scanned |
| S1-4 | Read + write + cost signal | read (auto, flows); write → Hub workflow (pending→approve→execute); wrong/absent anchor → fail-closed. Record any Platform billing signal — success with no billing = positive signal only, not proof | full cycle + signal recorded |
| S1-5 | Concurrency | external_1 (stdio) + external_2 (tunnel) at once → pending-approvals stay per-client separated | isolated |

**Exit = go/no-go for Stufe 2.**

### Stufe 2 — full integration (code, after Stufe 1 green)

| AP | Title | Content | Gate |
|----|-------|---------|------|
| S2-1 | `client set-visible` mutator | CLI mutator + `tooling.set_visible` + tests; apply to external_2 (visible=1). No topology field (→ BL-079) | Golden-Path + test |
| S2-2 | external_2 in Governance tab | expected no UI code (§3.6): set-visible surfaces it with read/write/root controls. Live UI check is the gate; if it fails, fix only minimal generic client handling | live UI check |
| S2-3 | Annotations projection | **DROPPED (B closed positive, 2026-07-06).** Live: S1-3 scan accepted all 15 tools with no annotation reject, AND S1-4 write UX was clean (no exaggerated ChatGPT per-tool warnings without hints). So neither the scan nor the UX needs `readOnlyHint`/`destructiveHint` projection. No code. | — (n/a) |
| S2-4 | Manual tunnel-start file | small desktop-linkable ASCII start file, background/windowless (closing a window must not kill the tunnel), credentials from machine-local channel, logs to file; standalone, no launcher edit | live (double-click → persistent tunnel; core start unaffected) |
| S2-5 | Placement + persistence | **Placement DONE:** `EC/Tools/OpenAITunnelclient/` (whole dir gitignored, self-contained: binary + tunnel.env + wrappers + start/status/stop). **Config key + loader tolerance (Teil A): NOT introduced here** — BL-087 uses no `paths.tunnel_client_bin`, the start file is self-contained, so nothing in Gepetto config depends on the tunnel and there is nothing to make tolerant. The key + loader tolerance land in **BL-094** (where the config/UI binding is built). **Provisioning persistence (Teil B): → BL-094**; BL-087 ships a **recreate recipe** in master.md §3 instead of a persistence mechanism. | done |
| S2-6 | Findings collector | No open findings requiring code. Live surfaced two items, both already docked: governance concurrency → **BL-095**; tool-list refresh gap (connector must be recreated for new tools) → observability, noted (no BL yet, low value). | done |
| S2-7 | Docs + merge | master.md §3 Golden Path (manual tunnel start + external_2 recreate recipe + No-Auth=solo security fence); BL-087 close (card+index removed); concept moved to `workspace/finished/`; `--no-ff` merge + tag `bl-087` | — |

**Checkpoints — all closed:** B (annotation emission: no reject, dropped S2-3), C (`--mcp.command` needs forward-slash paths; profile-ENV-injection not needed — the `.cmd` wrapper works). A/D/E/H closed earlier.

**Status: BL-087 complete.** S1-1..S1-5 + S2-1..S2-7 done. Deferred by design: UI tunnel start/stop + config/persistence → BL-094; governance concurrency → BL-095; spare-roster cleanup → BL-079; Caddy relocation/version → BL-085.

---

## 7. Testing

- **Automated (Stufe-2 code):** `set-visible` mutator test (S2-1); annotation projection assertions (S2-3, iff built). Full Golden-Path suite (baseline 2760).
- **Live (Mirko):** stub chain (done); local wrapper self-test; tunnel scan (15 tools + `access_poll`, annotations accepted); read (auto) + write (Hub workflow); wrong-anchor → fail-closed; cost signal recorded (positive signal, not proof); concurrency isolation; Governance-tab controls work for external_2.

---

## 8. Deferred (boundaries)

| Item | Where |
|---|---|
| UI tunnel start/stop (ClientLauncher control) — needs a local spawner (Router delegates to Agent2; none in-repo) | **BL-094** (hard-depends on BL-036/Agent_1 + BL-087) |
| Spare-client deletion + fleet roster/visibility drift + `active⇒visible` rule + `visible_in_ui` field-vs-derived | **BL-079** (BL-087 builds the `set-visible` lever it reuses) |
| Launcher robustness rebuild (`.exe`/engine-independence) | **BL-085** (BL-087 does not touch the launcher → no coupling) |
| Relocate Caddy `EC/caddy/` → `EC/Tools/` for structural consistency (flat `EC/caddy` is unfortunate; tunnel now sets the `EC/Tools/` precedent) | cleanup idea → dock to **BL-085** (already touches `setup.ps1`/`runtime.json`/`.gitignore`); NOT BL-087, own testable change. Operator to confirm before docking |
| `denied_tools` enforce-or-retire | **BL-093** (worker-only; moot for MCP) |
| tunnel-client upgrade policy (release cadence + SHA ownership) | **BL-085** (or a one-line master.md note at close) |
| OAuth resource-server (if workspace becomes shared) | own BL, A2-coupled |
| API-client line (`Claude API`/`ChatGPT API` — request-building + format wrappers) | separate transport class. Naming: `display_name` encodes the access channel — `Claude`/`ChatGPT` = MCP, `* API` = API-line; distinct clients, not modes |

---

## 9. Handoff (cold-start contract)

- **Decided (do not reopen):** A1 transport; external_2 = stdio external via BL-062 anchor `chatgpt-01`; wrapper = ASCII `.cmd.template` or dropped if the profile injects ENV (C); MCP has no allowlist (per-op authz; BL-093 moot); solo → No-Auth; `set-visible` = CLI mutator not topology; provisioning `display_name="ChatGPT"`, `workspace_root` = external_1's value verbatim, read=1/write=0; naming `Claude`/`ChatGPT` vs `* API`; tunnel-client home `EC/Tools/OpenAITunnelclient/` (whole dir gitignored, self-contained interface, config key `paths.tunnel_client_bin`); manual start in BL-087 (desktop shortcut -> hidden `start_tunnel.vbs`), UI start/stop = BL-094.
- **Open (resolve at S1-3 live):** B annotation emission · C `--mcp.command` syntax + can-the-profile-inject-ENV.
- **Frozen IST:** §2.1 (Gepetto file:lines), §2.2 (OpenAI facts), §2.3 (proven chain), §3.6 (blockers + Governance-tab render).
- **Next:** Triangle → approve → S1-0 branch → Stufe 1 (S1-1…S1-5 = go/no-go) → Stufe 2.
- **Baseline:** 2760 (post-BL-090).

---

## 10. Live-run checklist (Stufe 1)

`tunnel_id` and runtime key are machine-local — never commit or paste them.

```
S1-1 PROVISION (existing CLI mutators — clears the two HARD gates):
     cd D:\Lab ; $env:PYTHONPATH="D:\Lab"
     python -m Gepetto.MK.governance client set-name           external_2 "ChatGPT"
     python -m Gepetto.MK.governance client set-workspace-root  external_2 "<external_1's value verbatim>"
     python -m Gepetto.MK.governance client set-approval        external_2 --read auto --write workflow
     python -m Gepetto.MK.governance client inspect             external_2
       -> display_name=ChatGPT, workspace_root set, read_auto=1, write_auto=0, anchor chatgpt-01 active
       (verify exact subcommand/flag spelling vs cli.py:498-712)

S1-2 LOCAL SELF-TEST (no tunnel):
     run the instantiated .cmd -> stdio server waits on stdin (Ctrl+C to end)
     immediate NameError/ImportError/anchor error -> Gepetto/ENV, fix before tunnel

S1-3 TUNNEL + SCAN:
     Ctrl+C the stub; set CONTROL_PLANE_API_KEY + CONTROL_PLANE_TUNNEL_ID (machine-local)
     .\tunnel-client.exe run --mcp.command "command=<wrapper.cmd>" --health.listen-addr 127.0.0.1:8085
       -> if quoting balks, use init --profile (persisted YAML)          [C]
     ChatGPT connector "Gepetto Access" -> Refresh
       -> 15 Gepetto tools incl. access_poll; annotations accepted        [B]

S1-4 SMOKE: read (auto); write -> approve in the Hub (workflow);
     wrong/absent anchor -> fail-closed. Record any Platform billing signal
     (success with no billing = positive signal only, not proof).

S1-5 CONCURRENCY: Claude + ChatGPT live at once -> pending-approvals per-client separated.
```