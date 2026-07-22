# fixtures/prp_full_logs/PROVENANCE.md — full-log regression class (BL-052A-S1)

Unlike `../prp_init_logs/`, these are **whole, uncut init logs**. They exist because the
excerpt fixtures had never exercised a parser against a complete log, and two defects hid
in exactly that gap (the silent empty record on run `019f8175`, then the dense/no-parser
`stage=parse` failure on P-3). Curation cannot regress what curation removed.

## Files

| File | Source (spark-509a) | Capture | sha256 |
|---|---|---|---|
| `runtime-init-trtllm-20260720T153332-h1.log` | H1 launch, `prp-h1` container | `docker logs prp-h1` | `c63030768a4cb9aedc291e778834281c68c01f4192e5194df09ef0bc740afad4` |
| `device-state-20260720T153332-h1.json` | same run | device-state capture command recorded in the file | `6d58694737612e811c77b5f180dbf41fcd0d72777b42f46a1581fb0fa9837c70` |
| `runtime-init-vllm-20260721T075429-p3.log` | P-3 launch, stock vLLM 26.06 container | `docker logs prp-p3` | `cd1827baefc9179d4766c09bbe1b37b993f84b36161868ba21bf842660f8164f` |
| `device-state-20260721T075429-p3.json` | same run | device-state capture command recorded in the file | `66dc243248e40502495ae6d347d3718ce6c7551e5236b347f2762da07adca480` |

Hashes are pinned in `tests/e3/test_full_log_ingest.py::TestFixtureFrozen`. The files are
**frozen**: if a fixture contradicts an expectation, the fixture wins.

## Sanitization

Copied byte-exact, no edits. Each was scanned before placement for token patterns
(`hf_[A-Za-z0-9]{20,}`), `token=`, `api_key`, `password`, `Bearer `, and `HF_TOKEN=`;
none matched. Environment variables appear by NAME and state only
(e.g. `HF_HUB_OFFLINE is True`), never with a secret value. Addresses are loopback.

## What each covers

- **h1 (trtllm rc21):** dual identity, effective-config model/revision, `Using LLM with
  PyTorch backend`, tool parser `LEGITIMATELY_ABSENT` under the PRP carve-out.
- **p3 (vllm 26.06):** DENSE model, launched with no parser flag. No MoE selection line can
  exist and no parser was requested, so neither absence is missing evidence — the log that
  the expectation-relative requirement rule was built against. Also the only fixture
  carrying the enum-qualified attention form (`Using AttentionBackendEnum.X backend.`).
