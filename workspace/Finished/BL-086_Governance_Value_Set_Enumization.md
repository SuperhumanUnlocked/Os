# BL-086 — Governance value-set enumization — Concept

**Status:** Triangle-approved 2026-07-04 (ChatGPT + Gemini, convergent).

## §0 Premises

AI-for-AI: token-efficient, precise, no prose for human auditors. Cold-start contract: a zero-memory chat implements from this doc alone (IST frozen here, decisions closed here). Scope renegotiable. No Risks/Fallback section — concrete safeguards live in the relevant AP.

## §1 Context

Completes the deferred second half of **BL-062 AP-5**. The `GovernanceWrapper` field *list* is typed (SSoT via `field_names()`); three field *values* remain `Optional[str]`. Goal: type the values end-to-end — the §0 "no stringly-typed" discipline applied to the last governance-vocabulary holdout. These three fields are the **recorded rationale of each access decision** (diagnostic output, not control state): no production code branches on them; they are carried to audit diagnostics, M2 surface projection, and the external-client governance wrapper (live wire). **BL-086 changes no semantics and does not alter the wire form** — it types the existing literals; the wire still carries the exact same strings.

## §2 IST (frozen — no broad conceptual re-scan)

Producer: `AccessDecision` at `Gepetto/EC/file_service/access_service.py` (~14 construction sites in `check_access`; declared-vocab docstring :150-152; struct :157-170). Field-list SSoT: `Gepetto/EC/contracts/governance_diagnostics.py` (:78-83; carry-through `from_decision` :97-99). Second producer: `mcp_adapter.py` (:449 `approved`, :464 `rejected`, terminal override after a ConfirmationHub poll).

Membership — all **CLOSED**, finite, code-produced, safely enumizable:

| Set | Members | Notes |
|-----|---------|-------|
| `approval_mode` | none, auto, session, workflow | "session" flows from `read_path_taken` ∈ {auto, session} (:826→:879) |
| `approval_outcome` | approved, denied, pending, rejected | "rejected" is **mcp_adapter-only** (Hub poll result), never from access_service |
| `requested_path_kind` | absolute, relative | binary `is_absolute()` branch (:624-628) |

**Blast radius:** ZERO production value-comparison sites. No production code branches on these fields; they are carried through field-name-keyed diagnostics dicts to the wire, never value-compared. Only value-comparison surface = TEST assertions (inventory: test_workspace_root_*, test_mcp_governance.py, test_worker_loop.py, contracts/tests, M2 surface/router/wire tests).

**Cross-vocabulary string collisions** (the real design risk): `approval_outcome` members collide by string with ≥4 unrelated live vocabularies — `DecisionStatus` Literal (status field), worker `Outcome` enum (DENIED/REJECTED), poll/routed `.outcome`, ConfirmationHub `record.status`, session-request status. Different axes, shared English words. `approval_mode` + `requested_path_kind` have no cross-vocabulary collisions.

Each field is legitimately `None` (identity-only failures / resolver-not-run). `None` is NOT a member.

**Frozen ≠ no verification.** "Frozen IST" forbids a broad conceptual re-scan, not AP-local verification. AP-1 still performs a targeted pre-edit grep (see §6) against live code — implement against the code, not the concept text.

## §3 Design

Three enums, one per set, as a **stdlib-only leaf module** `Gepetto/EC/contracts/governance_vocab.py`, consumed by the DTO. Plain `Enum` with string values (the value IS the wire literal):

```python
class ApprovalMode(Enum):
    NONE = "none"; AUTO = "auto"; SESSION = "session"; WORKFLOW = "workflow"
class ApprovalOutcome(Enum):
    APPROVED = "approved"; DENIED = "denied"; PENDING = "pending"; REJECTED = "rejected"
class RequestedPathKind(Enum):
    ABSOLUTE = "absolute"; RELATIVE = "relative"
```

Plain `Enum` (not `str, Enum` / `enum.StrEnum`): members compare **False** to bare strings, so `ApprovalOutcome.DENIED == "denied"` is `False` — this preserves the D2 isolation across the colliding vocabularies. `.value` yields the exact wire literal.

