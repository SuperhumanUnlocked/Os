# Assessment Coding sandbox

The assessor-only harness that runs a candidate repository's public and hidden
checks in an isolated Docker sandbox (BL-158 WO-1-F3a-1). It assesses Subjects;
it is not a Worker sandbox (BL-156). Contract and timeouts: `contract.py`,
`harness.py`; facts: `Gepetto/E3/assessment/FACT_SHEET.md` §6, §8b, §12.

## Files

| File | Role |
|---|---|
| `compose.yaml` | The one security profile: pinned image digest, `pull_policy: never`, no network, read-only root, all capabilities dropped, `no-new-privileges`, 64 pids, 256 MiB, 1 CPU, 16 MiB `noexec` tmpfs for `/workspace` and `/tmp`. Never edited per case. |
| `contract.py` | Case manifest (`case.json`) validation, case identity, oracle identity. |
| `harness.py` | Host launcher: the driver's JSON stdin, the host timeout. |
| `driver.py` | Generic driver, runs in the WSL oracle interpreter (stdlib + `inspect_ai`, no Gepetto import). |
| `provision.py` | Pulls and verifies the pinned image. |

A case is a directory holding `case.json` (first case:
`../repository_maintenance/`; the generic Coding pool, WO-1-F3a-2:
`../coding/cases/`; the repository slice, WO-1-F3b: `../repository/cases/`). Only the files the manifest lists are read. The
driver's compose project name is fixed: one host runs one sandbox at a time.

## Provisioning the image

The profile never pulls (`pull_policy: never`): the image has to be in the
oracle's Docker daemon (WSL `Ubuntu-24.04` by default) before a run. From the
repository root, in the assessment world:

```
Gepetto\E3\assessment\.venv\Scripts\python.exe -m Gepetto.E3.assessment.instruments.sandbox.provision --dry-run
Gepetto\E3\assessment\.venv\Scripts\python.exe -m Gepetto.E3.assessment.instruments.sandbox.provision
```

`--dry-run` prints the two commands (`docker pull <image@digest>`,
`docker image inspect`) and runs nothing. Without it the script pulls exactly
the pinned digest and verifies that the daemon lists it among the image's repo
digests; exit 0 = present. The oracle runtime's location comes from
`GEPETTO_ASSESSMENT_ORACLE_DISTRO` / `GEPETTO_ASSESSMENT_ORACLE_PYTHON`
(`oracle_runtime.py`). Each run records the same inspection as
`oracle_runtime.sandbox_image_digest` in its snapshot.

The image stays the stdlib-only `python` image. A richer image is a separate
decision (AP-5).
