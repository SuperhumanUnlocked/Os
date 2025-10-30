# Runtime Environment

## Python Environment
- **Python Version:** 3.13.7
- **Virtual Environment:** `Gepetto/venv/`
- **Package Manager:** pip 24.3.1

## Dependencies
See `requirements.lock` for exact pinned versions (generated via `pip freeze`).

The system currently has **zero external Python dependencies** - all components use only Python standard library.

### Security Gateway
- **File:** `system/gateway/security_gateway.py`
- **Dependencies:** None (stdlib only)
- **Purpose:** Security monitoring and access control

## Rebuild Recipe

### 1. Create Virtual Environment
```bash
cd D:/ai/Gepetto
python -m venv venv
```

### 2. Activate Virtual Environment

**Windows CMD:**
```batch
venv\Scripts\activate.bat
```

**PowerShell:**
```powershell
venv\Scripts\Activate.ps1
```

### 3. Install Dependencies
```bash
# Currently no external dependencies needed
# If requirements.txt exists in the future:
pip install -r requirements.txt
```

### 4. Verify Installation
```bash
python --version  # Should show Python 3.13.7
pip list          # Should match requirements.lock
```

## System Requirements
- **OS:** Windows 10/11
- **PowerShell:** 7.4+ (pwsh.exe)
- **Python:** 3.13.7+
- **Ollama:** Latest (external service)

## Startup Sequence
1. User runs `start_gepetto_launcher.bat`
2. Venv activated via `venv/Scripts/activate.bat`
3. Security Gateway starts in background
4. Main system starts via `start.ps1` (PowerShell 7.4+)

---

**Generated:** 2025-10-30  
**Python:** 3.13.7  
**Pip:** 24.3.1
