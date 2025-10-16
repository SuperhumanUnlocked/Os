# Private → Hive Publishing

> How knowledge moves from private to shared space

```mermaid
sequenceDiagram
    title Private → Hive Publishing

    participant external_ai
    participant hive_graph
    participant membrane
    participant mirko
    participant private_graph
    participant queens

    mirko->>+private_graph: Select nodes for publishing
    private_graph->>+membrane: Verify RKI score threshold
    membrane->>+private_graph: Enforce publishing policy
    Note over private_graph: Minimum RKI, no sensitive data
    private_graph->>+hive_graph: Clone node to Hive
    hive_graph->>+queens: Make available to Queens
    queens->>+external_ai: Cache knowledge for 10x cost reduction
```