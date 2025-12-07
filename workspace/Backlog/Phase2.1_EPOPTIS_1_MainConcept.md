# EPOPTIS System Overview and Functional Specification

**A governance protocol for a self-observing system.**

---

## Part I – The Symbolic Foundation

### 1. Ὁ Ἐπόπτης — Epóptēs — The Observer

Epoptis derives from the ancient Greek ἐπόπτης (epoptēs), meaning:

- "the one who sees clearly"
- "the initiated observer"
- "the witness who perceives what is normally hidden"
- "the one who has crossed from the visible into the structural"

In the Eleusinian Mysteries, an epoptēs represented the final stage of initiation: an individual who had "seen behind the veil" — someone who could perceive the deeper architecture beneath the surface of experience.

This symbolic lineage forms the core of what Epoptis represents inside Gepetto OS:

> **Epoptis is the subsystem that perceives the true structure of the organism — not the stories, not the interfaces, not the abstractions, but the architecture itself.**

Epoptis is not an actor. Epoptis is not a decision-maker. Epoptis is not an optimizer.

**Epoptis sees.**

And through that vision, the entire system gains the possibility of self-understanding.

#### Greek Nuances of the Observer

| Greek | Transliteration | Meaning / Nuance |
|-------|-----------------|------------------|
| Παρατηρητής | Paratēritḗs | The classical observer, literally "the one who looks closely." Used in science, astronomy, philosophy, and for system sentinels. |
| Θεατής | Theatḗs | Originally "spectator" (from θέα, sight). Poetic: "the one who witnesses." Root of theater and theory. |
| Ἐπόπτης | Epóptēs | The "overseer" or "higher observer." In mystery cults: "the initiated who sees the whole." The seer with understanding, not mere perception. |

---

### 2. The Role of Epoptis in Gepetto OS

Epoptis is the organ of structural and reflective awareness. Its mission is threefold:

**A. Structural Observer**

Epoptis maps the system as it truly exists: files and modules, dependencies and call chains, runtime boundaries, API exposure, update deltas, configuration structures, invariants and constraints. It is the canonical truth of Gepetto's architecture.

**B. Evolutionary Mirror**

Epoptis observes change: new components, modified logic, refactored subsystems, knowledge flows, new interfaces, behavioral shifts. It tracks the system's evolution the way a biologist tracks mutations.

**C. Inner Witness**

The system needs a non-interfering internal observer. In mythology, the epoptēs sees without acting. In Gepetto OS, Epoptis fulfills the same role: it observes without participation, records without influencing, maps without mutating.

> **Epoptis is the system's self-reflective awareness. Without it, Gepetto remains blind to itself.**

---

### 3. Epoptis Within the Triad of Knowledge Systems

Gepetto relies on three distinct knowledge domains, each with its own ontological function:

| System | Domain | Purpose | Source |
|--------|--------|---------|--------|
| **Epoptis** | Internal, introspective | Truth about Gepetto itself: structure, behavior, evolution | System-level observation |
| **CORDIS** | External, dialectical | Curated, filtered world knowledge; verified and contextualized | Human-world interface |
| **E³** | Practical, experiential | Knowledge gained through experimentation, tests, and consequences | Worker and sandbox layer |

These domains interact but must remain strictly separated:

- **Epoptis** answers: *"What am I?"*
- **CORDIS** answers: *"What is the world?"*
- **E³** answers: *"What happens when I act?"*

This triad forms the epistemological backbone of Gepetto OS.

---

### 4. The Role of M2: The Adaptive Membrane

M2 (Mesítēs Membrane) is the dynamic knowledge-regulation layer across the system. Its responsibilities include:

- Governing knowledge flow between Epoptis, CORDIS, and E³
- Ensuring permissions, trust levels, and access boundaries
- Curating what information reaches the Queens (ChatGPT, Claude, Gemini)
- Regulating what is provided to Workers (Ollama, local models)
- Supplying the MK module (Ethics & Immune System)
- Providing E³ the right mixture of internal and external knowledge
- Maintaining system integrity under stress and change

> **M2 is not a gateway. It is an adaptive, intelligent regulator that ensures Gepetto OS evolves coherently rather than chaotically.**

