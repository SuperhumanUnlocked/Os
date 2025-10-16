# Gepetto Architecture Documentation

> **Single Source of Truth** for system architecture, generated from `architecture_manifest.yaml`

## 📁 Structure

```
docs/architecture/
├── architecture_manifest.yaml    # Master definition (edit this)
├── parse_architecture.py         # Parser (generates DSL + Mermaid)
├── workspace.dsl                 # Structurizr DSL (generated)
├── diagrams/                     # Rendered diagrams (auto-generated)
│   ├── SystemContext.png
│   ├── Containers.png
│   ├── CORDIS_Components.png
│   ├── E3_Components.png
│   └── flows/
│       ├── knowledge_discovery.png
│       ├── evidence_validation.png
│       ├── publishing_workflow.png
│       └── e3_improvement_cycle.png
└── flows/                        # Mermaid source (generated)
    ├── knowledge_discovery.md
    ├── evidence_validation.md
    ├── publishing_workflow.md
    └── e3_improvement_cycle.md
```

## 🔨 Usage

### Manual Generation

```bash
cd docs/architecture
python parse_architecture.py
```

This generates:
- `workspace.dsl` - Structurizr C4 model
- `flows/*.md` - Mermaid sequence diagrams

### Automatic Generation

GitHub Action runs on every push that modifies:
- `architecture_manifest.yaml`
- `parse_architecture.py`

It automatically:
1. Parses the manifest
2. Generates Structurizr DSL
3. Generates Mermaid flows
4. Renders all diagrams to PNG
5. Commits results back to repo

## 📊 Views

### System Context
Shows Gepetto's relationship with external actors (Mirko, External LLMs)

### Containers
Shows major subsystems:
- **CORDIS** - Epistemic Center (Heart)
- **E³** - Operative Center (Hand)
- **HUB** - Synchronization Layer (Nervous System)
- **Membrane** - Trust Shell (Immune System)
- **Gateway** - Access Control
- **Infra** - Hardware Foundation (Skeleton)

### Component Views
Deep dives into:
- **CORDIS Components**: Worker Bees, Queens, Evidence Gate, ILE/RKI, Graphs, Dialectics
- **E³ Components**: QMI Scoring, Failure Memory, Tool Generation, Workflow Optimizer

### Process Flows
Dynamic sequences showing:
- **Knowledge Discovery**: How artifacts enter and get validated
- **Evidence Validation**: 3-tier quality control process
- **Publishing Workflow**: Private → Hive knowledge sharing
- **E³ Improvement**: Self-optimization cycle

## 🎯 Philosophy

**Why this approach?**

1. **Single Source of Truth** - Edit only `architecture_manifest.yaml`
2. **Plan vs Reality** - Manifest shows "should be", code shows "is"
3. **Token Efficiency** - AI assistants read only relevant sections
4. **Automation** - Diagrams stay in sync with definitions
5. **Future-Proof** - Easy to extend, tools can build on manifest

## 🔍 For AI Assistants

When working on Gepetto:

**For CORDIS tasks:**
- Read `architecture_manifest.yaml` sections: `containers.cordis`, `components` (CORDIS parent)
- View: `diagrams/CORDIS_Components.png`
- Flow: `flows/knowledge_discovery.md`

**For E³ tasks:**
- Read `architecture_manifest.yaml` sections: `containers.e3`, `components` (E³ parent)
- View: `diagrams/E3_Components.png`
- Flow: `flows/e3_improvement_cycle.md`

**For system-wide understanding:**
- Read full `architecture_manifest.yaml` (~350 lines)
- View: `diagrams/SystemContext.png` + `diagrams/Containers.png`

**Token Budget:**
- Manifest only: ~8,000 tokens
- With generated DSL: ~15,000 tokens
- Full architecture + flows: ~25,000 tokens

**Never** load entire codebase for architecture questions.

## 📝 Editing Guide

### Adding a new container

```yaml
containers:
  - id: new_system
    name: New System
    role: Brief role description
    description: Detailed description
    tech: Technology stack
    status: Design/Development/Production
    components:
      - component_1
      - component_2
```

### Adding a new component

```yaml
components:
  - id: component_1
    parent: new_system
    name: Component Name
    description: What it does
    tech: Optional technology
    status: Design/Development/Production
```

### Adding a relationship

```yaml
relations:
  - from: source_id
    to: target_id
    description: What flows between them
    bidirectional: false  # optional
```

### Adding a process flow

```yaml
flows:
  - id: flow_name
    title: Human-Readable Title
    description: Brief explanation
    steps:
      - actor: who_starts
        action: What they do
        target: who_receives
        note: Optional clarification
```

## 🚀 Next Steps

After editing `architecture_manifest.yaml`:

1. **Local test:**
   ```bash
   python parse_architecture.py
   ```

2. **Commit:**
   ```bash
   git add architecture_manifest.yaml
   git commit -m "📐 Update architecture: [what changed]"
   git push
   ```

3. **GitHub Action** runs automatically and commits diagrams

4. **Review** generated diagrams in `diagrams/`

## 📚 Resources

- **Structurizr DSL**: https://docs.structurizr.com/dsl
- **C4 Model**: https://c4model.com
- **Mermaid**: https://mermaid.js.org/intro/syntax-reference.html

---

**Version:** 0.1  
**Last Updated:** 2025-10-16  
**Maintainer:** Mirko + Architecture Bot
