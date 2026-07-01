# Gepetto OS — Comment Cleanup (Pass 0 Plan)

**Status:** DRAFT (v0.2) — informal working plan for Pass 0 itself (no BL-WP / Triangle Review for the read-only calibration). Sharpened after Triangle Review input (ChatGPT + Gemini) on v0.1: safety claim weakened, docstring taxonomy refined, registry redefined as generated, linter-directive exemption added, risk-ordered rollout, phase-governance cut. See §9 for the change log.
**Purpose:** Build a calibrated, evidence-based ruleset for comment/docstring compression *before* instructing an automated sweep agent. Human-in-the-loop first, automation second.
**Relation to master.md:** Operationalizes the existing Comment Rule (§2, master.md): *"Audience: AI, not humans. Keep only what the code can't show... Cut: provenance/history, restating the next line, risk-theater."*

---

## 0. Why Pass 0 Exists

Mirko flagged: don't calibrate the agent on assumption — walk a representative slice together first, capture real classification decisions, then encode them. This document is the walkthrough plan. No automated rewriting happens in Pass 0. Read and report only.

---

## 0.5 Measurement Premise (the single evaluation criterion)

In Gepetto, **only AI reads the code.** There are no human maintainers scanning comments for onboarding. Therefore a comment exists for exactly one reason: to make an AI reading this code **more productive or higher-quality** than it would be without the comment. Every comment is judged against that, and nothing else.

Crucially, a comment is **not free**. It carries two costs that must be weighed against its value:

1. **Token cost** — every comment consumes context budget on every read, forever. In a system whose whole architecture exists to fight lossy context compression, wasted tokens are not a rounding error.
2. **Drift risk** — a comment can become *wrong* as the code evolves. A stale comment is worse than no comment: it actively misleads the AI reader.

So the premise is a net calculation, not a presence test:

> **A comment earns its place only when the AI-reader value it provides exceeds the token cost it charges plus the drift risk it introduces. The goal is always the best cut between quality and productivity/efficiency — never one at the expense of the other.**

### The three-part judgment (applied per comment, replaces "long vs. short")

| Step | Question | Outcome |
|---|---|---|
| 1 | Does it give the AI reader understanding the code itself cannot show? (a *why*, a non-obvious consequence, a cross-module flow, a warning) | No → **cut**, regardless of length. Yes → continue. |
| 2 | Is its value in healthy proportion to its token cost? | Value present but bloated (restates itself, over-explains) → **compress**, don't cut. |
| 3 | Is it at risk of silently going stale? | High drift risk + low value → **cut** or tighten to the durable core. |

### Two value dimensions, one optimum

Value splits into two kinds, and the target is the best combined cut, not maximizing either alone:

- **Quality** — the comment prevents an AI from making an error (a warning, an invariant, a non-obvious constraint). *Example: `cli.py`'s "temporal paradox" note on why a pre-migration snapshot is never a current-version restore point.*
- **Productivity / efficiency** — the comment lets an AI understand the code faster (an orientation marker, a flow map, a cross-reference). *Example: a one-line section header over a large block.*

A comment that serves neither dimension fails step 1 and is cut. A comment that serves one strongly (e.g. a pure quality warning) is kept even if terse.

### Consequence for the scanner

Character length is a **triage signal only** — it tells us *where to look*, not *what to do*. The length ranking answers "which files are worth a human's attention first," never "which comments are bad." The actual keep/compress/cut verdict is always the AI-in-the-loop judging against this premise, never the number. This is exactly why Pass 0 is manual: `cli.py` scored highest on length (17,555 chars) yet is overwhelmingly legitimate content — length flagged it for review and the review found little to cut. That is the system working as intended.

---

## 1. Scope

### 1.1 In Scope (code the AI-only-reader rule applies to)

| Area | Path | Note |
|---|---|---|
| EC — File Service | `Gepetto/EC/file_service/` | Largest single surface observed (~770KB incl. tests, contracts, registry) |
| EC — Router | `Gepetto/EC/router/` | `runtime_manager.py` (26KB), `dtos/ui/runtime.py` (16KB) stand out |
| EC — Registry | `Gepetto/EC/registry/` | `cli.py` (32KB) |
| EC — UI | `Gepetto/EC/ui/` | Not yet inventoried — HTML/JS, different comment idiom |
| EC — WorkerBee | `Gepetto/EC/workerbee/` | Not yet inventoried |
| EC — Contracts | `Gepetto/EC/contracts/` | `tool_failure_contract.py`, `tool_catalog.py` — likely tool-description-adjacent, handle carefully |
| M² | `Gepetto/M2/` | `flow/operation_router.py` (42KB), `service.py` (27KB), `flow/confirmation_hub.py` (28KB) |
| MK | `Gepetto/MK/` | Not yet inventoried — policy configs + governance code |
| Persistence | `Gepetto/persistence/` | `cli.py` (50KB), `recovery.py` (28KB) — biggest files in repo |
| Config | `Gepetto/config/` | Small, low priority |
| Epoptis | `Gepetto/Epoptis/assessment/` | Not yet inventoried |
| Spark Agent | `Spark/agent/app/` | Not yet inventoried — remote-device Python |
| Spark Profiles | `Spark/profiles/*.sh` | Shell scripts, different comment idiom — **included per §6.2** |
| Test files | `*/tests/*.py` (all in-scope modules) | Same rule, same agent, same pass — **decided §6.1** |

