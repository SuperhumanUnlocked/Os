# Architecture Tooling

## Structurizr CLI

**Version:** 2025.05.28  
**Java Version:** 17.0.16  
**Download:** https://github.com/structurizr/cli/releases

### Installation

```bash
# Extract to tools/structurizr-cli/
# Verify version:
D:\ai\tools\structurizr-cli\structurizr.bat version
```

### Usage

**Validate DSL:**
```bash
structurizr.bat validate -workspace planned.dsl
```

**Export to Mermaid + PlantUML:**
```bash
structurizr.bat export -workspace planned.dsl -format mermaid -output out
structurizr.bat export -workspace planned.dsl -format plantuml -output out
```

### Version Lock Rationale

Structurizr DSL syntax can change between versions. This project uses **2025.05.28** to ensure consistency. If upgrading:

1. Test on a branch first
2. Update this document
3. Regenerate all diagrams
4. Verify no syntax errors

---

## VS Code Extensions

For local Mermaid rendering in README.md:

- **Markdown Preview Mermaid Support** (`bierner.markdown-mermaid`)
  - View diagrams directly in VS Code preview (Ctrl+Shift+V)

---

## Diagram Regeneration Workflow

1. Edit `planned.dsl`
2. Run validation: `structurizr.bat validate -workspace planned.dsl`
3. Export diagrams: `structurizr.bat export -workspace planned.dsl -format mermaid -output out`
4. Verify README.md still renders correctly
5. Commit changes

---

**Last Updated:** 2025-10-24
