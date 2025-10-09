from __future__ import annotations
import os
import json
import subprocess
from pathlib import Path
from typing import List, Dict, Optional

CONFIG_DIR = Path(__file__).resolve().parent / "config"
PREFS_FILE = CONFIG_DIR / "model_prefs.json"

def _ollama_installed_models() -> List[str]:
    try:
        # capture_output=True ab Python 3.7+, text=True liefert str
        out = subprocess.run(
            ["ollama", "list"],
            check=True,
            capture_output=True,
            text=True
        ).stdout.strip()
    except Exception:
        return []
    models = []
    for line in out.splitlines():
        line = line.strip()
        if not line or line.lower().startswith("name"):
            continue
        # Format: NAME  ID  SIZE  MODIFIED
        # Wir nehmen die erste Spalte
        parts = line.split()
        if parts:
            models.append(parts[0])
    return models

def _load_prefs() -> Dict[str, Dict[str, List[str]]]:
    if PREFS_FILE.exists():
        try:
            return json.loads(PREFS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def _parse_cli_overrides(argv: List[str]) -> Dict[str, str]:
    """
    Erlaubt: --model answerer=qwen2.5:7b-instruct,planner=llama3.2-vision:11b
    Gibt dict wie {"answerer":"qwen2.5:7b-instruct","planner":"llama3.2-vision:11b"} zurück.
    """
    overrides: Dict[str, str] = {}
    for i, tok in enumerate(argv):
        if tok == "--model" and i + 1 < len(argv):
            val = argv[i + 1]
            pairs = [p.strip() for p in val.split(",") if p.strip()]
            for pair in pairs:
                if "=" in pair:
                    role, model = pair.split("=", 1)
                    overrides[role.strip()] = model.strip()
    return overrides

def pick_model(role: str, default_prefer: Optional[List[str]] = None) -> str:
    """
    Pickt ein Modell für eine gegebene Rolle anhand der Priorität:
      1) CLI: --model role=model
      2) ENV: RAG_THEATER_MODEL_<ROLE> (z.B. RAG_THEATER_MODEL_ANSWERER)
      3) config/model_prefs.json → ["prefer"]
      4) default_prefer (Code-Fallback)
    Danach Validierung: existiert das Modell laut `ollama list`?
    Wenn nicht vorhanden, nimm das erste vorhandene aus der Liste.
    Wenn gar nichts vorhanden, letzter Rückfall: "qwen2.5:7b-instruct".
    """
    role_key = role.lower().strip()
    # 1) CLI
    cli = _parse_cli_overrides(os.getenv("PYTHONARGV", "").split())  # optionaler Hack, meist leer
    # Besser: direkt aus sys.argv holen
    try:
        import sys
        cli = _parse_cli_overrides(sys.argv)
    except Exception:
        pass
    if role_key in cli:
        cand = cli[role_key]

        # Validieren nicht sofort, wir sammeln alle Kandidaten
        prefer_list = [cand]
    else:
        # 2) ENV
        env_key = f"RAG_THEATER_MODEL_{role_key.upper()}"
        env_val = os.getenv(env_key)

        # 3) JSON
        prefs = _load_prefs()
        cfg_list = []
        if prefs.get(role_key, {}).get("prefer"):
            cfg_list = list(prefs[role_key]["prefer"])

        # 4) default_prefer
        prefer_list = []
        if env_val:
            prefer_list.append(env_val)
        prefer_list.extend(cfg_list if cfg_list else [])
        if default_prefer:
            for m in default_prefer:
                if m not in prefer_list:
                    prefer_list.append(m)

    # Letzter Schutz: niemals leere Liste
    if not prefer_list:
        prefer_list = ["qwen2.5:7b-instruct", "llama3.2-vision:11b"]

    installed = _ollama_installed_models()
    # Wenn `ollama list` nicht geht, nimm die erste Präferenz blind.
    if not installed:
        return prefer_list[0]

    for m in prefer_list:
        if m in installed:
            return m

    # Nichts aus den Wünschen installiert? fallback konservativ:
    return "qwen2.5:7b-instruct"
