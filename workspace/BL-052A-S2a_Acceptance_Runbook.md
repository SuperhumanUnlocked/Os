# BL-052A-S2a — Acceptance Runbook

**Closes S2a (persistence foundation). Explicitly does NOT close G4** — campaign readiness needs a
real campaign-path consumer, which is S2b. Nothing here starts a model or touches I12.

Every command is production. Run from `D:\Lab` with `$env:PYTHONPATH="D:\Lab"`.
Prefix each with `uv run --locked python -m` (omitted below for width).

---

## 0. Preconditions

```powershell
Gepetto.persistence status --db llmac          # llmac | ok | current=5 | expected=5
Gepetto.persistence preflight                  # 4 DB(s) checked | exit=0
Gepetto.E3.llmac reconcile                     # ZERO UNACCOUNTED twice, RESULT RECONCILED
```

A pending migration is a stop: `Gepetto.persistence migrate up --db llmac` first — the llmac
write commands refuse rather than migrating themselves.

## 1. W6 projection over the SCENARIO pair

`$S = "Gepetto/E3/llmac/scenarios/vllm-nemotron.scenario"`
`$OUT = "D:\Lab.evidence\harvest\_projection-vllm-nemotron.scenario\<UTC stamp>"`

```powershell
Gepetto.E3.llmac generate-launch $S/profile.json $S/resolved_launch.json `
    --evidence-corpus $S/evidence.json --out $OUT\rendered_launch.json
Gepetto.E3.llmac verify-launch $OUT\rendered_launch.json $S/profile.json `
    $S/resolved_launch.json --evidence-corpus $S/evidence.json
Gepetto.E3.llmac project-launch $OUT\rendered_launch.json $S/profile.json `
    $S/resolved_launch.json --evidence-corpus $S/evidence.json --out-dir $OUT
```

Expect `render_status COMMAND_READY` / `rendered_digest 46e628e6…`, `drift NONE`, then
`projection_status SCRIPT_READY` / `script_content_digest sha256:75131c0d…`. The digests do not
depend on `$OUT`.

## 2. Ingest the projection artifacts

```powershell
Gepetto.E3.llmac ingest
```

Expect a new raw tree `_projection-vllm-nemotron.scenario` (3 files) plus its inventory, and
`1 appended`. Both artifact rows are `REGISTER_ONLY` / `RAW_REGISTERED` — a projection is
registered, never evidence — and the SCENARIO label rides in the artifact_ref, because a
record cannot carry the marker itself.

## 3. Replay proof

```powershell
Gepetto.E3.llmac ingest-bundles          # 0 appended, 24 no-op
Gepetto.E3.llmac status                  # 8 rows, verdicts matching the committed fixture
```

Fixture: `tests/e3/fixtures/gate_effective_verdicts.json`. Parity is 8/8 through the command,
not merely through the views.

## 4. Demo catalog entry — the one operator act

```powershell
# OPERATOR:
Gepetto.E3.llmac catalog author Gepetto/E3/llmac/catalog_specs/s2a-acceptance-demo.v1.json `
    --authority OPERATOR_INTERIM --operation-id <your-decision-id>

# then, with the binding_ref it printed:
Gepetto.E3.llmac catalog resolve <binding_ref>                       # RESULT RESOLVED, exit 0
Gepetto.E3.llmac catalog resolve catalog:s2a-acceptance-demo/v1/<64 zeros>
                                                                     # CATALOG_DIVERGENT, exit 4
```

The second call shows the refusal live: a binding whose digest disagrees with the frozen entry
is refused before any consumer proceeds.

## 5. Descriptor gate — first production invocation

```powershell
Gepetto.E3.llmac catalog show                 # read the spark-509a-platform@v1 binding_ref
Gepetto.E3.llmac descriptor gate --descriptor <binding_ref> `
    --observation db6092d16f8d8e3d173804b0e2c2e843a1e79f2a103d40565a4d8174d8302889
```

Expect `gate PASS`, `descriptor_digest db35007f…`, `observation_digest db6092d1…`, exit 0.

## 6. Effective-view reads · 7. Snapshot export

```powershell
Gepetto.E3.llmac status
Gepetto.E3.llmac ledger-status

Gepetto.E3.llmac export
Gepetto.E3.llmac ledger-status --strict        # unexported 0, RESULT CLEAN, exit 0
```

The manifest binds `exported_through_seq`, `event_count`, `head_event_digest` and
`manifest_digest`. `--strict` is the stage-close hook: non-zero while anything is unexported.

## 8. Verified restore

```powershell
Gepetto.E3.llmac restore Gepetto/E3/llmac/data/llmac.db --into <scratch>\llmac.db
Gepetto.E3.llmac verify --db <scratch>\llmac.db
```

All six integrity checks PASS, including the projection-parity rebuild. A candidate that fails
any check leaves the target untouched.

## 9. Untouched proof

```powershell
Gepetto.E3.llmac reconcile                     # ZERO UNACCOUNTED on both roots
```

Hash the live ledger before step 7 and after step 8: identical. Export and restore read; they do
not write to what they read.

---

## What a green run means

The foundation holds: events are the only truth, projections rebuild from them, the catalog
authorizes and refuses, the descriptor gate compares authorized expectation against measured
observation, the backup contract exports under one snapshot and restores whole-file, and both
evidence roots account for every file.

**It does not mean campaign-ready.** No campaign path, no cell runner, no live start, no
consumer. Those are S2b, and G4 closes there.