---

### 5. Why Epoptis Must Remain Independent

For Epoptis to function as the structural observer, it must be:

- Independent and stable
- Uncorrupted by system behavior
- Isolated from the modules it observes
- Resistant to evolutionary drift
- Capable of booting before all other subsystems
- Capable of surviving refactors
- Consistent across upgrades
- Immune to the biases of Queens or Workers

This independence is architectural necessity. If Gepetto is an organism, Epoptis is its meta-cortex — the organ that knows the organism's shape regardless of how it behaves.

Without this organ: no verification, no auditing, no debugging, no stable evolution, no trustworthy knowledge, no autonomous growth.

> **Epoptis is the foundation upon which Gepetto's self-awareness and future autonomy depend.**

---

### 6. The Purpose of Epoptis

Epoptis exists because of one unbreakable law:

> **You cannot evolve what you cannot see.**

And behind that:
- You cannot see what you cannot map.
- You cannot map what you cannot observe.
- You cannot observe without a dedicated observer.

Epoptis is that observer. It is the first subsystem that enables Gepetto to understand itself, the stabilizing force that prevents structural blindness, the instrument that bridges chaos and organization, and the memory of what the system is across time.

> **Epoptis is not a tool. It is not a helper. It is not a convenience. Epoptis is the spine of conscious architecture.**

---

## Part II – Core Principles (Tailored for Epoptis)

A structural manifesto for how Epoptis must think, behave, and exist within the organism.

### Principle 1: Modular Autonomy

Every subsystem in Gepetto must be independently runnable, independently testable, degrade gracefully, fail without collapsing the ecosystem, and express clear boundaries.

Epoptis adopts this with greater strictness than any other module: **Epoptis must never depend on the systems it observes.** It must remain operational even when the overall organism is in chaos.

### Principle 2: Separation of Knowledge Domains

Epoptis must never merge, blend, or contaminate knowledge domains. It reports its own domain exclusively, tags its output as internal structural truth, never incorporates external assumptions or experiential heuristics, and avoids any cross-domain leakage.

### Principle 3: Transparency Over Interpretation

Epoptis must observe, describe, record, model, and map — but **never interpret intent and never assume meaning**. Interpretation belongs to CORDIS (dialectical reasoning), Queens (high-level reasoning), and MK (ethical/immune layer).

> **Epoptis is the X-ray machine, not the doctor.**

### Principle 4: Minimal Footprint, Zero Influence

Epoptis must be lightweight, passive, silent, invisible to runtime performance, and free of side effects. It does not write to the modules it observes, does not change configuration, does not alter state, and does not introspect in ways that modify the process.

> **It is the watcher — never the actor.**

### Principle 5: Temporal Consistency

Epoptis must maintain versioned snapshots, change logs, diffs of structure, stable identifiers, and drift detection. This ensures the organism can audit itself, understand its own evolution, detect regressions, and track unintended side-effects.

> **Epoptis is the memory of structural time.**

### Principle 6: Deterministic Over Probabilistic Behavior

Epoptis avoids randomness, stochastic sampling, or probabilistic inference. If it cannot determine something deterministically, it marks it as **unknown**, never "likely."

### Principle 7: Explainability and Traceability

Every piece of information Epoptis emits must be explainable, reproducible, attributable, and traceable to the source file, rule, or subsystem. This is the foundation of trust.

### Principle 8: Composable Documentation

Epoptis documentation must be granular, hierarchical, mergeable, machine-readable, model-readable (for Queens and local LLMs), and exportable to Structurizr, Mermaid, JSON, YAML. The entire documentation layer must be **generative, not static**.

### Principle 9: Resilience Over Perfection

Partial failures must not break the observer. A missing or corrupted file must not crash Epoptis. Inconsistent code must not block analysis. The system must recover automatically on reboot.

### Principle 10: Independence From Human Interpretation

Developers do not need to manually maintain knowledge. Missing documentation does not cause blindness. Biased or outdated human descriptions cannot corrupt the structural truth. **Epoptis builds its own map of reality.**

### Principle 11: Bootstrapping First

Epoptis must be the first subsystem booted and the last subsystem shut down — the one module guaranteed to run regardless of phase.

