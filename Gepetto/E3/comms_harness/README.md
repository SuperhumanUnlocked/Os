# E³ Comms Harness — BL-123 Phase A

Offline measurement of everything Gepetto sends to a local LLM for tool
calling. Zero instrumentation in production code (D2): the harness *calls* the
live assembly paths, it does not sit inside them.

Four commands, run from the repo root with the canonical interpreter:

```powershell
cd D:\Gepetto_Os
$env:PYTHONPATH = "D:\Gepetto_Os"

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
`worker_loop.py:189`, with no function to call. `capture._WORKSPACE_ROOT_TEMPLATE`
mirrors it, and `test_workspace_root_line_mirrors_worker_loop` pins the copy to
that source line — a drift fails the gate instead of quietly mis-measuring.

**When you change worker assembly**, treat every stored measurement as void and
re-capture. Specifically: the message construction in `worker_loop.py:171-196`,
the bootstrap mapping in `execution_router.py:208-212`, the projection in
`tool_schema.format_openai_tools`, or the MCP registration in
`mcp_adapter.register_tools`.

---

## Segments JSON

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
| `worker` | `system_prompt` | `messages[0].content` | `worker_loop.py:182-184` |
| `worker` | `tools_block` | the `tools=` argument | `worker_loop.py:171-172` |
| `worker` | `workspace_root_line` | prefix of `messages[1]` | `worker_loop.py:186-190` |
| `worker` | `codebase_overview` | prefix of `messages[1]` | `worker_loop.py:192-196` |
| `mcp` | `repo_projection` | `tools/list` name/description/inputSchema | `mcp_adapter.py:998-1012` |
| `mcp` | `full_wire` | the above **plus annotations** | `capture.full_wire_projection` |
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

The harness resolves the same value from the same store, so the captured line
matches what a live run receives:

| `meta.workspace_root_source` | Meaning |
|---|---|
| `mk_governance` | read from `governance.db` for `meta.client_id` — the live value |
| `repo_root_fallback` | no provisioned governance DB; the repo root stood in |
| `explicit` | `--workspace-root` was passed |

Always check `workspace_root_source` before comparing this segment across
captures: a `repo_root_fallback` figure is not comparable to a `mk_governance`
one. For `internal_2` the governance root is `d:\` (28 B for the line); the
repo-root fallback is `D:\Gepetto_Os` (38 B).

The `catalog` channel is a *content source*, not a wire: it exists so a byte
delta can be attributed to the text that moved. It has no payload total.

---

## The frozen method

Concept §2.5, identical to `schema_fingerprint()` (`mcp_adapter.py:1024-1026`):

```python
# structured
len(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
# prose
len(s.encode("utf-8"))
```

The **method** is the contract, not the figures. `measure` re-derives three
baseline anchors on every run:

| Anchor | Bytes |
|---|---|
| `mcp.repo_projection` | 6 806 |
| `mcp.full_wire` | 8 555 |
| `worker.tools_block` | 7 038 |

A mismatch exits `2` and prints what moved. **Never adjust the method to
reproduce an anchor** — a mismatch means the payload changed (a finding) or the
harness stopped mirroring it (a bug). `--no-verify-anchors` downgrades the stop
to a record, and is for post-condensation captures where the anchors are
*expected* to move.

Channel payload totals never double-count: `mcp.repo_projection` is a sub-view
of `mcp.full_wire`, not an addend.

### Annotations marginal split (D7 dock)

`measure` emits three figures, each the marginal cost of removing exactly that
part from the wire:

| Figure | Bytes | Meaning |
|---|---|---|
| `block_total` | 1 749 | the whole annotations block over the bare projection |
| `title_null_share` | 195 | the 15 all-null `title` keys inside it |
| `remaining_keys` | 1 554 | the four behavioural hints — the irreducible part |

They sum by construction. D7 accepts the block as load in this BL and docks the
null-omission as a projection follow-up; these are the numbers for that dock.

---

## Hazard rules (enforced by `diff`)

Both are hard errors — `diff` refuses a mis-shaped measurement rather than
comparing it. Exit `2`.

**H1 — the MCP figure is always annotations-inclusive.** The channel is
reported from `mcp.full_wire` (8 555 B), and the diff carries it at the top
level as `mcp_wire_bytes` so no consumer can read an MCP figure that is not the
wire object. The bare repo projection (6 806 B) understates the wire by the
entire annotations block.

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