DTO fields retype `Optional[str]` → `Optional[<Enum>]`. Construction sites emit enum members. `None` stays a legal field state, distinct from `ApprovalMode.NONE`.

**The `.value` boundary invariant (D5 — the load-bearing rule for plain Enum):**
- **Producer rule:** construction sites pass enum *members*, never `.value`. A stray `approval_outcome=ApprovalOutcome.DENIED.value` re-stringifies the DTO boundary and reverts the whole change.
- **Projection rule:** DTO→wire conversion uses `.value` at the governed projection chokepoint (`GovernanceWrapper.to_diagnostics`).
- **Terminal wire-writer exception:** code paths that already operate *behind* the DTO projection and write directly to the external wire (e.g. `mcp_adapter` :449/:464) may reference enum members via `.value`, but must NOT hardcode equivalent string literals. Vocabulary stays enum-owned. This is an ownership rule, not a one-`.value`-site rule.
- **Test rule:** assert DTO fields are enum instances *before* projection and literal strings *after* projection (both sides of the chokepoint).

## §4 Decisions

**D1 — plain `Enum` (string-valued), not StrEnum.** Once the serialization round-trip test is mandatory (§7), StrEnum's wire-safety edge disappears; the deciding criterion becomes semantic isolation, where plain Enum wins — `Member == "denied"` is `False`, so the string collisions across ≥4 vocabularies cannot silently cross-contaminate. Plain Enum fails **loud** on a forgotten `.value` (test-caught); StrEnum passes the wrong cross-axis `==` **silent**.

**D2 — `approval_outcome` stays its own type; do NOT unify with worker `Outcome` or `DecisionStatus`.** Coinciding strings, distinct axes: approval-step verdict vs. overall access-decision status vs. tool-execution result vs. confirmation-request lifecycle. Merging on shared tokens is a category error. Each enum is a separate type.

**D3 — Optionality.** Fields stay `Optional[Enum]`. The literal `"none"` (approval_mode = "no approval applicable") is a distinct member from Python `None` (field absent / not computed). Do not fold `None` into a member. *(Making the absence-states explicit is a real improvement — but it changes the wire form and is a separate disease; see §8 / BL-089.)*

**D4 — Enum home = `EC/contracts/governance_vocab.py` (leaf).** Keep value vocabulary separate from wrapper/carry-through logic. `governance_diagnostics.py` imports the vocab; the vocab imports no Gepetto modules (stdlib-only, no reverse import). Preserves leaf-contract shape; future consumers import the values without dragging in diagnostic helpers.

**D5 — the `.value` ownership rule** (see §3): producers pass members; the DTO→wire projection chokepoint (`to_diagnostics`) converts via `.value`; terminal wire-writers behind the chokepoint may reference enum `.value` but never hardcode literals; the test guards both sides. Ownership rule, not a one-site rule — this is what makes plain Enum strict in practice rather than "bare strings with an extra step."

## §5 Affected Files

- NEW: `Gepetto/EC/contracts/governance_vocab.py` — the 3 enums, stdlib-only leaf.
- EDIT: `Gepetto/EC/contracts/governance_diagnostics.py` — field types → `Optional[Enum]`; imports vocab; carry-through unchanged in shape.
- EDIT: `Gepetto/EC/file_service/access_service.py` — ~14 construction sites → enum members; declared-vocab docstring references enums.
- EDIT: `Gepetto/EC/file_service/adapters/mcp_adapter.py` — :449/:464 are terminal wire-writers (post-chokepoint), NOT DTO producers → reference `ApprovalOutcome.APPROVED.value` / `.REJECTED.value` (enum-owned), importing only from `governance_vocab`. Leave the adapter's separate `status`-field literals untouched (different vocabulary, D2).
- EDIT: governance-wrapper projection / serialization site — the single `.value` chokepoint (locate in AP-1).
- EDIT: test assertions (inventory in §2) — add enum-identity assertions at the DTO boundary; add the serialization round-trip test (§7). Existing string assertions are retained only where they verify wire shape (wire-guard), not as primary QA.

## §6 Work Packages

