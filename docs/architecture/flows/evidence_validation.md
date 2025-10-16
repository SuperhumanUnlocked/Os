# Evidence Gate Validation Process

> How artifacts are validated before integration

```mermaid
sequenceDiagram
    title Evidence Gate Validation Process

    participant evidence_gate
    participant ile_rki
    participant membrane
    participant private_graph
    participant worker_bees

    worker_bees->>+evidence_gate: Receive artifact
    evidence_gate->>+membrane: Check source trust level
    membrane->>+evidence_gate: Validate credentials
    Note over evidence_gate: Returns L1/L2/L3 rating
    evidence_gate->>+ile_rki: Quality filters (not content filters)
    Note over ile_rki: Evidence-based, traceable
    ile_rki->>+evidence_gate: Calculate RKI score
    evidence_gate->>+private_graph: Accept or reject
    Note over private_graph: Threshold-based decision
```