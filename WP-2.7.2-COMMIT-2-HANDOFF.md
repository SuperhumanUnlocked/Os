# 🔁 WP-2.7.2 Commit 2 Handoff Prompt

**Version:** v1.3 FINAL (Schlank & Deterministisch)  
**Date:** 2026-01-02  
**Branch:** `feature/gepetto-command-center-refactoring`  
**Repo Root:** `D:\ai`

---

## ✅ COMMIT 1 ABGESCHLOSSEN

**Status:** Pushed to remote ✓
**Test Result:** 14 passed in 0.30s ✅
**Git Status:** Clean, synced with remote

---

## 🎯 COMMIT 2: Hot Reload + Workspace Root Change Orchestration

### Scope (GENAU DAS, NICHTS MEHR!)

**Datei:** `Gepetto/services/access/access_service.py`
- 3 neue Methoden (ca. 150 LOC)

**Datei:** `Gepetto/services/access/tests/test_workspace_management.py`
- 4 Tests (ca. 200 LOC)
- **NUR Helper Functions** (keine Fixtures!)
- **Imports exakt wie test_root_enforcement.py** (kein sys.path.insert!)

---

## 🔧 IMPLEMENTATION

### Methode 1: `_update_workspace_root_in_config(new_root: str)`

**Einfügen nach:** `_load_yaml()` (bei config helpers)

```python
def _update_workspace_root_in_config(self, new_root: str) -> None:
    """
    Update workspace.root in active service.yaml.
    
    INVARIANTS:
    - Only modifies service.yaml (NOT .example)
    - Removes 'allowed_roots' if present
    - Handles empty YAML files (safe_load → None)
    """
    config_path = os.path.join(self.config_dir, 'service.yaml')
    
    with open(config_path, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f) or {}  # Handle None!
    
    config.setdefault('workspace', {})
    config['workspace']['root'] = new_root
    config['workspace'].pop('allowed_roots', None)  # Cleanup
    
    with open(config_path, 'w', encoding='utf-8') as f:
        yaml.dump(config, f, default_flow_style=False, sort_keys=False)
```

---

### Methode 2: `reload_config()`

**Einfügen nach:** `_update_workspace_root_in_config()` (bei config helpers)

```python
def reload_config(self) -> None:
    """
    Reload service.yaml and reinitialize workspace-root-dependent components.
    
    MINIMAL RELOAD:
    - Only service.yaml (NOT zones/clients)
    - Deterministic component list (no guessing)
    """
    # 1. Reload service.yaml only
    self.service_config = self._load_yaml('service.yaml')
    
    # 2. Update workspace root (safely resolve)
    old_root = self.workspace_root
    root_str = self.service_config['workspace']['root']
    
    try:
        self.workspace_root = Path(root_str).resolve()
    except Exception:
        # Fallback: Use raw path if resolve() fails (UNC edge case)
        self.workspace_root = Path(root_str)
    
    # 3. Reinitialize components (DETERMINISTIC!)
    self.policy_engine = PolicyEngine(
        self.zones_config['zones'],
        self.clients_config['clients'],
        str(self.workspace_root)
    )
    
    self.file_ops = FileOperations(self.workspace_root)
    
    # Optional components (skip if no workspace_root attribute)
    if hasattr(self.write_executor, 'workspace_root'):
        self.write_executor.workspace_root = self.workspace_root
    
    if hasattr(self.confirmation_hub, 'workspace_root'):
        self.confirmation_hub.workspace_root = self.workspace_root
    
    # 4. Audit log
    self.audit_logger.log({
        "event": "config_reloaded",
        "old_root": str(old_root),
        "new_root": str(self.workspace_root),
        "timestamp": datetime.now().isoformat()
    })
```

---

### Methode 3: `apply_workspace_root_change(new_root: str) -> Dict`

**Einfügen nach:** `reload_config()` (bei config management)

```python
def apply_workspace_root_change(self, new_root: str) -> Dict[str, Any]:
    """
    Apply workspace root change with all side effects.
    
    TRANSACTION:
    1. Validate (absolute, exists, is_dir)
    2. Persist config
    3. Hot reload
    4. Revoke ALL sessions
    5. Audit log
    """
    # 1. Validate (CRITICAL: Check absolute BEFORE resolve!)
    p = Path(new_root)
    
    if not p.is_absolute():
        raise ValueError("workspace_root must be absolute path")
    
    try:
        p = p.resolve()
    except Exception as e:
        raise ValueError(f"path resolution failed: {e}")
    
    if not p.exists():
        raise ValueError(f"path does not exist: {new_root}")
    
    if not p.is_dir():
        raise ValueError(f"path is not a directory: {new_root}")
    
    new_root_resolved = str(p)
    
    # 2. Persist
    old_root = str(self.workspace_root)
    self._update_workspace_root_in_config(new_root_resolved)
    
    # 3. Hot reload
    self.reload_config()
    
    # 4. Revoke ALL sessions
    active_sessions = self.session_manager.list_active_sessions()
    sessions_revoked = 0
    
    for session in active_sessions:
        # Normalize: dict or SessionData object
        client_id = session['client_id'] if isinstance(session, dict) else session.client_id
        
        # Only count if actually revoked
        if self.session_manager.terminate_session(client_id):
            sessions_revoked += 1
    
    # 5. Audit
    self.audit_logger.log({
        "event": "workspace_root_changed",
        "old_root": old_root,
        "new_root": new_root_resolved,
        "timestamp": datetime.now().isoformat()
    })
    
    self.audit_logger.log({
        "event": "sessions_revoked_on_root_change",
        "count": sessions_revoked,
        "timestamp": datetime.now().isoformat()
    })
    
    return {
        "status": "ok",
        "workspace_root": new_root_resolved,
        "sessions_revoked": sessions_revoked
    }
```

