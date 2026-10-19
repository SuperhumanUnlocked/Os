# Product hook interfaces

| Hook | Contract |
|---|---|
| prepare-commit-msg | Master merges require schema-v1 VERIFIED integrate state from the Git common directory, bound HEAD and MERGE_HEAD from the worktree Git directory. No DevInfra import or discovery key. |
| pre-push | Protected master ranges retain the VERIFIED merge/fingerprint checks. Fingerprinting uses canonical product Python and gepetto_devinfra.quality.integration. Lane pushes need no tool discovery. |
| Discovery | One resolve_devinfra_root function reads gepetto.devinfraRoot only from the common local config with includes disabled. Absolute existing root and exact package/integration origins required; named failures block protected pushes. |
| Import order | Product root first, discovered tool root second; no ambient PYTHONPATH inheritance. |
| Activation | PL selects the tested executable revision. Discovery is not activation. AP-4a owns activation and immutable run-bound executable selection behind the resolver. |
| Shared state | One common-dir gepetto-run-state.json and gepetto-run-archive. State/plan/receipt schemas, atomic controller writes and recovery route semantics unchanged. |

No machine-specific discovery path is tracked here. Hook self-tests and audited break-glass behaviour remain unchanged.
