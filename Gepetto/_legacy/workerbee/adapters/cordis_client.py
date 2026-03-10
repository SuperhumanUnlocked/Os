# ---
# Header_Standard: "V1.4"
# Title: "CORDIS HTTP Client Adapter (sync)"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Adapters.Cordis"
# FilePath: "Gepetto/WorkerBee/adapters/cordis_client.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Synchronous HTTP client for CORDIS: search snippets, health check, fail-open behavior."
# Version: "1.0.0"
# DocID: "cordisclient0000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Types"
# DependsOn:
#   - "pip:httpx@0.27+"
#   - "service:CORDIS.8081"
# ---
"""
CORDIS HTTP Client Adapter (Synchronous)

Thin HTTP client for querying CORDIS API (port 8081).
Converts API responses to SourceSnippet objects.

Features:
- Synchronous calls (no async/await)
- Fail-open behavior (returns [] on errors by default)
- Robust parsing (accepts 'results' or 'snippets', 'score' or 'fts_score')

Usage:
    client = CordisClient(base_url="http://localhost:8081", fail_open=True)
    snippets = client.search(query="test", top_k=3)
    # Returns [] if CORDIS is down (fail-open)
"""

import logging
from typing import List

import httpx

from Gepetto.WorkerBee.types import SourceSnippet

logger = logging.getLogger(__name__)


class CordisError(Exception):
    """Base exception for CORDIS client errors."""


class CordisUnavailable(CordisError):
    """CORDIS API is unavailable."""


class CordisClient:
    """
    Synchronous HTTP client for CORDIS API.

    Args:
        base_url: CORDIS base URL (default http://localhost:8081)
        timeout: request timeout seconds (default 5.0)
        fail_open: return [] on network/HTTP errors if True (WP-3 default)
    """

    def __init__(
        self,
        base_url: str = "http://localhost:8081",
        timeout: float = 5.0,
        fail_open: bool = True
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.fail_open = fail_open
        self._client = httpx.Client(timeout=self.timeout)
        logger.info(f"CordisClient(sync) {self.base_url}, fail_open={self.fail_open}")

    def search(self, query: str, top_k: int = 3) -> List[SourceSnippet]:
        """
        Search CORDIS for relevant snippets.
        
        Args:
            query: Natural language query
            top_k: Maximum number of snippets to return
        
        Returns:
            List of SourceSnippet objects (empty list if fail_open=True and error occurs)
        
        Raises:
            CordisUnavailable: If CORDIS is unreachable and fail_open=False
            CordisError: If API returns unexpected response and fail_open=False
        """
        endpoint = f"{self.base_url}/search"
        payload = {"query": query, "top_k": top_k}

        try:
            resp = self._client.post(endpoint, json=payload)
            resp.raise_for_status()
            data = resp.json()

            # Allow both "results" and "snippets" for robustness
            items = data.get("results") or data.get("snippets") or []
            snippets: List[SourceSnippet] = []
            
            for item in items:
                try:
                    snippets.append(
                        SourceSnippet(
                            file_path=item["file_path"],
                            line_start=item.get("line_start"),
                            line_end=item.get("line_end"),
                            excerpt=item["excerpt"],
                            fts_score=item.get("score", item.get("fts_score", 0.0)),
                            mtime_utc=item["mtime_utc"],
                        )
                    )
                except Exception as e:
                    logger.warning(f"CORDIS snippet parse error: {e}")
                    continue

            logger.info(f"CORDIS search ok: {len(snippets)} snippets (top_k={top_k})")
            return snippets

        except (httpx.ConnectError, httpx.TimeoutException) as e:
            msg = f"CORDIS unavailable: {e}"
            logger.error(msg)
            if self.fail_open:
                return []
            raise CordisUnavailable(msg) from e

        except httpx.HTTPStatusError as e:
            msg = f"CORDIS HTTP {e.response.status_code}"
            logger.error(msg)
            if self.fail_open:
                return []
            raise CordisError(msg) from e

        except Exception as e:
            msg = f"CORDIS unexpected error: {e}"
            logger.error(msg)
            if self.fail_open:
                return []
            raise CordisError(msg) from e

    def health_check(self) -> bool:
        """
        Check if CORDIS API is healthy.
        
        Returns:
            True if CORDIS is reachable and healthy, False otherwise
        """
        try:
            r = self._client.get(f"{self.base_url}/health", timeout=2.0)
            return r.status_code == 200
        except Exception as e:
            logger.warning(f"CORDIS health check failed: {e}")
            return False

    def close(self) -> None:
        """Close the HTTP client connection."""
        try:
            self._client.close()
        except Exception:
            pass
