# Product development launchers

| Product entry | Role |
|---|---|
| tools/dev-lanes.ps1 | Executed PowerShell floor check, parameter forwarding, verified revision selection and delegation. |
| tools/lane-exec.ps1 | Same launcher boundary for test execution. |

Controller truth and invocation contract: <gepetto.devinfraRoot>/tools/dev-lanes.FACT_SHEET.md.
Setup, activation and immutable export contract: <gepetto.devinfraRoot>/FACT_SHEET.md.
These references locate documentation; executable discovery reads the product common-local
gepetto.devinfraRoot configuration, never this prose. An active/recoverable run uses its
verified bound export; otherwise the activated revision is selected. Missing or invalid
activation/binding refuses. No gate/controller implementation is kept in this repository.

Command syntax is the DevInfra controller's. Explicit -CanonicalPython wins; omitted uses
<RepoRoot>/.venv/Scripts/python.exe. The launcher never activates a revision.