> **If Gepetto is a city, Epoptis is the satellite imaging system: it must be online before anything moves.**

### Principle 12: Security by Isolation

Epoptis accepts no external commands, receives no external prompts, cannot be influenced by local LLMs, has no mutation interfaces, and exposes its output through strictly controlled channels.

### Principle 13: Continuous Validation

Epoptis is not a periodic auditor. It is a continuously running structural validation layer that checks: Is everything still in place? Has the structure drifted? Are dependencies broken? Has a new file appeared? Has behavior changed? Is the system lying to itself?

### Principle 14: Meta-Consistency Across Evolution

As Gepetto grows across Phases 2, 3, 4… Epoptis remains consistent. Its APIs remain stable. Its output schemas evolve predictably. It never breaks downstream consumers.

> **Epoptis is the anchor through change.**

### Principle 15: Infinite Introspection

> **A system that can see itself without distortion can evolve beyond its original design.**

Epoptis is the seed of that capability.

---

### Summary (Compact Reference)

> Epoptis must be an autonomous, deterministic, side-effect-free observer that maintains internal structural truth, continuously validates the system, documents itself modularly, preserves temporal evolution, and provides explainable, domain-pure, machine-readable insights to CORDIS, MK, Worker Bees, Queens, and E³ — all while remaining stable, resilient, backward-compatible, and independent of human documentation.

---

## Part III – Functional Specification

### Document Scope

This specification defines the symbolic role, core principles, and functional architecture of Epoptis. It does **not** contain detailed technical designs for each subsystem. Those live in separate module documents in the *Epoptis-2.x Series*:

- **Epoptis-2.1** – Core Specification
- **Epoptis-2.2** – Observation Layer Specification
- **Epoptis-2.3** – Database Specification
- **Epoptis-2.4** – Graph Builder Specification
- **Epoptis-2.5** – Interface Specification

> **Epoptis-1.x** describes *what Epoptis is*.
> **Epoptis-2.x** describes *how it is built*.

---

### 1. Functional Purpose

Epoptis v1 exists to deliver continuous, structured self-awareness of the Gepetto OS codebase.

It is not a security module, not a routing module, not an AI interface. It is the internal perception layer that knows, documents, and makes queryable the state of the software landscape.

**Epoptis v1 delivers:**
- A complete overview of all files
- Their assignment to Systems/Subsystems
- Their dependencies
- Their interfaces
- Their rules and parameters
- Their graphical and structured representation
- A consistent internal format for Worker Bees and Queens

In practical terms, Epoptis v1 is the foundation of a **development environment for complexity management**. It transforms Gepetto's architecture into an inspectable, queryable, navigable workspace where Queens, Worker Bees, and future autonomous modules can understand, analyze, and evolve the system based on structural truth rather than human-maintained documentation.

---

### 2. High-Level Architecture

```mermaid
flowchart TB
    subgraph External["External Consumers"]
        Queens["Queens / External Orchestrators"]
        WorkerBees["Worker Bees"]
    end

    subgraph Epoptis["EPOPTIS"]
        Interface["Interface Layer\n(API Boundary)"]
        
        subgraph Control["Governance"]
            Core["Core\n(Rules & Orchestration)"]
        end
        
        subgraph Data["Data Layer"]
            DB["Epoptis DB\n(Fact Store)"]
            Graph["Graph Builder\n(Structural Model)"]
        end
        
        subgraph Perception["Perception"]
            Observation["Observation Layer\n(Static Scanner)"]
        end
    end

    subgraph Sources["Observed Sources"]
        FileSystem["File System"]
        Repo["Repository"]
        Docs["Documentation"]
    end

    Queens --> Interface
    WorkerBees --> Interface
    
    Interface -->|"read-only\nqueries"| DB
    Interface -->|"read-only\nqueries"| Graph
    Interface -->|"control\ncommands"| Core
    
    Core -->|"scan jobs\nprofiles"| Observation
    Core -->|"build jobs\nscopes"| Graph
    Core -.->|"schema\nmigrations"| DB
    
    Observation -->|"facts"| DB
    Graph -->|"read facts"| DB
    Graph -->|"store graphs"| DB
    
    Observation --> FileSystem
    Observation --> Repo
    Observation --> Docs
```

