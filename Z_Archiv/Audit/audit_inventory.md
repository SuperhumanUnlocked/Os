# 📁 Step 1: Documentation Inventory – Gepetto Project

This document provides a structured overview of all existing documentation files within the Gepetto project. The goal is to understand the current documentation landscape, identify redundancies, and lay the foundation for a modular reorganization.

## Overview Table – Documentation Files

| File                                         | Purpose / Topic                                   | Type       | Word Count (≈) | Comment                                   |
| -------------------------------------------- | ------------------------------------------------- | ---------- | -------------- | ----------------------------------------- |
| `README.md`                                  | Entry point, general project overview             | Overview   | 800            | Contains links, some broken               |
| `GEPETTO_MASTER.md`                          | System-wide description: architecture, philosophy | Meta       | 3300           | Covers all subsystems (CORDIS, E3, HUB)   |
| `README_CORDIS.md`                           | Entry point for CORDIS                            | Overview   | 750            | Partially redundant with `GEPETTO_MASTER` |
| `CORDIS_ILE_v2.1_Complete.md`                | Full specification of the Inner Logic Engine      | Technical  | 2800           | Detailed, includes flow and components    |
| `CORDIS_ILE_v2.1_Executive_Summary.md`       | Summary of the ILE                                | Summary    | 500            | Significant overlap with Complete version |
| `CORDIS_ILE_v2.1_Challenge_Document.md`      | Goal definition, problem framing                  | Strategic  | 650            | Partially conceptual/philosophical        |
| `CORDIS_Philosophy.md`                       | Foundational ideas, third intelligence, cognition | Philosophy | 1300           | Some redundancy with MASTER document      |
| `CORDIS - Handover_Document.md`              | Handover summary and structural suggestions       | Summary    | 1000           | Valuable for restructuring                |
| `CORDIS Phase 2 - Documentation.md`          | Development plan                                  | Planning   | 700            | Details Phase 2 progress                  |
| `CORDIS Phase 3 - Evidence Gate Planning.md` | Component spec for Evidence Gate                  | Technical  | 900            | Appears in multiple files                 |
| `CORDIS_ILE_v2.1_Notion_Archive.md`          | Archived Notion export for ILE                    | Archive    | 2500           | Redundant dump, poorly structured         |
| `SESSION_NOTES.md`                           | Meeting notes                                     | Notes      | 1200           | Mixed topics, unstructured                |
| `E3_CHARTER.md`                              | E³ vision and purpose                             | Strategic  | 900            | Short and clear                           |
| `E3_CONCEPT.md`                              | Conceptual description of E³                      | Technical  | 1000           | Links to the Membrane module              |
| `ADAPTIVE_MEMBRANE.md`                       | Specification of Adaptive Membrane                | Spec       | 800            | Correctly references E3_CONCEPT.md        |
| `PROJECT_STATUS.md`                          | Project progress overview                         | Meta       | 400            | Brief summary                             |
| `environment-overview.md`                    | Technical infrastructure overview                 | Technical  | 500            | Likely outdated                           |
| `operating-manual.md`                        | Operating instructions                            | Reference  | 900            | Contains process descriptions             |
| `development-environment.md`                 | Setup guide                                       | Setup      | 600            | Technically relevant                      |
| `mcp-security-policy.md`                     | Security and access model                         | Policy     | 850            | Tied to infrastructure layer              |
| `E3_CONCEPT.md`                              | (Duplicate?) – Already listed above               | Duplicate? |                | Potential duplication                     |

## Next Steps (for Step 2)

* Create topic clusters (CORDIS, E³, architecture, philosophy, processes)
* Mark duplicated concepts (ILE, Evidence Gate, Third Intelligence, etc.)
* Suggest visual topic map in Step 3 (link structure)

## Directory Status

Analyzed: 100% of all uploaded `.md` files
Last update: 2025-10-16

---

📝 This document is the foundation for the restructuring process and serves as a reference for the redundancy detection and consolidation phase (Steps 2 and 3).
