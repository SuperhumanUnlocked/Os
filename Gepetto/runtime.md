# Runtime Environment

## Python Environment
- **Python Version:** 3.14.3
- **Virtual Environment:** `Gepetto/venv/`
- **Package Manager:** pip

## Dependencies
See `requirements.txt` for pinned versions.

## Rebuild Recipe

### 1. Create Virtual Environment
```powershell
cd D:\Lab\Gepetto
python -m venv venv
```

### 2. Activate Virtual Environment

**PowerShell:**
```powershell
.\venv\Scripts\Activate.ps1
```

### 3. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Verify Installation
```powershell
python --version  # Should show Python 3.14.3
pip list
```

## System Requirements
- **OS:** Windows 10/11
- **PowerShell:** 7.4+ (pwsh.exe)
- **Python:** 3.14+
- **Ollama:** Latest (on Spark)

## Startup Sequence
1. User runs `Start_Gepetto_Workbench.ps1` (or Desktop shortcut)
2. Config Layer loads `config/runtime.json` + `runtime.local.json` + ENV
3. Access Service starts (`Gepetto.EC.file_service.adapters.http_adapter`)
4. Router starts (`Gepetto.EC.router.service`)
5. Caddy proxy starts (`EC/caddy/Caddyfile`)
6. Health checks, then browser opens

---

**Updated:** 2026-03-12  
**Python:** 3.14.3
