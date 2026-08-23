# Dependency Reporting - Fact Sheet

**Component:** Gepetto.Epoptis.dependency_reporting
**Fact Sheet Version:** v1.0.0
**Describes Code Version:** BL-121 (AP-1 … AP-4d-ADD)
**Last Updated:** 2026-08-17
**Maintainer:** Mirko Kubin
**Status:** Production-Ready

Observation only. This component reports dependency state; it never installs, upgrades, resolves, repairs or recommends.

---

## Interface

### Entrypoints
| Entrypoint | Use |
|---|---|
| `Invoke-DependencyReport.ps1` | Canonical. Resolves `<repo-root>\.venv\Scripts\python.exe` and runs the module directly. No uv in the startup path. |
| `python -m Gepetto.Epoptis.dependency_reporting.report` | Direct module call. Requires the canonical interpreter and `PYTHONPATH=D:\Gepetto_Os`. |

### Quick Example
```powershell
cd D:\Gepetto_Os
.\Gepetto\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1
```

### CLI Flags
| Flag | Default | Effect |
|---|---|---|
| `--manifest` | module `dependency_manifest.yaml` | Manifest path |
| `--repo-root` | derived from module location | Observation root; drives all fixture-based tests |
| `--reports-dir` | module `reports/` | Output directory |
| `--print-md` | off | Also render the markdown view to stdout |

### Launcher Exit Codes
| Code | Meaning |
|---|---|
| 64 | Canonical `.venv` absent |
| 65 | Interpreter absent |
| 66 | Module not importable |

Version drift is NOT an exit condition. The launcher starts, the reporter records the drift.

---

## State

**Manifest:** `dependency_manifest.yaml` — 12 rows. Hand-maintained only where no machine-readable authoritative source exists; everything else is joined at report time.

**Output:** both replaced atomically per run (temp file, then rename). `reports/` is gitignored.
| File | Role |
|---|---|
| `reports/latest.json` | Primary artifact, machine-readable, complete |
| `reports/latest.md` | Rendered view. Lossy and self-declared as such. Carries absolute `generated_at`. |

**Cache:** `.upstream_cache/` — one file per upstream response, ≥24 h, gitignored. Doubles as the offline path.

---

## Observation Axes

| Axis | Scope | Network |
|---|---|---|
| Declared | Installed value vs the system's own declaration, with file and line | no |
| Upstream | Installed value vs latest observable stable release | yes |
| Integrity | SHA match where a digest is published | yes |
| Liveness | Last release date, recent release dates, deprecation signals | yes |

### uv World Checks (per world, independent verdicts)
| Check | Question |
|---|---|
| Lock currency | Is `uv.lock` current for `pyproject.toml`? |
| Environment | Do installed packages match the uv-native projection of the frozen lock? |
| Interpreter conformity | Does `.python-version` match the interpreter the environment actually runs? `pyvenv.cfg` corroborates; a contradiction between the two is reported. |

### Upstream Scope
| Population | Upstream observed |
|---|---|
| Every direct declaration of both uv worlds (24 today: 17 root + 7 device-agent, 17 distinct package names) | yes, via PyPI PEP 691 JSON simple API |
| Transitive packages | no — resolved, not independently upgradable |
| Toolchain rows | yes, per row adapter |

---

## Dependencies

**Requires:** uv (`uv tree --frozen --format json` for the world projection; `uv export --locked` for lock currency) · winget (manager-native enumeration) · PyPI · GitHub Releases API (tunnel-client) · npm registry (git-mcp-server) · `packaging` (PEP 440 comparison)

**Used By:** none today. `latest.json` is the designated consumer surface for any future UI tab or local-model consumer.

---

## Key Concepts

- **observation_status:** `ok | source-unavailable | manager-failed | parse-failed`. Any `unknown` comparison MUST carry a non-ok status.
- **comparison_declared / comparison_upstream:** the two comparison axes, reported separately per row.
- **Declaration-capped row:** the latest published version does not satisfy the declared specifier. Distinct from a plain `behind`, where a lock refresh suffices.
- **world_state:** per-uv-world container for the three world checks.
- **upstream_liveness:** `latest_release_date`, `recent_release_dates[]`, `deprecation_signals[]`.
- **unmanaged_reason:** typed reason for `manager_ref: null` — `os-delivered | external-manager-no-row | manual-vendor-drop | unmanaged-finding`.
- **Coverage block:** per-run statement of what was NOT observed — `covered_surfaces`, `explicitly_deferred`, `unresolved_discoveries`, `discovery_errors`, `conflicting_sources`.

---

## Gotchas

- **A green report is not a green system.** It holds for the named surfaces at the named time, minus the coverage block's omissions.
- **`uv-world-device-agents` observed on ProArt says nothing about Spark.** `uv.lock` resolves universally; the installed set follows from the projection for platform and interpreter, so a Linux target differs by construction.
- **Bootstrap limit.** Environment observation holds only while the reporter's own runtime prerequisites remain executable. A failed start is a failed observation, never proof of conformity.
- **The reporter cannot observe itself.** Its runtime dependencies live in the observed `uv-world-root`; a defect in them appears as a crash, not as a row.
- **`uv tree --preview-features json-output` is an experimental interface.** A schema change degrades the environment check to `unknown`/`parse-failed`, never to an empty expected set. A uv upgrade is the triggering event.
- **`latest.md` cannot know its own age when read.** Use the absolute `generated_at`; regenerate before acting.
- **Lock currency verdict is the exit code, not the prose.** `uv export --locked --offline` may blame a missing registry rather than the changed requirement.
- **The launcher is not a guard.** It makes the safe path canonical; direct invocation remains possible.
- **A bare `uv run` against this module reproduces incident E-1.** It auto-syncs before Python starts and rebuilds the canonical `.venv`.

---

## Invariants

- Running dependency reporting MUST NOT install, remove, upgrade, synchronize, rewrite locks or otherwise reconcile the state it observes.
- Every uv subprocess MUST use the read-only verb allowlist with mandatory `--frozen`/`--locked` and `--offline`.
- Reports MUST NOT contain `update_required`, `recommended_version` or `should_upgrade`.
- A value read from a declaration source MUST NOT be reported as that row's observed value.
- A missing observation MUST be reported as `unknown` with a reason, never as `conforms`.
- The reporter MUST NOT delete any file.
- Manifest rows MUST NOT be hand-maintained where a machine-readable authoritative source exists.
- Schema and enum extensions are ESCALATE, never executor decisions.

---

## Test/Smoke

```powershell
cd D:\Gepetto_Os
.\.venv\Scripts\python.exe -m pytest Gepetto\Epoptis\dependency_reporting\tests
.\Gepetto\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1 -print-md
```

Non-interference is proven by a fixture whose pin and environment interpreter deliberately differ: a full observation run leaves all 14 fingerprinted surfaces byte-identical.
