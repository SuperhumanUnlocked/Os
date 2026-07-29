# SCENARIO — vllm-nemotron

**This is a contract-valid scenario, built from real S1 values. It was never sealed, it is
not corpus, and it makes no execution claim.**

Nothing here was captured by a run. The records are authored inputs that satisfy Profile
Record v1 and Resolved Launch Descriptor v1 so the W6-A rendering path has something real
to render; they are the D-17 answer to "no pre-W8 record authoring" — a scenario, not a
repaired corpus member. The first real pair is W8 Column Open.

A record cannot carry its own SCENARIO marker: both contracts refuse unknown fields, so the
label lives in the directory name, the file names and this file.

## Files

| File | What it is |
|---|---|
| `profile.json` | Profile Record v1 — the technical configuration and its two hashes |
| `resolved_launch.json` | Resolved Launch Descriptor v1 — device binding, endpoint, and the D-16 bind origin |
| `evidence.json` | The Evidence v2 record the elevated memory fraction cites. Authored here, never harvested — it proves the value is *representable*, not that a publisher was read |

## Where the values come from

| Field group | Source |
|---|---|
| artifact identity, quantization build, image digest, image tag | `snapshots/prp/p5-nemotron-vendor.json` `subject_descriptor` |
| every launch parameter, parser ids, plugin container target, environment names | `tests/e3/prp_reproducers.py` — the vendor recipe that reproduces the snapshot's stored `startup_profile_hash` |
| runtime version | run bundle `019f8b04` `effective_config_diff.effective.runtime_version` |
| device id, endpoint, readiness path and budget | `snapshots/prp/p5-nemotron-vendor.json` |
| served model name | run bundle `019f8b04` `_launch.served_model_name` |
| `bind_host` / `bind_port` | the recipe's own `--host 0.0.0.0 --port 8001`, matching all ten `targets/dgx_spark/scripts/vllm_*_start.sh` under `--network host` |

## Not to be confused with

- **The evidence root** (`llmac_evidence_root`) — run bundles and harvest records. Nothing here belongs there, and a test asserts the paths stay disjoint.
- **`snapshots/prp/`** — sealed S1 subject snapshots with hash-pinned identities.
- **A campaign cell** — no cell, no hypothesis, no qualification.

## Use

```powershell
cd D:\Lab; $env:PYTHONPATH="D:\Lab"
uv run --locked python -m Gepetto.E3.llmac generate-launch `
  Gepetto\E3\llmac\scenarios\vllm-nemotron.scenario\profile.json `
  Gepetto\E3\llmac\scenarios\vllm-nemotron.scenario\resolved_launch.json `
  --evidence-corpus Gepetto\E3\llmac\scenarios\vllm-nemotron.scenario\evidence.json
```
