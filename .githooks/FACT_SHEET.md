# Product hook interfaces

| Hook | Contract |
|---|---|
| prepare-commit-msg | Master merges require schema-v1 VERIFIED integrate state from the Git common directory, bound HEAD and MERGE_HEAD from the worktree Git directory. No DevInfra import or discovery key. |
| pre-push | Protected master ranges retain the VERIFIED merge/fingerprint checks. Fingerprinting uses canonical product Python and `<package>.quality.integration` of the bound export, where `<package>` is `os_devinfra` (or `gepetto_devinfra` in an export of the older layout; exactly one must be present). Lane pushes need no tool discovery. |
| Run-bound resolver | One resolve_devinfra_root function reads the VERIFIED common run state devinfra binding. Its source_root/revision/export_identity identify a Git-verified export; all bytes verify before import. Discovery/activation config cannot redirect the run. Exact package/integration origin required; consumed binaries remain separately hash-verified through the bound export manifest; named failures block protected pushes. |
| Import order | Product root first, run-bound verified export second; no ambient PYTHONPATH inheritance. |
| Activation | The operator activates the tested executable revision. Discovery is not activation. Activation selects new runs; existing runs retain their verified binding behind the resolver. |
| Shared state | One common-dir gepetto-run-state.json and gepetto-run-archive. State schema 1 adds mandatory devinfra binding; plan v3/receipt v2 bind the tool revision and export identity. Atomic controller writes/archive ordering and already-bound recovery routes unchanged. Legacy unbound conversion refuses LEGACY_UNBOUND_RUN; current activation is never adopted. |

No machine-specific discovery path is tracked here. Hook self-tests and audited break-glass behaviour remain unchanged.

Product tools/dev-lanes.ps1 and tools/lane-exec.ps1 perform verified-export selection before delegation. Existing/recoverable common state wins over activation; the hook continues using that same run binding. Launchers execute the host PowerShell floor and pass product canonical Python (explicit wins; omitted defaults to the product root .venv).

Probe-child environment boundary: every Invoke-BindingProbe removes all inherited GIT_* variables in its ProcessStartInfo environment before spawning Git or the isolated verifier. GIT_DIR, GIT_COMMON_DIR and GIT_CONFIG* cannot redirect common-dir/config/verifier discovery away from the explicit product root. The caller environment and delegated parameters remain untouched. Synthetic foreign-verifier tests cover both product launchers; their bootstrap functions are pinned byte-identical to both DevInfra entrypoints.