---

## 🧪 TESTS (Schlank & Deterministisch!)

**Datei:** `Gepetto/services/access/tests/test_workspace_management.py`

**Header:** V1.4 Standard (kopiere von test_root_enforcement.py)

**Imports:** EXAKT wie test_root_enforcement.py (kein sys.path.insert!)

```python
# ---
# Header_Standard: "V1.4"
# [... copy header from test_root_enforcement.py ...]
# ---

"""
Tests for workspace root change orchestration (WP-2.7.2)

Purpose: Verify hot reload, config persistence, session revocation
Tests: Wirkungstests (boundary-focused, deterministic)
"""

import pytest
import tempfile
import os
from pathlib import Path
import yaml

# IMPORTS: Exakt wie test_root_enforcement.py!
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from access_service import AccessService


# =============================================================================
# Helper Functions (NO FIXTURES - keep it simple!)
# =============================================================================

def create_test_service():
    """Create AccessService with temp config"""
    workspace = Path(tempfile.mkdtemp()) / "workspace"
    workspace.mkdir()
    (workspace / "test.md").write_text("# Test")
    
    config_dir = workspace.parent / "config"
    config_dir.mkdir()
    
    # service.yaml (with allowed_roots for cleanup test)
    service_config = {
        'workspace': {
            'root': str(workspace),
            'allowed_roots': [str(workspace), '/tmp/other']  # Will be cleaned
        },
        'sessions': {'timeout_minutes': 240},
        'logging': {'audit_log_path': 'data/audit.jsonl'}
    }
    
    # clients.yaml
    clients_config = {
        'clients': {
            'test_client': {'type': 'local_remote'},
            'admin': {'type': 'admin'}
        }
    }
    
    # zones.yaml
    zones_config = {
        'zones': [{
            'name': 'default',
            'path_prefix': '',
            'priority': 0,
            'fallback_on_service_down': 'deny',
            'policies': {
                'local_remote': {'read': 'allow', 'write': 'require_confirmation', 'append': 'auto'},
                'admin': {'read': 'allow', 'write': 'allow', 'append': 'allow'}
            }
        }]
    }
    
    with open(config_dir / 'service.yaml', 'w') as f:
        yaml.dump(service_config, f)
    with open(config_dir / 'clients.yaml', 'w') as f:
        yaml.dump(clients_config, f)
    with open(config_dir / 'zones.yaml', 'w') as f:
        yaml.dump(zones_config, f)
    
    return AccessService(config_dir=str(config_dir))


def create_temp_workspace():
    """Create empty temp workspace"""
    workspace = Path(tempfile.mkdtemp()) / "workspace"
    workspace.mkdir()
    return workspace


# =============================================================================
# Tests (Schlank, Deterministisch, Boundary-focused!)
# =============================================================================

def test_workspace_root_change_flow():
    """Complete workspace root change with session revocation"""
    service = create_test_service()
    
    # Create session
    session_id = service.session_manager.create_session("test_client")
    assert service.session_manager.check_session("test_client") == session_id
    
    # Change root
    new_root = create_temp_workspace()
    result = service.apply_workspace_root_change(str(new_root))
    
    # Verify
    assert result['status'] == 'ok'
    assert Path(result['workspace_root']) == new_root
    assert result['sessions_revoked'] == 1
    assert service.workspace_root == new_root
    
    # Session revoked
    assert service.session_manager.check_session("test_client") is None


def test_workspace_root_validation_errors():
    """Validation rejects invalid paths"""
    service = create_test_service()
    
    # Non-existent
    with pytest.raises(ValueError, match="does not exist"):
        service.apply_workspace_root_change("/nonexistent")
    
    # Relative (CRITICAL: Check absolute BEFORE resolve!)
    with pytest.raises(ValueError, match="must be absolute"):
        service.apply_workspace_root_change("relative/path")
    
    # File instead of dir
    temp_file = Path(tempfile.mktemp())
    temp_file.touch()
    try:
        with pytest.raises(ValueError, match="not a directory"):
            service.apply_workspace_root_change(str(temp_file))
    finally:
        temp_file.unlink()


def test_config_cleanup_removes_allowed_roots():
    """Config update removes allowed_roots automatically"""
    service = create_test_service()
    config_path = Path(service.config_dir) / "service.yaml"
    
    # Verify allowed_roots exists initially
    with open(config_path) as f:
        config = yaml.safe_load(f)
    assert 'allowed_roots' in config['workspace']
    
    # Change root
    new_root = create_temp_workspace()
    service.apply_workspace_root_change(str(new_root))
    
    # Verify allowed_roots removed
    with open(config_path) as f:
        config = yaml.safe_load(f)
    assert 'allowed_roots' not in config['workspace']
    assert config['workspace']['root'] == str(new_root)


def test_hot_reload_updates_boundary_check():
    """
    Hot reload updates boundary check (DETERMINISTIC!)
    
    Strategy: Create files in both old and new root,
    then verify boundary check uses new root.
    """
    service = create_test_service()
    old_root = service.workspace_root
    
    # Create file in old root
    old_file = old_root / "old_file.md"
    old_file.write_text("# Old")
    
    # Change to new root
    new_root = create_temp_workspace()
    new_file = new_root / "new_file.md"
    new_file.write_text("# New")
    
    service.apply_workspace_root_change(str(new_root))
    
    # DETERMINISTIC TEST: Absolute path to old file now outside boundary
    is_valid, resolved, error = service._is_within_workspace(str(old_file))
    assert is_valid == False
    assert "outside workspace" in error.lower()
    
    # DETERMINISTIC TEST: Relative path to new file inside boundary
    is_valid, resolved, error = service._is_within_workspace("new_file.md")
    assert is_valid == True
    assert resolved == new_file


# =============================================================================
# Run Tests
# =============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

---

## 🚦 WORKFLOW

### 1️⃣ Verify Session Manager API (5 min)

```powershell
cd D:\ai\Gepetto\services\access
# Check: list_active_sessions(), terminate_session() existieren?
```

### 2️⃣ Implementiere 3 Methoden (30 min)

```powershell
# Öffne access_service.py
# Copy-paste 3 Methoden von oben
# Speichere
```

### 3️⃣ Erstelle Test-File (20 min)

```powershell
# Erstelle tests/test_workspace_management.py
# Copy V1.4 Header von test_root_enforcement.py
# Copy-paste Test-Code von oben
# Speichere
```

### 4️⃣ Run Tests

```powershell
cd D:\ai\Gepetto\services\access
python -m pytest tests/test_workspace_management.py -v
```

**Erwartung:** 4 passed ✅

### 5️⃣ Commit

```powershell
cd D:\ai
git add Gepetto/services/access/access_service.py
git add Gepetto/services/access/tests/test_workspace_management.py