- **AP-0** — branch `feature/BL-086`.
- **AP-1** — governance_vocab leaf (3 plain Enums) + DTO retype (`Optional[Enum]`) + producers migrated to members (access_service.py + mcp_adapter.py) + single `.value` projection chokepoint + automated tests (enum-identity at boundary, serialization round-trip, D5 both-sides). **Mandatory pre-edit verification** (not a conceptual re-scan — guards against stale line numbers / new sites since the frozen IST):
  ```
  rg "approval_mode|approval_outcome|requested_path_kind|approved|denied|pending|rejected|absolute|relative" Gepetto/EC Gepetto/M2 Gepetto/tests
  ```
  New construction/assertion sites of the same disease → migrated in AP-1. New *semantic* findings → Findings Collector (AP-2). Full Golden-Path suite green = commit gate.
- **AP-2** — **required live smoke** + Findings Collector. Exercise one *denied* and one *session-pending* file op through the MCP adapter; confirm the external wire body still carries the exact literals (`approval_outcome:"denied"`, `approval_mode:"session"`). Triage any finds here (kept separate from docs/merge so "quick, while we're here" cannot magnet in).
- **AP-3** — docs (master.md §6) + `--no-ff` merge.

One implementation AP (AP-1) suffices — no production branch-sites to migrate, only construction + projection + tests.

## §7 Testing

Full Golden-Path suite green as the per-AP commit gate (run from `D:\Lab`, admin-PowerShell for the `C:\Temp\pytest-gepetto` cleanup / WinError-5):

```powershell
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto
```

**Mandatory serialization round-trip test over the REAL projection path** (not a synthetic helper) — this is the proof that wire compatibility holds, and it is the reason plain Enum is safe:

```python
# DTO boundary: field is the enum, not a string
assert wrapper.approval_outcome is ApprovalOutcome.DENIED
# Real projection body: literal string
assert project(wrapper)["approval_outcome"] == "denied"
# JSON round-trip through the real wire path: literal string survives
assert json.loads(json.dumps(project(wrapper)))["approval_outcome"] == "denied"
```

Plus enum-identity assertions at every DTO-boundary assertion site. Existing string-equality assertions are demoted to wire-guard status (they check the string that leaves the chokepoint), not the primary type guarantee.

**Live smoke (required, AP-2):** apply the BL-062 lesson — green suite ≠ green live. The denied + session-pending MCP round-trips confirm the live external wire body, which the automated tests approximate but do not replace on a live external contract.

## §8 Deferred

- **Absence-state enumization → BL-089** (from Gemini Triangle #2, sharpened by ChatGPT). Replacing ambiguous `None` with explicit members (`NOT_RUN` / `RESOLVER_FAILED` / `NOT_APPLICABLE` / …) so a non-evaluation cannot be misread downstream as a governance verdict. This is **not** BL-086: it changes the wire form (absent/null → a new concrete string) and is a semantics change — a different disease. It **builds on** BL-086's enums. The absence ambiguity pre-exists BL-086 and does not block it.
- **Delete-instead-of-enumize (Gemini #4) — NOT a blocker.** BL-086 changes no semantics and stabilizes the current live wire; deletion would be a wire-contract break; a repo/log scan cannot prove far-end observation (external clients aren't in the repo). Enumization makes a future controlled deletion *cleaner* (centralized value sources), not harder. If a future observability audit proves these are dead output, deletion supersedes then — deferred, non-blocking.

## §9 Handoff (cold-start contract)

**Decided (don't reopen):** keep+enumize, not delete (§8); plain `Enum` string-valued (D1); non-unification of approval_outcome (D2); `Optional[Enum]`, "none" ≠ `None` (D3); enum home = `governance_vocab.py` leaf (D4); the `.value` boundary rule — producer passes members, one projection chokepoint, both-sides test (D5). **Frozen (don't re-scan conceptually):** §2 IST — but AP-1 runs the targeted pre-edit grep. **Open:** exact projection-chokepoint site (locate in AP-1). **Next:** AP-0 branch → AP-1. **Baseline:** 2706 tests green (`master`, post BL-088).
