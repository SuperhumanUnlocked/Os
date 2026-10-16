# E³ Comms Harness — BL-123 Phase A

Offline measurement of everything Gepetto sends to a local LLM for tool
calling. Zero instrumentation in production code (D2): the harness *calls* the
live assembly paths, it does not sit inside them.

Four commands, run from a dev lane's root with that lane's canonical interpreter
(a development tool; it never runs from the production release):

```powershell
cd <lane root>
$env:PYTHONPATH = "<lane root>"

# 1. capture the real payloads
.\.venv\Scripts\python.exe -m Gepetto.E3.comms_harness.capture --out segments.json

# 2. count bytes; anchors are verified on every run
.\.venv\Scripts\python.exe -m Gepetto.E3.comms_harness.measure `
    --segments segments.json --out measurement.json

# 3. count tokens (Spark only — needs the vLLM runtime env)
python -m Gepetto.E3.comms_harness.tokenize `
    --segments segments.json --tokenizer-dir /models/<model> --out tokens.json

# 4. compare two measurements
.\.venv\Scripts\python.exe -m Gepetto.E3.comms_harness.diff `
    --baseline baseline.json --candidate after.json
```

Write the artifacts outside the repo (or to a gitignored path) — they are
measurement output, not tracked assets.

---

## The invariant

> **`capture` mirrors `worker_loop.py` assembly bit-identically. Any change to
> that assembly invalidates every stored measurement.**

The harness is only worth its bytes if the thing it measures is the thing that
ships. So every segment is produced by calling the code the running system
calls — the policy loaders, `format_openai_tools`, `register_tools`,
`tools_list_projection`. No model-facing text is re-authored here.

One literal is unavoidable: the workspace-root line is an inline f-string in
`worker_loop.py:155`, with no function to call. `capture._WORKSPACE_ROOT_TEMPLATE`
mirrors it, and `test_workspace_root_line_mirrors_worker_loop` pins the copy to
that source line — a drift fails the gate instead of quietly mis-measuring.

**When you change worker assembly**, treat every stored measurement as void and
re-capture. Specifically: the message construction in `worker_loop.py:137-162`,
the bootstrap mapping in `execution_router.py:183-187`, the projection in
`tool_schema.format_openai_tools`, or the MCP registration in
`mcp_adapter.register_tools`.

---

## Segments JSON

The example `meta` is the dated BL-123 capture (2026-08-08, Lane 1); `workspace_root`
is whatever the executing instance's governance answered (above).

```json
{
  "meta": {
    "schema_version": 1,
    "git_sha": "e28c02b…",
    "capture_date": "2026-08-08",
    "client_id": "internal_2",
    "workspace_root": "D:\\Gepetto_Os"
  },
  "segments": [
    {"channel": "worker", "segment": "system_prompt", "kind": "prose", "content": "…"}
  ]
}
```

`kind` tells `measure` and `tokenize` how to treat `content`:

| kind | content | bytes |
|---|---|---|
| `prose` | one string | `len(s.encode("utf-8"))` |
| `prose_list` | list of strings | sum of the above, no separator |
| `json` | a JSON-ready object | frozen canonical serialization, below |

### Channels and segments

| Channel | Segment | What it is | Live source |
|---|---|---|---|
| `worker` | `system_prompt` | `messages[0].content` | `worker_loop.py:148-150` |
| `worker` | `tools_block` | the `tools=` argument | `worker_loop.py:137-138` |
| `worker` | `workspace_root_line` | prefix of `messages[1]` | `worker_loop.py:152-156` |
| `worker` | `codebase_overview` | prefix of `messages[1]` | `worker_loop.py:158-162` |
| `mcp` | `content` | **gated** — Gepetto-controlled contract data | `capture.content_projection` |
| `mcp` | `repo_projection` | the server's canonical projection (`schema_fingerprint` input) | `mcp_adapter.tools_list_projection` |
| `mcp` | `wire` | the REAL `tools/list`, as FastMCP serializes it | `capture.wire_projection` |
| `catalog` | `worker_descriptions` | 14 tool-level worker strings | `tool_catalog._CATALOG` |
| `catalog` | `mcp_docstrings` | 15 MCP docstrings | `tool_catalog._CATALOG` |
| `catalog` | `param_descriptions` | **34**, incl. `mcp_extra_params` | `tool_catalog._CATALOG` |
| `catalog` | `remediation_strings` | 27 model-facing strings | `tool_failure_contract._REMEDIATION` |

The two prose worker segments reach S5 through the bootstrap key M2 fills from
`worker_instructions.yaml`: `system_prompt` → `bootstrap.system_prompt`,
`codebase_overview` → `bootstrap.pre_task_context`.

`workspace_root` is the one runtime-dependent input. The live worker lifts it
from the S1 `/health` response (`preflight.check_s1_health`), which since AP-2f
answers an authenticated worker-self caller with that client's **MK-governance
root** (`http_adapter._worker_self_workspace_root`).

The harness resolves the same value from the governance DbSpec of the
**executing root's** state root (`DEFAULT_DB_REGISTRY["governance"].db_path`,
resolved at call time, `capture.governance_db_path`): run in a dev lane (no
`GEPETTO_INSTANCE_DIR`), that is the lane's dev store
`<lane root>\Gepetto\var\data\governance\governance.db`, so the captured line
matches what **that lane's** live worker receives — not production's
(`D:\Gepetto_State\governance\governance.db`). Compare a capture only with runs
of the same instance:

| `meta.workspace_root_source` | Meaning |
|---|---|
| `mk_governance` | read from `governance.db` for `meta.client_id` — the live value |
| `repo_root_fallback` | no provisioned governance DB; the repo root stood in |
| `explicit` | `--workspace-root` was passed |

Always check `workspace_root_source` before comparing this segment across
captures: a `repo_root_fallback` figure is not comparable to a `mk_governance`
one. In the BL-123 capture of 2026-08-08 (Lane 1, `D:\Gepetto_Os`) the
governance root for `internal_2` was `d:\` (28 B for the line) and the repo-root
fallback `D:\Gepetto_Os` (38 B); both are values of that dated capture, not
constants.

The `catalog` channel is a *content source*, not a wire: it exists so a byte
delta can be attributed to the text that moved. It has no payload total.

---

## The frozen method

Concept §2.5, identical to `schema_fingerprint()` in `mcp_adapter.py`:

```python
# structured
len(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
# prose
len(s.encode("utf-8"))
```

The **method** is the contract, not the figures. `measure` re-derives three
baseline anchors on every run:

| Anchor | Bytes | Gated? |
|---|---|---|
| `mcp.content` | 6 766 | **yes** |
| `mcp.repo_projection` | 7 201 | no |
| `mcp.wire` | 9 110 | no |
| `worker.tools_block` | 6 784 | yes |

The frozen section 2.5 ceiling is a separate table and does **not** move with
these: `mcp.content` ≤ 6 806, `worker.tools_block` ≤ 7 038.

A mismatch exits `2` and prints what moved. **Never adjust the method to
reproduce an anchor** — a mismatch means the payload changed (a finding) or the
harness stopped mirroring it (a bug). `--no-verify-anchors` downgrades the stop
to a record, and is for post-condensation captures where the anchors are
*expected* to move.

Channel payload totals never double-count. The MCP channel total is
`mcp.content` alone; `repo_projection` and `wire` are super-views of it that
carry framework structure, reported beside the gate and never added to it.

### Two budgets, one wire

BL-132 AP-6 established the split (PL policy
`SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET`) after the MCP boundary moved from the
SDK-bundled FastMCP 1 to standalone FastMCP 3:

| | Bytes | Status |
|---|---|---|
| **content** — name, description, inputSchema minus framework keys | 6 766 | **gated**, ceiling 6 806 |
| **structure** — what the framework adds | 2 344 | observed |
| **real wire** — what `tools/list` actually returns | 9 110 | observed |

`measure` emits the structure per field in `mcp_framework_structure`; each
figure is the marginal cost of removing exactly that field from the wire:

| Field | Bytes | Note |
|---|---|---|
| `annotations` | 1 059 | sparse — FastMCP omits unset hints entirely |
| `_meta` | 480 | `{"fastmcp":{"tags":[]}}` × 15, an empty tag list per tool |
| `additionalProperties` | 435 | `"additionalProperties":false,` × 15 |
| `title` | 370 | framework-emitted display title per tool, accepted on the wire by D14 |
| `unattributed` | **0** | the tripwire — nonzero means FastMCP emits a field this table does not name |

What that migration cost: content `6 806 → 6 766` (**−40**, no model-facing
text moved), structure `1 749 → 1 974` (**+225**), wire `8 555 → 8 740`
(**+185**). The apparent ceiling breach was entirely structural, which is why
the ceiling now gates content and only content.

FastMCP 3 → 4 moved the same way and confirmed the split was worth having:
content `6 766` and `repo_projection` `7 201` did not move at all, while
structure `1 974 → 2 344` and wire `8 740 → 9 110` both gained the same
**+370** — fifteen top-level `title` keys the framework now emits. Attributed,
not gated.

**The D7 null-omission dock is closed by the framework, not by BL-123.**
FastMCP serializes `annotations` with `exclude_none`, so the 15 all-null
`annotations.title` keys — and every unset hint — are absent from the wire.
The pre-AP-6 harness model materialized them anyway and measured an object no
server ever sent. This still holds under FastMCP 4: `annotations` carries no
`title`. Do not confuse it with the tool's own top-level `title`, a different
field that FastMCP 4 does emit on all 15 — that one is the +370 B row above.

---

## Hazard rules (enforced by `diff`)

Both are hard errors — `diff` refuses a mis-shaped measurement rather than
comparing it. Exit `2`.

**H1 — the MCP verdict is always the content figure.** The channel is gated on
`mcp.content` (6 766 B), and the diff carries it at the top level as
`mcp_content_bytes` so no consumer can read the MCP verdict off a view that
includes framework structure. Missing *or* malformed (`bytes: null`) is the
same refusal: a diff must never read an unmeasured figure as "no change".

**H1b — the real wire must be present as evidence.** `mcp.wire` is what
`mcp.content` is a sub-view of. Without it nothing proves the content figure
came off a payload a server actually sends, and the structure delta is not
computable. The diff reports `mcp_wire_bytes` and
`mcp_framework_structure_bytes` beside the verdict, plus
`framework_only_growth` — true when the wire grew and the content did not.
**Framework-only growth is never a content regression and never a breach.**

**H2 — parameter descriptions are the 34-item sweep.** Including
`mcp_extra_params`: 34 strings / 1 375 B. The parameters-only sweep (32 / 1 301 B)
is a different population and is not comparable to the §2.5 baseline. Any other
count is a finding, not a diff input.

`diff` exits `1` — a verdict, not a crash — when a channel payload grew, so a
caller can gate on the byte ceiling without parsing the JSON.

---

## Tokenization (Spark)

Tier-2 metric (D1): bytes are the model-independent regression ceiling, tokens
are the cost the model actually pays — a byte cut that raises the BPE count is
visible only here.

`transformers` / `tokenizers` are imported **lazily**, inside `load_tokenizer`.
Importing the module and collecting its tests works on the Windows lane, where
neither is installed and only `capture`/`measure` run. Per D3 the tokenizer
comes from a local directory of HF tokenizer files — the same model dir vLLM
serves — so there is no download, no network, and no new canonical dependency.

Structured segments are tokenized over the *same* frozen canonical
serialization `measure` counts bytes on, so both tiers describe one identical
string and a bytes-per-token ratio means something.

---

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest Gepetto\E3 -q --basetemp=D:\Temp\pytest-scoped-lane-1
```

T1 guards: the three serialization anchors reproduce exactly end-to-end, both
hazard rules are enforced, capture is complete (four static worker segments plus
the MCP wire), the workspace-root literal still mirrors `worker_loop.py`, and
`tokenize` imports without the optional libraries.