### 1.2 Out of Scope (Pass 0)

| Area | Reason |
|---|---|
| `Z_Archiv/` | Legacy, gitignored, not read by AI in active work |
| `Knowledgebase/` | Human-facing documentation and media, not operational code |
| `Spike/` | Research spike, not production loop |
| `Spark/tools/*.py` | Benchmarking scripts — **decided out of scope, §6.3** |
| `workspace/*.md`, `workspace/Finished/*.md` | Concept documents — governed by master.md rules directly, not this exercise |
| FactSheets (`*/FACT_SHEET.md`) | Explicitly deferred to a separate future agent (accuracy problem, not length problem) |

---

## 2. Phased Plan

```
Phase A — Inventory Tooling        (build once, reuse forever)
Phase B — Baseline Scan            (read-only, whole in-scope codebase)
Phase C — Guided Walkthrough       (Mirko + Claude, module by module)
Phase D — Pattern Distillation     (turn decisions into explicit rules)
Phase E — Registry Design          (tool/system description store — final schema)
Phase F — Sweep Agent Instruction  (write the actual Claude Code sub-agent)
Phase G — Rollout                  (module-by-module apply, human-reviewed per AP)
```

Phases A–D are this collaboration. E–G follow once we have enough signal.

---

## 3. Phase A — Inventory Tooling

**Deliverable:** one script, runnable by Mirko locally (Claude has no direct execution access to `D:\Lab` — only read/list/find via `gepetto-access`; Mirko runs the script, we jointly read the output). Implemented as `workspace/comment_inventory.py`; output goes to `Gepetto/var/comment_inventory/` (gitignored).

**Requirements for the script:**

| # | Requirement | Rationale |
|---|---|---|
| 1 | Parse via `ast` (docstrings) + `tokenize` (inline `#` comments) for `.py`; regex-based pass for `.js`/`.html` comment blocks | Structural, not string-matching |
| 2 | Output structured data (CSV or JSON), not terminal prints | Needs to be sortable/filterable, not scrolled through |
| 3 | Per finding: file, line, type (docstring/inline-block/inline-trailing), char length, first-line preview | Minimum viable for triage |
| 4 | **Proximity flag**: (a) docstring/comment attached to a function/class carrying a decorator (`@...`); (b) string literal that is the value of a dict key named/matching `description`, `docstring`, `prompt`, `system` (case-insensitive substring) — **confirmed real pattern**: `Gepetto/EC/contracts/tool_catalog.py` stores `worker_description` / `mcp_docstring` / `parameters[...]["description"]` as plain dict values, not decorator docstrings; (c) string assigned to a name matching similar patterns (`SYSTEM_PROMPT`, `*_DESCRIPTION`); (d) near a `role="system"` / `messages=` construction | Cheap, conservative pre-flag for §4 classification — false positives (over-flagging) are fine, false negatives are not. Pattern (b) is not optional — it's the dominant real shape observed so far, not a hypothetical. |
| 5 | **Header exemption**: the V1.4 header block (`# ---` … `# ---` at file top, per master.md §2 Comment Rule) is a distinct construct type, always excluded from findings — it's structured machine-orientation, not narrative comment | Don't waste Phase C review time re-litigating something master.md already settled |
| 6 | **Directive exemption** (Triangle: Gemini): inline comments that are tooling directives — `# type: ignore`, `# noqa`, `# pylint: disable`, `# nosec`, `# fmt: off/on`, `# pragma:` and their variants — are functional, not narrative. They steer type-checkers / linters / coverage / formatters; cutting them breaks CI. Excluded from findings entirely, like the header block. | These are syntactically comments but semantically code. A length-triage that flags them is a scanner bug — fixed in v0.2. |
| 7 | Sort output by length descending, plus per-file and per-module aggregate totals | Surfaces the worst offenders first (triage signal only — see §0.5) |
| 8 | Excludes per §1.2, plus standard excludes (`__pycache__`, `.git`, `venv`, `node_modules`) | Matches existing tooling conventions (Comment Rule cross-check, `.gitignore`) |