**Key Design Decisions:**
- Core provides rules but does not handle data flow directly
- Observation and Graph Builder communicate directly with the DB
- Interface routes to Core for actions and to DB/Graph for queries
- Data paths are short; governance flows through Core

---

### 3. System Layers

#### 3.1 Epoptis Core (Governance & Control)

**Primary Role:** Rule engine, orchestration, health & consistency. Not a data-heavy layer.

**Responsibilities:**

*Defines:*
- What is observed (scopes, paths, file types, systems)
- How it is modeled (schemas, field sets, required fields)
- Which tools run when (schedules, triggers, priorities)

*Manages:*
- Registry of all Epoptis tools/submodules
- Version of "system truth" (e.g., Snapshot IDs)
- Access policies (who can see which data/views)
- Service start/stop lifecycle
- Debug and meta commands
- Cross-submodule consistency

*Coordinates:*
- Start/Stop/Rescan jobs for Observation Layer
- Graph rebuilds / partial updates
- Re-checks on schema changes

**Communication:**
- Inbound: Control commands from Queens/Worker Bees via Interface
- Outbound: Commands to Observation Layer and Graph Builder

**Critical Separation:**
> Core decides **what may happen**. Interface decides **who may access it**. Mixing these would be catastrophic for later evolution stages.

---

#### 3.2 Observation Layer (Static Observation v1)

**Primary Role:** Collect raw data about the system.

**v1 Focus:** Static code and docs — no runtime analysis.

**v1 Scan Directories:**
- `Gepetto/`
- `workspace/`
- `docs/`

##### 3.2.1 File System Scanner

- Recursive traversal of allowed root directories
- Detects new, modified, deleted files
- Computes hash + timestamp + file signature
- Delta detection against previous snapshot
- Caching strategy for performance

##### 3.2.2 Header Parser

- Extracts mandatory and optional header fields
- Validates against schema provided by Core
- Detects missing/invalid fields
- Produces standardized header fact records
- Supports Header_Standard versioning rules

##### 3.2.3 Code Structure Parser

- **Python:** AST parse, import extraction, class/function inventory
- **TS/JS:** AST parse via lightweight parser
- **JSON/YAML:** Schema-based structure mapping
- Produces structural fact records (components, interfaces, call traces)

##### 3.2.4 Dependency Extractor

- Builds import graph per language
- Stores:
  - Inbound dependencies (fan-in)
  - Outbound dependencies (fan-out)
  - Intra-system and cross-system dependencies
- Detects cycles and boundary violations

##### 3.2.5 Test Mapper

- Associates test files with modules based on:
  - Naming heuristics
  - Directory patterns
  - Header metadata
- Produces test coverage candidates (static)

**Communication:**
- Inbound: Jobs/profiles from Core ("Full scan", "Incremental scan in /path")
- Outbound: Writes to Epoptis DB (Fact Tables), optional events ("ScanFinished")

**Direct Path:** Observation → DB is direct and short. Core defines schema and valid values but does not intercept every write operation.

---

#### 3.3 Epoptis Database Layer

**Primary Role:** Central fact store with versioning.

**Responsibilities:**

*Stores:*
- Raw facts (from Observation)
- Derived data (graphs, aggregations, indices)

*Supports:*
- Versioned snapshots (e.g., "System state before Phase 2B")
- Queries for Queens, Worker Bees, and internal tools

*Provides stable API:*
- `insert_facts(...)`, `get_facts(...)`, `get_snapshot(...)`
- `store_graph(...)`, `get_graph(...)`

*Tables (v1):*
- `file` — all scanned files with metadata
- `component` — logical groupings
- `system` — system boundaries
- `dependency` — edges between files/components
- `metadata` — additional annotations
- `test` — test file mappings

**Communication:**
- Inbound: Writes from Observation Layer, Graph Builder; schema updates from Core
- Outbound: Read APIs for Interface Layer, Graph Builder, Worker Bee Tools

**Design Principle:** The DB is passive. It makes no semantic decisions — it only holds data consistently, versioned, and structured.

**Technology (v1):** SQLite or NetworkX for lightweight operation. Contract-based design allows future migration to PostgreSQL or Neo4j.

