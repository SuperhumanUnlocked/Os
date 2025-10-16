# Knowledge Discovery and Integration

> How external knowledge enters CORDIS and gets validated

```mermaid
sequenceDiagram
    title Knowledge Discovery and Integration

    participant dialectics
    participant evidence_gate
    participant hub
    participant ile_rki
    participant mirko
    participant private_graph
    participant worker_bees

    mirko->>+hub: Submits artifact (paper, article, code)
    hub->>+worker_bees: Routes to Worker Bee
    worker_bees->>+evidence_gate: Initial processing
    evidence_gate->>+ile_rki: 3-tier validation
    Note over ile_rki: L1=Unvetted, L2=Community, L3=Authoritative
    ile_rki->>+private_graph: 6-layer RKI scoring
    Note over private_graph: Coherence, Depth, Emergence, Dialectics, Resonance, Transparency
    private_graph->>+dialectics: Store as encrypted node
    dialectics->>+private_graph: Search for antithesis
    Note over private_graph: If found → synthesis, else → productive tension
```