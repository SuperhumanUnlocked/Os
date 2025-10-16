# E³ Self-Improvement Cycle

> How E³ observes and optimizes workflows

```mermaid
sequenceDiagram
    title E³ Self-Improvement Cycle

    participant e3
    participant failure_memory
    participant mirko
    participant qmi_scoring
    participant tool_generation
    participant workflow_optimizer

    mirko->>+e3: Execute workflow (e.g., code review)
    e3->>+qmi_scoring: Observe and measure
    qmi_scoring->>+failure_memory: Calculate Quality/Maintainability/Impact
    failure_memory->>+workflow_optimizer: Check for similar past failures
    Note over workflow_optimizer: If pattern found → adjust
    workflow_optimizer->>+mirko: Propose improvement
    Note over mirko: Measurable gain required
    mirko->>+e3: Approve or reject
    e3->>+tool_generation: Apply and persist pattern
    Note over tool_generation: If reusable → generate tool
```