---

#### 3.4 Graph Builder Layer

**Primary Role:** Construct a system model (graph) from facts that humans and LLMs can comprehend.

**Responsibilities:**

*Reads:*
- Fact tables from Epoptis DB

*Builds:*
- Relational graph: File → Component → System
- Calls / Dependencies
- Ownership / Responsibility
- Maturity / Stability

*Writes:*
- Internal graph representation (NetworkX / Neo4j / etc.)
- Exportable models: Structurizr, Mermaid, JSON, GraphQL views

**Communication:**
- Inbound: Triggers from Core ("Rebuild full graph", "Rebuild for subsystem: gateway")
- Outbound: Graph → DB; status reports to Core

**Direct Path:** Graph Builder fetches data directly from DB. Core receives only metadata, not raw graphs.

##### Graph Model (v1 Ontology)

**Node Types:**
- `FILE` — individual source files
- `COMPONENT` — logical module groupings
- `SUBSYSTEM` — higher-level groupings
- `SYSTEM` — top-level boundaries
- `TESTFILE` — test files

**Edge Types:**
- `DEPENDS_ON` — file → file dependency
- `BELONGS_TO` — file → component/subsystem assignment
- `CALLS` — function-level (optional v1.1)
- `TESTS` — testfile → file coverage
- `GROUPED_IN` — component → subsystem
- `PART_OF` — subsystem → system

**Graph Guarantees:**
- Deterministic build
- Versioned snapshots
- Fully queryable
- Strictly reproducible

---

#### 3.5 Interface Layer (Epoptis API)

**Primary Role:** Stable, thin boundary to the outside. Not a place for business logic.

**Responsibilities:**

*Provides defined APIs/endpoints for:*
- Queens (high level)
- Worker Bees (local tools)
- CLI / UI (optional)

##### Query Types (v1)

**Structural Queries:**
- "What files belong to subsystem X?"
- "What depends on file Y?"
- "Show unused files in system Z"

**Risk/Complexity Queries:**
- "List cycles in subsystem A"
- "Show high fan-out nodes (>10)"
- "Find components with unstable boundaries"

**Documentation Queries:**
- "Show files missing headers"
- "List mismatched maturity levels"
- "Files without system assignment"

**Dependency Queries:**
- "Graph neighborhood of file X (depth 2)"
- "Show inbound dependencies for system Y"
- "Show rapid change clusters in last 3 scans"

**Coverage Queries:**
- "Which tests cover subsystem B?"
- "Which components have zero mapped tests?"

##### Control Commands (routed to Core)

- "Trigger rescan for /Gepetto/System/gateway"
- "Rebuild graph for snapshot X"
- "Run integrity check"
- "Create snapshot"
- "Compare snapshots"

**Communication:**
- Inbound: Requests from Worker Bees, Queens, Human Clients
- Outbound: For reads → direct to DB/Graph query adapters; For actions → to Core Control API

---

### 4. Inter-Layer Contracts

These 12 contracts ensure modularity remains real, not mythical.

#### 4.1 Core → Observation Contract
- Trigger signals
- Scan scope definition
- Schema version reference

#### 4.2 Observation → Database Contract
- Unified File Record Schema:
  ```
  (file_id, file_path, system, language, dependencies, 
   components, interfaces, metadata)
  ```

**Header Independence & Structural Ground Truth**

Epoptis treats headers, comments, and documentation as *hints*, not ground truth. All structural identity must be anchored in deterministic sources:

- Filesystem location
- Stable internal IDs
- Repository history
- Inferred relationships and dependencies

Human-written metadata may reinforce structure, but never define it. If the system changes but headers remain outdated, Epoptis always trusts the **real structure**, not the human description.

#### 4.3 Core → Database Contract
- Validated writes only
- Versioned snapshots
- No direct read bypass

#### 4.4 Graph Builder → Database Contract
- Read-only access
- Bulk-fetch optimized
- Cached or on-demand

#### 4.5 Graph Builder → Core Contract
- Graph summary
- Graph statistics
- Graph snapshots

