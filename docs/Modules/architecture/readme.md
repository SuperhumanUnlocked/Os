# GepettoOS Architecture

Auto-generated from Structurizr DSL (`planned.dsl`).

## System Context

```mermaid
graph LR
  linkStyle default fill:#ffffff

  subgraph diagram ["GepettoOS — System Context"]
    style diagram fill:#ffffff,stroke:#ffffff

    1["<div style='font-weight: bold'>User</div><div style='font-size: 70%; margin-top: 0px'>[Person]</div><div style='font-size: 80%; margin-top:10px'>Human operator</div>"]
    style 1 fill:#08427b,stroke:#052e56,color:#ffffff
    2["<div style='font-weight: bold'>GepettoOS</div><div style='font-size: 70%; margin-top: 0px'>[Software System]</div><div style='font-size: 80%; margin-top:10px'>Hybrid intelligence platform</div>"]
    style 2 fill:#1168bd,stroke:#0b4884,color:#ffffff

    1-. "<div>Issues requests / starts<br />workflows</div><div style='font-size: 70%'></div>" .->2
  end
```

## Container View

```mermaid
graph LR
  linkStyle default fill:#ffffff

  subgraph diagram ["GepettoOS — Containers"]
    style diagram fill:#ffffff,stroke:#ffffff

    1["<div style='font-weight: bold'>User</div><div style='font-size: 70%; margin-top: 0px'>[Person]</div><div style='font-size: 80%; margin-top:10px'>Human operator</div>"]
    style 1 fill:#08427b,stroke:#052e56,color:#ffffff

    subgraph 2 ["GepettoOS"]
      style 2 fill:#ffffff,stroke:#0b4884,color:#0b4884

      3["<div style='font-weight: bold'>Security Gateway</div><div style='font-size: 70%; margin-top: 0px'>[Container: Python]</div><div style='font-size: 80%; margin-top:10px'>Validates and mediates all<br />inter-agent comms</div>"]
      style 3 fill:#438dd5,stroke:#2e6295,color:#ffffff
      4["<div style='font-weight: bold'>Epoptis</div><div style='font-size: 70%; margin-top: 0px'>[Container: Python]</div><div style='font-size: 80%; margin-top:10px'>Observation layer (signals +<br />events; no decisions)</div>"]
      style 4 fill:#438dd5,stroke:#2e6295,color:#ffffff
      5["<div style='font-weight: bold'>Melissokomos</div><div style='font-size: 70%; margin-top: 0px'>[Container: YAML policies + Python]</div><div style='font-size: 80%; margin-top:10px'>Decision fabric (what should<br />happen and why)</div>"]
      style 5 fill:#438dd5,stroke:#2e6295,color:#ffffff
      6["<div style='font-weight: bold'>E3</div><div style='font-size: 70%; margin-top: 0px'>[Container: Python]</div><div style='font-size: 80%; margin-top:10px'>Executor/optimizer (how to do<br />it best; QMI & learning)</div>"]
      style 6 fill:#438dd5,stroke:#2e6295,color:#ffffff
      7["<div style='font-weight: bold'>CORDIS</div><div style='font-size: 70%; margin-top: 0px'>[Container: DuckDB/Graph store]</div><div style='font-size: 80%; margin-top:10px'>Epistemic truth store<br />(validated knowledge graph)</div>"]
      style 7 fill:#438dd5,stroke:#2e6295,color:#ffffff
    end

    3-. "<div>Emits signals/events<br />(observed)</div><div style='font-size: 70%'></div>" .->4
    4-. "<div>Provides telemetry window</div><div style='font-size: 70%'></div>" .->5
    5-. "<div>Issues decisions<br />(DECISION.v1)</div><div style='font-size: 70%'></div>" .->6
    6-. "<div>Writes execution outcomes<br />(observed)</div><div style='font-size: 70%'></div>" .->4
    6-. "<div>Submits learnings via<br />Adaptive Membrane</div><div style='font-size: 70%'></div>" .->7
    7-. "<div>Returns validated guidance<br />via Membrane</div><div style='font-size: 70%'></div>" .->6
    1-. "<div>Issues requests / starts<br />workflows</div><div style='font-size: 70%'></div>" .->3
  end
```

## Source Files

- **DSL Source:** `planned.dsl`
- **Generated Outputs:** `out/`
- **Last Updated:** 2025-10-24

## Architecture Layers

| Component        | Type      | Purpose                                      |
|------------------|-----------|----------------------------------------------|
| Security Gateway | Container | Validates and mediates inter-agent comms     |
| Epoptis          | Container | Observation layer (signals + events)         |
| Melissokomos     | Container | Decision fabric (policies + reasoning)       |
| E³               | Container | Executor/optimizer (QMI & learning)          |
| CORDIS           | Container | Epistemic truth store (validated knowledge)  |
