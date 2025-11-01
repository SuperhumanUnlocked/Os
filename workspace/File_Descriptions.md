# File Descriptions

Quick reference for all project files.

**For system architecture:** See `Architecture.md`

---

## Gepetto/ (Production)

| File | Version | Purpose | Status |
|------|---------|---------|--------|
| start_gepetto_launcher.bat | v2.5.0 | Entry Point, activates venv, calls Gateway | ✅ Production |
| start.ps1 | v1.6.3 | Full system start, Ollama check, logging | ✅ Production |
| start_system.ps1 | v1.2.0 | Debug menu, manual controls | ✅ Production |
| System/gateway/security_gateway.py | v1.6.0 | Interactive Gateway, Trust Levels, user prompts | ✅ Production |
| System/gateway/trust_policy.json | - | Trust Level config (1-5) | ✅ Config |
| System/gateway/security_config.json | - | Gateway config (minimal) | ✅ Config |
| venv/Scripts/activate.bat | - | Python venv activation (CMD) | ✅ Exempt |
| venv/Scripts/Activate.ps1 | - | Python venv activation (PS) | ✅ Exempt |
| .gitignore | - | Git exclusions | ✅ Config |
| requirements.lock | - | pip freeze output | ✅ Config |
| runtime.md | - | Python versions, rebuild docs | ✅ Docs |

---

## workspace/ (Coordination)

| File | Purpose |
|------|---------|
| Status.md | Current focus, open tasks |
| LOG.md | Completed projects history |
| Architecture.md | System overview, flows, diagrams |
| File_Descriptions.md | This file - inventory |
| Template_Header_1.3.md | File header standard (V1.3) |
| readme.md | Workspace guide |

---

## CORDIS/ (Lab)

| File | Purpose | Status |
|------|---------|--------|
| Phase 1 files | Evidence Gate foundation | ✅ Complete |
| Phase 2/3 | Awaiting continuation | ⏳ Pending |

---

## docs/ (Documentation)

| Directory | Purpose |
|-----------|---------||
| docs/architecture/ | Auto-generated C4/Mermaid diagrams from V1.3 headers |
| docs/Archive/ | Legacy documentation (V1.2.2 templates) |
| docs/Modules/ | Module-specific documentation |

---

## tools/ (DevOps)

| File | Purpose |
|------|---------||
| build_structurizr_map.py | Generate C4/Mermaid from V1.3 headers (Gepetto only) |
| drift_compare.py | Detect SOLL/IST drift |
| observed_from_headers.py | Extract IST architecture from headers |
| structurizr-cli/ | Diagram generator |
| gdrive_prep.ps1 | Google Drive helper |
| gepetto_audit.ps1 | Audit script |

---

## tests/

| File | Purpose |
|------|---------|
| test_ollama.py | Ollama integration test |

---

## Root Files

| File | Purpose |
|------|---------|
| .gitattributes | Git config |
| .gitignore | Git exclusions (models/, Z_Archiv/, etc.) |
| .project_root | Python bootstrap marker |
| gepetto_env.py | Python environment bootstrap |

---

**Last Updated:** 2025-11-01  
**For details:** See Architecture.md