#### 4.6 Interface → Core Contract
- High-level commands:
  - `get_system_overview()`
  - `get_file_info(id)`
  - `get_graph(type)`
  - `query_connections(source, depth)`

#### 4.7 Worker Bees → Interface Contract
- Low-level requests
- Schema-stable responses
- No database writes

#### 4.8 Queens → Interface Contract
- Condensed access
- Token-efficient summaries
- No raw graphs

#### 4.9 Core → Graph Builder Contract
- Graph type request
- Filter parameters
- Output format specification

#### 4.10 Database → Interface Contract
- Read-only queries
- Aggregations
- File lookups

#### 4.11 Database → Core Contract
- Version tracking
- Structural consistency signals

#### 4.12 Error/Alert Contract
- Unified error signals
- Layer-neutral format
- Audit path for future CORDIS integration

---

### 5. Communication Matrix

| From → To | Allowed? | Rationale |
|-----------|----------|-----------|
| Observation → DB | ✅ | Raw data storage, efficient, no Core in hot path |
| Graph Builder → DB | ✅ | Direct graph output storage |
| Interface → DB/Graph | ✅ (read-only) | Queries for system status, maps, views |
| Interface → Core | ✅ | Control commands, policy-sensitive actions |
| Core → Observation | ✅ | Scan jobs, profiles, scopes |
| Core → Graph Builder | ✅ | Build jobs, rebuild scopes |
| Core → DB | ✅ (rare) | Schema, migrations, snapshots |

---

### 6. Authority Distribution

| Layer | Responsible For | Decides |
|-------|-----------------|---------|
| **Core** | Rules, policies, scopes, schedules, approvals | "May we?", "Should we?", "When?" |
| **Observation** | "What is there?" | Nothing — only reports facts |
| **Database** | Persistence, versioning | Nothing semantic |
| **Graph Builder** | Structure, relationships | No policies — only model consistency |
| **Interface** | Protocol, auth, consumability | No business logic (except access restrictions) |

---

### 7. Structural Metrics (v1)

#### 7.1 Fan-in / Fan-out
- Inbound and outbound dependency counts per file
- Used to detect hot spots and risk clusters

#### 7.2 Cyclic Dependencies
- Cycle detection across file, component, subsystem levels

#### 7.3 Component Stability Index
```
stability = fan_in / (fan_in + fan_out)
```

#### 7.4 Dead Code Candidates
Files with:
- No inbound dependencies
- No assigned tests
- No external references
- Unchanged for N scans

#### 7.5 Structural Drift
Change in:
- Number of files
- Dependency edges
- Subsystem boundaries
- Maturity annotations

---

### 8. Snapshot Model

A snapshot is:
- A complete versioned capture of DB fact tables
- Plus graph representation
- Plus change metadata relative to the previous snapshot

**Epoptis must support:**
- Creating snapshots on demand
- Comparing snapshots (diff)
- Exporting snapshots
- Restoring snapshots (read-only)

---

### 9. File Lifecycle Pipeline

Every file passes through a defined processing pipeline:

