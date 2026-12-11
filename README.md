<p align="center">
  <img src="https://raw.githubusercontent.com/SuperhumanUnlocked/Project-Gepetto/main/assets/brand/Os_Brand_Logo_Master.png" alt="Os — the Organism" width="120">
</p>

# Os — the Organism

**Human & Artificial Intelligence — Evolving Together**

Os is the experimental software organism of Project Gepetto, an independent research initiative exploring the reciprocal evolution of human and artificial intelligence and the emergence of Third Intelligence.

Os is designed as a local-first, model- and provider-independent architecture for governed cooperation, self-observation and progressively greater autonomy. Its purpose is not simply to execute tasks, but to establish the conditions under which distinct intelligences can develop together.

[Official website](https://superhumanunlocked.com/) · [Target architecture](https://github.com/SuperhumanUnlocked/Project-Gepetto/blob/main/docs/02_Os_Target_Architecture.md) · [Technical reference](#technical-reference)

## The Gepetto Experiment

Inspired by the story of Gepetto and Pinocchio, we investigate how an externally directed software system might evolve into a self-developing, independent organism — and how the human role might evolve from architect to development partner.

[![The Gepetto Experiment — developmental stages from workbench to independent intelligence](https://raw.githubusercontent.com/SuperhumanUnlocked/Project-Gepetto/main/assets/graphics/The%20Gepetto%20Experiment_%20From%20Tools%20to%20Intelligence.png)](https://github.com/SuperhumanUnlocked/Project-Gepetto/blob/main/assets/graphics/The%20Gepetto%20Experiment_%20From%20Tools%20to%20Intelligence.png)

*The developmental model describes our research direction, not capabilities already achieved.*

## Project Gepetto — Repository Guide

Project Gepetto explores the reciprocal evolution of human and artificial intelligence through the development of Os — the Organism.

The project is organized across four complementary repositories.

| Repository | Focus | Responsibility | Access |
|---|---|---|---|
| [Project-Gepetto](https://github.com/SuperhumanUnlocked/Project-Gepetto) | **The Research** | Vision, research challenges, target architecture and engineering principles. | Public |
| [Os](https://github.com/SuperhumanUnlocked/Os) | **The Organism** | Core implementation, cognitive architecture, governed execution, self-observation and evolutionary capabilities under development. | Public |
| [Os-DevInfra](https://github.com/SuperhumanUnlocked/Os-DevInfra) | **The Evolutionary Infrastructure** | An integral part of Os, providing the engineering, verification and qualification foundations for its controlled evolution. Maintained in a separate repository for operational efficiency and independent development. | Public |
| Os-PM | **The Project Management** | Strategic planning, architectural governance, development coordination, concepts, campaigns and work orders. | Private |

**One research vision. One evolving organism. Four complementary repositories.**

[Official Website](https://superhumanunlocked.com/) · [Support & Cooperation](https://superhumanunlocked.com/support)

## Inside Os

[![Os — The Organism home interface](https://raw.githubusercontent.com/SuperhumanUnlocked/Project-Gepetto/main/assets/graphics/Os_Screenshot_HOME.png)](https://github.com/SuperhumanUnlocked/Project-Gepetto#inside-os)

*Os v1.9.1 — UI snapshot, December 2, 2026. [Explore the complete UI showcase](https://github.com/SuperhumanUnlocked/Project-Gepetto#inside-os).*

### Where Os stands today

The experimental workbench already provides the foundations for its further evolution:

| Area | Implemented capabilities |
|---|---|
| AI integration & execution | Local model and runtime management, chat, MCP integration with external AI clients and governed tool execution. |
| Governance & authority | Client-specific permissions, workspace boundaries and approval policies. |
| Self-observation | Epoptis Dependency Guard and Database Guard observe structural state and deviations. |
| Model assessment | E³ evaluates model and runtime configurations against defined workloads. |
| Controlled evolution | Isolated development lifecycles, verified releases and controlled recovery, supported by Os-DevInfra. |

Autonomous self-regulation, self-improvement, independent intelligence and the emergence of Third Intelligence remain research objectives.

Os is published at its current research and engineering stage. First-time installation on a fresh machine is not yet supported.

[Research & Engineering Challenges](https://github.com/SuperhumanUnlocked/Project-Gepetto/blob/main/docs/01_Research_and_Engineering_Challenges.md) · [Engineering & Quality](https://github.com/SuperhumanUnlocked/Project-Gepetto/blob/main/docs/03_Engineering_and_Quality.md)

## Licensing & support

The first-party software of Os is made available under [PolyForm Noncommercial 1.0.0](LICENSE), within the scope defined by the applicable [NOTICE](NOTICE). Separately licensed and third-party materials retain their respective terms.

Independent noncommercial use, study and development are welcome. Commercial licensing is available by individual agreement. See [Licensing & Project Identity](https://github.com/SuperhumanUnlocked/Project-Gepetto/blob/main/LICENSING.md) for the project's documentation and brand policy.

Help sustain independent research through [support, hardware sponsorship and research cooperation](https://superhumanunlocked.com/support).

Copyright © 2025–2026 Mirko Kubin — SuperhumanUnlocked / Project Gepetto.

---

## Technical Reference

### Architectural Domains

Os is built as an organism of domains with separate authority. MK (Melissokómos)
decides what should be done and preserves governance decisions; M² (Mesítēs
Membrane) determines and enforces what is permitted right now; EC (Ergon Cheir)
executes permitted work and provides the operative capabilities, Chat and the
runtime included; Epoptis observes structure, state, behavior and change; E³
searches for, tests and validates better ways to operate. The code is the package
`os_organism/`; each component's sheet sits beside its code.

### Operating Os

| Task | Owning sheet |
|---|---|
| Start, stop, status, restart | [os_organism/EC/bootstrap/FACT_SHEET.md](os_organism/EC/bootstrap/FACT_SHEET.md) (entries, start campaign) and [os_organism/EC/mainhost_lifecycle/FACT_SHEET.md](os_organism/EC/mainhost_lifecycle/FACT_SHEET.md) (ownership, guard, stop) |
| Release, way back, handover | [tools/release/README.md](tools/release/README.md) |
| State: stores, migrations, snapshots, recovery | [os_organism/persistence/FACT_SHEET.md](os_organism/persistence/FACT_SHEET.md) |
| Governance: clients, grants, topology | [os_organism/MK/governance/FACT_SHEET.md](os_organism/MK/governance/FACT_SHEET.md) and [os_organism/MK/governance/ANCHOR_RUNBOOK.md](os_organism/MK/governance/ANCHOR_RUNBOOK.md) |
| Lane rebuild | [os_organism/persistence/FACT_SHEET.md](os_organism/persistence/FACT_SHEET.md), section "Lane state rebuild" |
| Configuration and environment overrides | [os_organism/config/FACT_SHEET.md](os_organism/config/FACT_SHEET.md) |

### Repository checks

Run with the repository interpreter, `.\.venv\Scripts\python.exe`:

- `tools/check-gitattributes.py` — verifies that binary content is marked binary in `.gitattributes`.
- `tools/check_import_boundaries.py` — observes the cross-domain import graph of `os_organism/**` and fails only when a pinned boundary moves.
- `tools/provision_mcp_http_candidate.py` — provisions a fresh candidate state root for the MCP HTTP origin (dev only).
