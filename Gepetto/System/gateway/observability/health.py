"""
---
Header_Standard: "V1.4"
Title: "Gateway Health Check"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.Observability.Health"
FilePath: "Gepetto/System/gateway/observability/health.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Aggregated health probe for Gateway, CORDIS, and Worker Bee."
DocID: "gw-health-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:httpx@0.25.0"
---
"""

"""
Purpose: Query health endpoints of CORDIS and Worker Bee to aggregate system status
Run: Called by GET /health endpoint in api/server.py
Dependencies: httpx (async HTTP client), logging
Error handling: Logs warnings for failed probes, returns "down" status, never raises
"""

import logging
import httpx

logger = logging.getLogger("gateway.health")


async def health(cordis_url: str, worker_url: str) -> dict:
    """
    Check health of Gateway dependencies.
    
    Args:
        cordis_url: Base URL for CORDIS API (e.g., http://127.0.0.1:8081)
        worker_url: Base URL for Worker Bee API (e.g., http://127.0.0.1:8083)
        
    Returns:
        dict: Health status with keys "gateway", "cordis", "workerbee"
              Values are "ok" or "down"
    """
    status = {
        "gateway": "ok",
        "cordis": "down",
        "workerbee": "down"
    }
    
    timeout = httpx.Timeout(0.5)
    
    async with httpx.AsyncClient(timeout=timeout) as client:
        # Check CORDIS
        try:
            response = await client.get(f"{cordis_url}/health")
            if response.status_code == 200:
                status["cordis"] = "ok"
        except Exception as e:
            logger.warning(f"CORDIS health check failed at {cordis_url}: {e}")
        
        # Check Worker Bee
        try:
            response = await client.get(f"{worker_url}/health")
            if response.status_code == 200:
                status["workerbee"] = "ok"
        except Exception as e:
            logger.warning(f"Worker Bee health check failed at {worker_url}: {e}")
    
    return status
