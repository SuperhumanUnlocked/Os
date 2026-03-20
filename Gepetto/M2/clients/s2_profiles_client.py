# ---
# Header_Standard: "V1.4"
# Title: "S2 Profiles Client"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.M2.Clients.S2ProfilesClient"
# FilePath: "Gepetto/M2/clients/s2_profiles_client.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   HTTP client for reading S2 Router runtime facts. Fetches Heavy
#   profiles (with model_name join key) and Ollama models. Used by
#   M2 /api/profiles to aggregate infrastructure truth before MK
#   governance overlay. Temporary stepping stone — will be replaced
#   by Epoptis registry reads in WP 3.4.
# DocID: "m2-s2client-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Router.API.Heavy (GET /api/heavy/profiles)"
#   - "Gepetto.EC.Router.API.Heavy (GET /api/heavy/status)"
#   - "Gepetto.EC.Router.API.Ollama (GET /api/ollama/models)"
# DependsOn:
#   - "pip:httpx@0.27.0"
# ---

"""
S2 Profiles Client (WP 3.3ax)

Reads runtime facts from S2 Router over HTTP.
M2 MUST NOT import EC.router code — HTTP only (AD-3.8).

This client is a temporary stepping stone. In WP 3.4 (Epoptis),
M2 will read from Epoptis registry instead of polling S2.

Endpoints consumed:
  GET /api/heavy/profiles  → Heavy profile list with model_name join key
  GET /api/heavy/status    → Current slot state (active profile, runtime status)
  GET /api/ollama/models   → Curated Ollama model list
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

# Timeout for S2 calls (localhost, should be fast)
_S2_TIMEOUT = 5.0


# ============================================================================
# Data classes (typed results from S2)
# ============================================================================

@dataclass(frozen=True)
class HeavyProfile:
    """Single Heavy profile as returned by S2."""
    id: str                    # S2 internal ID (e.g. "vllm-qwen8b-fp4")
    runtime: str               # "vllm" or "tensorrt"
    display: str               # Display name for UI
    model_name: str            # Canonical model ID (join key)
    max_seq_len: int           # Context window size
    capabilities: dict         # {openai_chat, openai_models, tools, json_mode}


@dataclass(frozen=True)
class HeavyStatus:
    """Heavy slot status as returned by S2."""
    state: str                 # STOPPED | STARTING | CHECKING | WARMING | READY | ...
    active_profile_id: str | None   # S2 profile ID if loaded


@dataclass(frozen=True)
class OllamaModel:
    """Single Ollama model as returned by S2."""
    id: str                    # Model tag (e.g. "qwen2.5:32b") — also the canonical ID
    display: str               # Display name for UI


# ============================================================================
# Client
# ============================================================================

class S2ProfilesClient:
    """
    HTTP client for S2 Router runtime facts.

    All methods are synchronous (httpx sync client) because M2's
    /api/profiles aggregation runs in a sync context during Phase 3.3a.
    Errors are caught and logged — callers get empty results on failure,
    not exceptions.
    """

    def __init__(self, s2_base_url: str):
        self._base_url = s2_base_url.rstrip("/")

    def get_heavy_profiles(self) -> list[HeavyProfile]:
        """
        Fetch Heavy profiles from S2.

        Returns empty list if S2 is unreachable.
        """
        try:
            with httpx.Client(timeout=_S2_TIMEOUT) as client:
                resp = client.get(f"{self._base_url}/api/heavy/profiles")
                resp.raise_for_status()
                data = resp.json()

            profiles = []
            for p in data.get("profiles", []):
                profiles.append(HeavyProfile(
                    id=p["id"],
                    runtime=p["runtime"],
                    display=p["display"],
                    model_name=p["model_name"],
                    max_seq_len=p["max_seq_len"],
                    capabilities=p.get("capabilities", {}),
                ))
            logger.debug("Fetched %d heavy profiles from S2", len(profiles))
            return profiles

        except Exception as e:
            logger.warning("Failed to fetch heavy profiles from S2: %s", e)
            return []

    def get_heavy_status(self) -> HeavyStatus | None:
        """
        Fetch current Heavy slot status from S2.

        Returns None if S2 is unreachable.
        """
        try:
            with httpx.Client(timeout=_S2_TIMEOUT) as client:
                resp = client.get(f"{self._base_url}/api/heavy/status")
                resp.raise_for_status()
                data = resp.json()

            return HeavyStatus(
                state=data.get("state", "UNKNOWN"),
                active_profile_id=data.get("active_profile_id"),
            )

        except Exception as e:
            logger.warning("Failed to fetch heavy status from S2: %s", e)
            return None

    def get_ollama_models(self) -> list[OllamaModel]:
        """
        Fetch curated Ollama models from S2.

        Returns empty list if S2 is unreachable.
        """
        try:
            with httpx.Client(timeout=_S2_TIMEOUT) as client:
                resp = client.get(f"{self._base_url}/api/ollama/models")
                resp.raise_for_status()
                data = resp.json()

            models = []
            for m in data.get("models", []):
                models.append(OllamaModel(
                    id=m["id"],
                    display=m["display"],
                ))
            logger.debug("Fetched %d ollama models from S2", len(models))
            return models

        except Exception as e:
            logger.warning("Failed to fetch ollama models from S2: %s", e)
            return []