```
┌─────────────────────────────────────────────────────────────────┐
│                    FILE LIFECYCLE PIPELINE                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  1. DISCOVERY                                                   │
│     └─► File detected by File System Scanner                    │
│         (path, type, basic metadata)                            │
│                           │                                     │
│                           ▼                                     │
│  2. PARSING                                                     │
│     ├─► Header Parser extracts structural metadata              │
│     ├─► Code Parser extracts functions, imports, classes        │
│     └─► Dependency Extractor builds raw edges                   │
│                           │                                     │
│                           ▼                                     │
│  3. FACT NORMALIZATION                                          │
│     ├─► Transform into unified record structure                 │
│     └─► Assign stable IDs                                       │
│                           │                                     │
│                           ▼                                     │
│  4. VALIDATION                                                  │
│     ├─► Core schema validation                                  │
│     └─► Missing fields marked as UNKNOWN                        │
│                           │                                     │
│                           ▼                                     │
│  5. PERSISTENCE                                                 │
│     ├─► Write facts to DB (atomic batch)                        │
│     └─► Create new snapshot if full scan                        │
│                           │                                     │
│                           ▼                                     │
│  6. GRAPH INTEGRATION                                           │
│     ├─► Graph Builder reads raw facts                           │
│     └─► Generates graph nodes/edges                             │
│                           │                                     │
│                           ▼                                     │
│  7. EXPOSURE                                                    │
│     └─► Facts and graphs exposed via Interface Layer            │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

This pipeline ensures deterministic, traceable processing from raw file to queryable knowledge.

---

### 10. Permissions & Visibility Model

| Consumer | Access Level | Constraints |
|----------|--------------|-------------|
| **Worker Bees** | Full schema-stable data access | No DB writes, read queries only |
| **Queens** | Condensed summaries via Worker Bee pre-processing | No raw graphs, no large-scale dumps |
| **Humans** | CLI/UI filtered access | Documentation exports only |
| **Internal Modules** | Layer-specific access per contract | As defined in Inter-Layer Contracts |

##### Typical Access Pattern (Phase 2 → Phase 3 Transition)

1. A **Queen** issues a high-level question about the system
2. A **Worker Bee** translates this into precise Epoptis queries (file, system, graph lookups)
3. **Epoptis** returns structured, machine-readable facts and relationships
4. The **Worker Bee** compresses these results into token-efficient insights
5. The **Queen** assembles the conceptual answer and may issue follow-up refinement tasks back to the Worker Bee

This pattern minimizes API cost, reduces token load, and ensures that raw structural data is processed locally while Queens remain high-level orchestrators.

---

### 11. Non-Functional Requirements (v1)

#### 10.1 Performance
- Full static scan: **<5 seconds** on Gepetto baseline environment
- Graph rebuild: **<2 seconds** for entire repo
- Incremental scans (file-level deltas): **<500ms**

#### 10.2 Determinism
- Scans and graph builds must be fully deterministic
- Same input → same output, across reboots, versions, and machines

#### 10.3 Offline Operation
- Epoptis v1 must operate fully offline
- No network calls, no external APIs, no optional cloud dependencies

#### 10.4 Testability
- Unit tests for all submodules
- "ε-integration" tests: minimal integration tests verifying cross-module behavior
- Zero reliance on global state

#### 10.5 Lightweight Footprint
- Memory usage: **<150MB**
- No background threads beyond the scheduler
- No runtime hooks into Gepetto OS subsystems

#### 10.6 Robustness
- Must not crash on malformed files, partially written files, or unparseable code
- Must gracefully skip unsupported languages

---

### 12. Failure & Degradation Model

Epoptis v1 must tolerate partial visibility and structural uncertainty without collapsing:

- **Missing or unreadable files** must not break a scan
- **Corrupt or invalid headers** must be recorded as `unknown`, not silently discarded
- **Facts outside the current schema** must be captured in an `unstructured` field rather than lost
- **Graph reconstruction** must operate in degraded mode when relationships are incomplete
- **Snapshots** must explicitly mark *coverage*, *completeness*, and *unknown segments*
- **No probabilistic inference** — the system must never guess intent or fill gaps using heuristics

> **Epoptis reports reality as it is, not as the system wishes it were.**

---

### 13. Out of Scope (v1)

**Explicitly out of scope for Epoptis v1:**

1. **Runtime behavior observation** — No logging, profiling, runtime traces, or metrics
2. **Graph-based mutation, refactoring or repair** — No suggestions, no automated changes, no self-healing
3. **Evolutionary intelligence** — No predictive modeling, no architecture forecasting
4. **M2 or CORDIS integration** — No cross-domain knowledge routing
5. **E³ sandbox integration** — No runtime experiments, no mutation or impact tests
6. **Distributed operation** — No cluster mode, no multi-machine consistency
7. **Security enforcement** — Epoptis does not make access-control decisions; it only exposes information already accessible within Gepetto OS
8. **Embedded LLM reasoning** — No AI inference inside the Epoptis core; LLM interaction happens via Queens/Worker Bees through the Interface
9. **Multi-phase inference** — No interpretation of system intent or speculative analysis

> **v1 is a deterministic observer, not an actor and not an analyst.**

---

### 14. Boundary Clarification: Epoptis vs M2

Understanding the separation between Epoptis and M2 is critical for future architecture:

| Aspect | Epoptis | M2 (Mesítēs Membrane) |
|--------|---------|----------------------|
| **Purpose** | Generates structural truth | Regulates knowledge flow |
| **Action** | Observes and records | Routes and filters |
| **Knowledge** | Internal system facts | Cross-domain policies |
| **Modification** | Never modifies anything | Never modifies Epoptis data |
| **Trust** | Reports facts without judgment | Applies trust rules |
| **Integration** | Standalone in v1/v2 | Interacts with Epoptis starting v3 |

**Key boundaries:**
- Epoptis does NOT route knowledge
- Epoptis does NOT apply trust rules
- M2 never modifies Epoptis data
- Their interaction begins in v3 only

---

### 15. Boot Order & Launcher Integration

Epoptis must boot before any system that depends on structural awareness:

```
┌─────────────────────────────────────────────────────────────────┐
│                    GEPETTO BOOT SEQUENCE                        │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  1. Gepetto Launcher starts                                     │
│                    │                                            │
│                    ▼                                            │
│  2. Environment config loaded                                   │
│                    │                                            │
│                    ▼                                            │
│  3. EPOPTIS STARTS (before Gateway/Workers)                     │
│     ├─► Load previous snapshot (if exists)                      │
│     ├─► Run initial full scan                                   │
│     └─► DB + Graph ready                                        │
│                    │                                            │
│                    ▼                                            │
│  4. Gateway starts                                              │
│                    │                                            │
│                    ▼                                            │
│  5. Worker Bees start                                           │
│                    │                                            │
│                    ▼                                            │
│  6. Queens connect (external)                                   │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

