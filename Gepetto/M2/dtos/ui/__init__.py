"""UI-facing, contract-stable DTOs for M2 Service: profile and worker-model
views, and the POST /execute response contract.
"""

from Gepetto.M2.dtos.ui.execute import (
    ExecuteChatResultDTO,
    ExecuteErrorDTO,
    ExecuteResponse,
    ExecuteResultStatusDTO,
    ExecuteWorkerResultDTO,
    WorkerDiagnosticsDTO,
)
from Gepetto.M2.dtos.ui.profiles import (
    UnifiedProfileDTO,
    WorkerModelDTO,
)

__all__ = [
    "UnifiedProfileDTO",
    "WorkerModelDTO",
    "ExecuteResponse",
    "ExecuteWorkerResultDTO",
    "ExecuteChatResultDTO",
    "ExecuteErrorDTO",
    "ExecuteResultStatusDTO",
    "WorkerDiagnosticsDTO",
]