**Not required for Phase A:** any judgment about what's "good" or "bad" — that's Phase C, done by us together, not the script.

---

## 4. Classification (applies throughout — not just Phase A)

Every finding lands in exactly one bucket before any compression decision is made. `ast.get_docstring()` finds a docstring *syntactically* but not its *semantic usage surface* — so the buckets below are about how a string is **used**, not where it sits (Triangle: ChatGPT #4).

### 4.1 Construct taxonomy (finer than "comment vs docstring")

| Type | Pass 0 treatment |
|---|---|
| Inline comment (`#`), not a directive | Candidate — discuss in Phase C |
| Linter/type directive (`# type: ignore`, `# noqa`, …) | **Exempt — never touch** (functional; see §3 req 6) |
| Module / class / plain-function docstring, no external use | Candidate |
| Decorated-function docstring | **Protected / ambiguous — inspect first** (decorator may expose it to a framework or a model) |
| Public-API docstring (exported symbol, stable contract surface) | **Compress-only** — never cut; tighten bloat at most |
| CLI command / `help` / `description` docstring or string | **Protected / ambiguous** (argparse/CLI-visible; may be user- or tooling-facing) |
| Test docstring | Usually plain Candidate — but test *names* and *param ids* carry more meaning than the docstring; compress docstrings, never rename tests |
| Tool / MCP / FastAPI / Pydantic `description` | **Catalog only — never edit in Pass 0** |
| System / prompt / policy text | **Catalog only — never edit in Pass 0** |

### 4.2 Usage buckets (the model-visibility axis)

| Bucket | Definition | Pass 0 treatment |
|---|---|---|
| **Plain comment** | No decorator, not consumed by any framework/introspection, not near an LLM call | Candidate for compression, discuss in Phase C |
| **Tool description** | String exposed to an LLM as a tool/function description (MCP tool decorators, Pydantic `Field(description=...)` on tool params, FastAPI response docs consumed by a tool layer) | **Catalog only, never edit in Pass 0** |
| **System message** | String passed as `role="system"` or equivalent to an LLM call (WorkerBee prompts, M² policy text injected into a model call) | **Catalog only, never edit in Pass 0** |
| **Ambiguous** | Proximity flag fired but unclear on inspection | Escalate for joint decision — these are exactly the cases we need to see to calibrate the agent later |

**Default bias: over-flag as protected.** A missed compression opportunity costs nothing. A wrongly-compressed tool description silently changes live tool-calling behavior.

---

## 5. Phase C — Guided Walkthrough Order

Proposed sequence — small and clean first, to build calibration before facing the biggest/messiest files:

| Step | Module | Why this position |
|---|---|---|
| 1 | `Gepetto/config/` | Smallest, lowest risk, good warm-up |
| 2 | `Gepetto/M2/flow/` (excl. tests) | Mid-size, includes the largest single file (`operation_router.py`, 42KB) — early exposure to a worst-case |
| 3 | `Gepetto/EC/contracts/` | Deliberately includes `tool_catalog.py` / `tool_failure_contract.py` — forces us to exercise the tool-description classification early, not late |
| 4 | `Gepetto/EC/router/core/` | Mid-size, different author voice/era than M² likely |
| 5 | One representative test file (e.g. `M2/flow/tests/test_confirmation_hub.py`) | Confirms the §6.1 decision (same treatment as production code) holds up against a real, large test file |
| 6 | `Spark/agent/app/` | Different environment (Linux/ARM64 device code) — checks whether Windows vs. Spark code has different comment habits |

After step 6 we should have enough pattern coverage to move to Phase D. If not, extend before drafting rules — don't force convergence.

**Stop-criterion (Triangle: ChatGPT #6).** Phase C is *calibration*, not manual cleanup. After each module, ask: did it produce a new classification rule or edge case? If not, it counts as a redundancy signal. **After two consecutive modules yield no new rule, Phase C ends** — we have enough to instruct the agent. This guards against the very human failure of building a tool and then hand-sweeping for three days instead of using it.

**Per-module mechanic:** Claude presents the ranked findings for that module (from Phase B data) with a proposed before/after for each plain-comment candidate. Mirko approves/adjusts/rejects per item. No repo writes happen in Pass 0 — findings and decisions are captured in this chat and folded into Phase D.

---

## 6. Decisions (recorded)

### 6.1 Test files — same treatment as production code
**Decision: A.** Same rule, same agent, same pass. No separate ruleset for test intent narration — walkthrough step 5 (a real test file) will confirm this works in practice rather than assume it in the abstract.

### 6.2 Spark shell scripts (`Spark/profiles/*.sh`)
**Decision: included.** In scope for Phase B scan.

### 6.3 `Spark/tools/*.py` (benchmarking scripts)
**Decision: out of scope.** Not part of Pass 0.

### 6.4 Registry — a *generated* catalog, never a manual truth (Triangle: ChatGPT #5)
**Decision revised (v0.2).** The tool/system-description catalog is a **rendered snapshot of the scan**, not a hand-maintained document. Building a hand-curated markdown truth over model-visible strings would recreate exactly the shadow-state / drift problem Gepetto fights — it violates Coding Invariant #2 (persistent state needs exactly one semantic owner). The code is the owner; the catalog is a projection.

Pipeline:
- Phase A emits `tool_description_inventory.json` (machine source, regenerated on every scan).
- A markdown report is *rendered from* the JSON as a human review artifact — not edited by hand, not a source of truth.
- Protected strings are re-verified by re-running the scanner, never by trusting a stale doc.

The file name (`workspace/Tool_And_System_Description_Registry.md` or similar) is now a *report*, regenerated, and should carry a "GENERATED — do not edit by hand" banner. It stays out of `workspace/` as a source-of-truth artifact; the JSON lives in `Gepetto/var/` with the rest of the scan output.

---

## 6.5 Phase G — Execution & Safety (Git + Test Gate)

Applies once we move from Pass-0 calibration to actually editing files. Recorded here so the rules are fixed before the first real change.

### Git strategy — feature branch, never direct to master

Per master.md Branch Rule + Refactor Rule: a codebase-wide comment sweep is complex, multi-file, structural work and is treated as its own project — it gets a feature branch, never a direct commit to `master`, and is never mixed into feature work.

| Aspect | Decision |
|---|---|
| Branch | One feature branch in the Main repo (`D:\Lab`), e.g. `feature/comment-cleanup`. Covers both `workspace/` (the tooling) and `Gepetto/` (the edits) — same repo, one branch. |
| Spark | Separate branch in the Spark sibling repo *if/when* Spark files are swept (`Spark/profiles/*.sh`, `Spark/agent/`). Small in Pass 0, deferred. |
| Commit granularity | One commit per iteration (or per module), NOT one giant commit over all 9,576 candidates. On a red test, the offending change must be locatable to a small diff. |
| Who commits | Mirko, always (master.md commit discipline). Claude provides ready-to-run git commands. |
| Rollback | A red or doubtful result → discard the branch, master is untouched. |

### Three-pillar safety (Triangle: ChatGPT + Gemini — v0.1 had only two)

The v0.1 claim "green really does mean safe" was **too strong** and is withdrawn. It holds for pure inline comments; it does **not** hold on its own for docstrings and description strings, because `ast.get_docstring()` finds a docstring syntactically but not its semantic usage surface — and the suite does not cover UI or external configs (master.md records this: green tests have not proven live-contract integrity; UI + external config files are pytest-blind). Green alone then proves only that *Python doesn't scream*.

| Pillar | Mechanism | Catches | Necessary because |
|---|---|---|---|
| 1 — AST diff | Parse before/after, strip docstrings + comments, assert remaining syntax tree identical | Any accidental *executable* edit, before tests run | Deterministic; the strongest primitive for "did we only touch comments/docstrings?" |
| 2 — Protected-string diff | Inventory of tool-descriptions / system-messages / `Field(description=)` / CLI-help / prompt text must be **byte-identical** before/after (regenerate the Phase-A scan, compare) | A model-visible string that AST-diff *misses* — because a docstring IS part of the AST value being stripped, so metaprogramming that reads `__doc__` at runtime (FastAPI→OpenAPI, a `__doc__` assertion) changes behavior *without* an AST-executable change | This is the pillar v0.1 lacked. AST-diff and tests both have blind spots exactly here. |
| 3 — Full pytest suite green | The master.md commit gate (2298 baseline) | Docstring-asserting tests, anything the first two missed | Regression backstop |

**Corrected safety formula:**

> **Green + AST-diff clean + protected-string inventory unchanged = behavior-safe.**
> **Green alone, for docstrings/descriptions, proves only the interpreter level — not that a model-visible string survived.**

### Where the "green ≠ live" caveat lands (corrected)

master.md's lesson — unit-green ≠ live-correct — is about behavioral/contract paths. For *pure inline comments* it genuinely doesn't apply: a comment changes no live path, and the unit net is sufficient. For *docstrings and descriptions* it can apply, via the model-visibility blind spot above — which is exactly why pillar 2 exists. So the safe statement is narrow: green-means-safe for plain comments; docstrings/descriptions need all three pillars.

### Test command

Full-suite green is the commit gate for every AP (master.md). Baseline: **2298 tests green** (BL-080).

```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto
```

---

## 7. Explicit Non-Goals for Pass 0

- No automated rewriting of any file.
- No repo commits (per master.md, Mirko commits everything anyway).
- No FactSheet updates — separate future agent, separate problem class (accuracy vs. length).
- No changes to any tool-description or system-message string, under any circumstance, in this pass.
- No BL-WP / Triangle Review — this is tooling/calibration work, not an architecture change. (If Phase D's output ends up feeding a formal sweep-agent concept later, *that* may warrant Triangle Review per Interface-First — TBD at Phase F.)

---

## 7.1 Phase Governance — informal where safe, gated where it writes (Triangle: ChatGPT #2)

Pass 0 may be informal; the parts that produce a repo tool or write to code may not. The cut:

| Part | Process |
|---|---|
| Pass 0 read-only walkthrough | Informal, no BL needed |
| Phase A script, run locally, output gitignored | Informal |
| Phase A script *becomes a repo tool* | Small OPS/TOOLING WP, or at minimum a clean AP with its own commit |
| Phase F sweep-agent instruction | Its own mini-concept — it produces *write behavior* over ~9,576 candidates |
| Phase G rollout | Feature branch, per-module commits, three-pillar safety + full suite per iteration |

Rationale: avoid governance-theater at the small end and Wild-West at the tool that later edits thousands of sites.

---

## 7.2 Rollout order — by risk, not by size (Triangle: ChatGPT #4-ext)

Length-descending is triage only (§0.5). For actual *editing* in Phase G, order by blast radius:

1. Plain inline comments in low-risk internal modules
2. Test files
3. Internal implementation-module docstrings
4. CLI / public-API docstrings (compress-only)
5. `.sh` / `.js` / `.html` — **last**, and only after the Python rules are proven (Triangle: Gemini #1: no native AST-diff for these; they need a strict text-stripper or deferral)
6. Tool / system / prompt-adjacent — **catalog only, never swept**

### Watchpoints carried into Phase F (not Pass-0 scope)

- **AST-gap for non-Python** (Gemini #1): pillar 1 is Python-native. `.sh`/`.js` need a strict regex stripper as their pillar-1 substitute, or stay deferred until Python is bombproof.
- **Generated / vendor / migration files** (ChatGPT #3-ext): comments there may exist for forensic reconstruction or generator context, not for reading — not everything that looks dull is junk. Currently mostly out of scan reach (migrations are `.sql`), but the sweep agent must special-case them.

---

## 8. Known Documentation Conflict (noted, not fixed here) (Triangle: ChatGPT #3)

`workspace/Header_Template.md` appendix still states, in effect, "Header = machine-readable, Comments = human-readable." That contradicts master.md's Comment Rule (comments are AI-oriented) and this concept's §0.5. Left unresolved, the future sweep agent would inherit two conflicting rules.

**Resolution for now:** master.md Comment Rule is normative for code comments. `Header_Template.md` is **not** changed in Pass 0, but is flagged as a follow-up documentation correction. Explicitly out of Pass-0 scope — noting it prevents scope creep while ensuring it isn't lost.

---

## 9. Change Log

| Version | Change |
|---|---|
| v0.1 | Initial plan: scope, measurement premise (§0.5), classification, walkthrough, Phase-G git + two-layer safety. |
| v0.2 | Triangle Review (ChatGPT + Gemini) integrated: (1) "green = safe" weakened → three-pillar model with protected-string diff as the missing pillar; (2) docstring taxonomy refined (§4.1); (3) registry redefined as *generated* catalog, not manual truth (§6.4); (4) linter/type-directive exemption added to scanner (§3 req 6); (5) risk-ordered rollout replaces size-ordered for editing (§7.2); (6) phase-governance cut added (§7.1); (7) Phase-C stop-criterion added (§5); (8) Header_Template doc-conflict noted (§8). |

---

## 10. Immediate Next Step

Scanner fix (linter-directive exemption, §3 req 6) is applied to `workspace/comment_inventory.py` in the same session as this v0.2. Then: continue the guided walkthrough (Phase C) with the sharpened classification, starting from where we paused (`persistence/cli.py` decided; next module by risk order). No repo writes to scanned code until Phase G under three-pillar safety.