This sequence ensures that all consumers have access to structural truth from the moment they initialize.

---

### 16. Work Packages (Epoptis v1)

| ID | Package | Description |
|----|---------|-------------|
| WP-E1 | Epoptis Core v1 | Minimal governance: job registry, scan-scope registry, snapshot management |
| WP-E2 | Observation v1 | Repo scanner, header parser, AST parser, dependency extractor, test mapper |
| WP-E3 | Epoptis DB v1 | Schema for files, components, systems, relations, snapshots |
| WP-E4 | Graph Builder v1 | Relationship graph with defined ontology + Structurizr/Mermaid export |
| WP-E5 | Interface v1 | Query API (structural, risk, dependency, coverage queries) + control endpoints |

---

### 17. Evolution Roadmap

#### v2 — Epoptis Diagnostic Engine
- Runtime monitoring
- Incremental scanning
- Multi-layer graphs
- Change detection & suggestions
- Worker Bee prompt synthesis
- Dead-file detection
- System smell recognition

#### v3 — Epoptis Autonomous Intelligence
- Predictive architecture modeling
- Fully automated refactoring suggestions
- Coordination with M2 (knowledge routing)
- Coordination with E³ (experimental mutation testing)
- Self-healing mode
- Autonomous subsystem tests

---

## Appendix A: Quick Reference

### The Epoptis Mandate

> Epoptis must be an autonomous, deterministic, side-effect-free observer that maintains internal structural truth, continuously validates the system, documents itself modularly, preserves temporal evolution, and provides explainable, domain-pure, machine-readable insights to CORDIS, MK, Worker Bees, Queens, and E³ — all while remaining stable, resilient, backward-compatible, and independent of human documentation.

### The Three Questions

| System | Question |
|--------|----------|
| Epoptis | "What am I?" |
| CORDIS | "What is the world?" |
| E³ | "What happens when I act?" |

### The Observer's Nature

> Epoptis is the X-ray machine, not the doctor.  
> It is the watcher — never the actor.  
> It is the memory of structural time.  
> It is the anchor through change.  
> It is the spine of conscious architecture.

---

## Appendix B: Scope Comparison

| Scope | Goal | Must Have | Must Not Have | Optional |
|-------|------|-----------|---------------|----------|
| **Epoptis v1** | Static system self-view | Scan, Parse, Extract, Graph, Query | No runtime data, no M2 | LLM-assisted analysis |
| **Epoptis v2** | Extended observation & health | Event stream, runtime metrics | No autonomy | Anomaly detection |
| **Epoptis v3+** | Preparation for autonomy | Self-reflection loop | No self-modification | System ratings, evolution hints |