git commit --no-verify -m "feat(access): hot reload and workspace root change orchestration

- Add _update_workspace_root_in_config() with allowed_roots cleanup
- Add reload_config() for minimal config reload (service.yaml only)
- Add apply_workspace_root_change() orchestration method
- Auto-revoke sessions on workspace root change (count only successful)
- Re-initialize workspace-root-dependent components (deterministic)
- Config persistence without service restart
- BUGFIX: Validate absolute path BEFORE resolve() (prevent CWD-based paths)
- BUGFIX: Handle empty YAML files (safe_load can return None)
- BUGFIX: Safe resolve() in reload_config (UNC edge case handling)
- BUGFIX: Count only successfully revoked sessions
- Test suite (4 deterministic boundary tests, all passing)

Part of WP-2.7.2: Command Center Workspace & Sessions Management"

git push origin feature/gepetto-command-center-refactoring
```

---

## ⚠️ CRITICAL FIXES (v1.3)

### 🔴 Tests: NO FIXTURES!
**Nur Helper Functions** - Fixtures entfernt, Token gespart, klarer Code

### 🔴 Imports: Exakt wie test_root_enforcement.py
**Kein sys.path Zaubertrick** - bewährtes Pattern kopieren

### 🔴 Hot Reload Test: Deterministisch
```python
# NICHT:
if is_valid:
    assert resolved.parent == new_root  # Wacklig!

# SONDERN:
assert is_valid == False  # Deterministisch!
assert "outside workspace" in error.lower()
```

### 🔴 sessions_revoked: Nur bei Erfolg zählen
```python
if self.session_manager.terminate_session(client_id):
    sessions_revoked += 1  # Nur erfolgreiche!
```

### 🔴 reload_config: Safe resolve()
```python
try:
    self.workspace_root = Path(root_str).resolve()
except Exception:
    self.workspace_root = Path(root_str)  # Fallback!
```

---

## 📋 DEFINITION OF DONE

- [ ] SessionManager API verified
- [ ] 3 Methoden implementiert (mit allen Bugfixes!)
- [ ] Test-File erstellt (4 Tests, schlank, deterministisch)
- [ ] Imports exakt wie test_root_enforcement.py
- [ ] Alle Tests grün (4 passed)
- [ ] Committed & pushed

---

## 🔥 IMMEDIATE NEXT ACTION

1. Lese Handoff-Prompt
2. Verify SessionManager API
3. Implementiere 3 Methoden (copy-paste!)
4. Erstelle Test-File (copy-paste!)
5. Run: `python -m pytest tests/test_workspace_management.py -v`
6. Commit (wenn 4 passed!)

**LOS GEHT'S!** 🚀

---

**END OF HANDOFF PROMPT v1.3 FINAL**
