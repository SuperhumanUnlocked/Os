# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Core Orchestrator"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Core"
# FilePath: "Gepetto/WorkerBee/core.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Synchronous state machine for local reasoning: retrieve → score → decide → respond, with policy-driven escalation."
# Version: "1.0.0"
# DocID: "workerbeecore000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Intents"
#   - "Gepetto.WorkerBee.Score"
#   - "Gepetto.WorkerBee.Generate"
#   - "Gepetto.WorkerBee.Types"
# DependsOn:
#   - "service:CORDIS.8081"
#   - "service:Ollama.11434"
# ---

import json
import logging
import time
from types import SimpleNamespace
from typing import List

from Gepetto.WorkerBee.types import (
    QueryRequest, QueryResponse, ResponseMetadata,
    SourceSnippet, ScoredSnippet,
    Mode, ResponseMode, EscalationReason, WorkerConfig
)
from Gepetto.WorkerBee.intents import classify_intent, topk_for_intent
from Gepetto.WorkerBee.score import score_snippets, calculate_confidence
from Gepetto.WorkerBee.generate import build_prompt

logger = logging.getLogger(__name__)

FALLBACK_STRINGS = SimpleNamespace(
    NO_CONTEXT="No project context available. Providing a general answer based on general knowledge.",
    LOW_CONF_STUB="Query requires escalation for higher-confidence reasoning (stub).",
    MODELS_UNAVAILABLE_ESCALATE="Local models unavailable. Escalation recommended.",
    MODELS_UNAVAILABLE_LOCAL="Local models unavailable. Returned a minimal fallback response.",
)

def _now_ms() -> int:
    return int(time.time() * 1000)

def _elapsed_ms(t0_ms: int) -> int:
    return max(0, _now_ms() - t0_ms)

def _meta_out(
    request: QueryRequest,
    t0_ms: int,
    *,
    model_used: str | None,
    snippet_count: int,
    reason: EscalationReason | None
) -> ResponseMetadata:
    return ResponseMetadata(
        request_id=request.request_id,
        duration_ms=_elapsed_ms(t0_ms),
        model_used=model_used,
        snippet_count=snippet_count,
        escalation_reason=reason
    )

class WorkerBeeCore:
    """
    Synchronous orchestrator. Pure DI: you pass config + adapters in __init__.
    Adapters must expose:
      - cordis.search(query: str, top_k: int) -> List[SourceSnippet]   (fail-open to [])
      - ollama.generate(prompt: str, context: List[SourceSnippet], mode: Mode | str = "rag-lite") -> str
        and ollama.last_model_used: Optional[str]
    """

    def __init__(self, cfg: WorkerConfig, cordis_client, ollama_client):
        self.cfg = cfg
        self.cordis = cordis_client
        self.ollama = ollama_client

    def process(self, request: QueryRequest) -> QueryResponse:
        t0 = _now_ms()
        intent = classify_intent(request.query)
        top_k = topk_for_intent(intent)

        # RETRIEVE
        try:
            snippets: List[SourceSnippet] = self.cordis.search(
                query=request.query,
                top_k=top_k
            )
        except Exception as e:
            # Paranoia guard. Adapter should already fail-open, but we refuse to die here.
            logger.warning("CORDIS search raised unexpectedly; failing open: %s", repr(e))
            snippets = []

        # No-context fail-open: local generic answer with confidence 0.0
        if not snippets:
            meta = _meta_out(
                request, t0,
                model_used=None,
                snippet_count=0,
                reason=EscalationReason.NO_CONTEXT_FAIL_OPEN
            )
            result = QueryResponse(
                answer=FALLBACK_STRINGS.NO_CONTEXT,
                mode=ResponseMode.LOCAL,
                confidence=0.0,
                sources=[],
                metadata=meta
            )
            self._log_decision(request, intent, top_k, confidence=0.0,
                               threshold=self.cfg.confidence_threshold,
                               decision=result.mode.value,
                               reason=meta.escalation_reason.name if meta.escalation_reason else None,
                               model_used=None,
                               duration_ms=meta.duration_ms)
            return result

        # SCORE
        scored: List[ScoredSnippet] = score_snippets(snippets, request.query)
        confidence: float = calculate_confidence(scored)
        top3 = scored[:3]
        threshold = self.cfg.confidence_threshold

        # DECIDE: escalate vs local
        if confidence < threshold and request.trust_level >= 3:
            meta = _meta_out(
                request, t0,
                model_used=None,
                snippet_count=len(top3),
                reason=EscalationReason.LOW_CONFIDENCE_STUB
            )
            result = QueryResponse(
                answer=FALLBACK_STRINGS.LOW_CONF_STUB,
                mode=ResponseMode.ESCALATE,
                confidence=confidence,
                sources=top3,
                metadata=meta
            )
            self._log_decision(request, intent, top_k, confidence,
                               threshold, result.mode.value,
                               meta.escalation_reason.name, None, meta.duration_ms)
            return result

        forced_reason = EscalationReason.DENIED_STUB if confidence < threshold else None

        # RESPOND: local generation
        prompt = build_prompt(request.query, top3, request.mode)
        try:
            answer = self.ollama.generate(prompt=prompt, context=top3, mode=request.mode)
            meta = _meta_out(
                request, t0,
                model_used=getattr(self.ollama, "last_model_used", None),
                snippet_count=len(top3),
                reason=forced_reason
            )
            result = QueryResponse(
                answer=answer,
                mode=ResponseMode.LOCAL,
                confidence=confidence,
                sources=top3,
                metadata=meta
            )
            self._log_decision(request, intent, top_k, confidence,
                               threshold, result.mode.value,
                               meta.escalation_reason.name if meta.escalation_reason else None,
                               meta.model_used, meta.duration_ms)
            return result

        except Exception as e:
            # Model stack unavailable or blew up. Policy: if trust >= 3, propose escalation; else degrade locally.
            logger.warning("Ollama generation failed: %s", repr(e))
            if request.trust_level >= 3:
                meta = _meta_out(
                    request, t0,
                    model_used=None,
                    snippet_count=len(top3),
                    reason=EscalationReason.MODELS_UNAVAILABLE
                )
                result = QueryResponse(
                    answer=FALLBACK_STRINGS.MODELS_UNAVAILABLE_ESCALATE,
                    mode=ResponseMode.ESCALATE,
                    confidence=confidence,
                    sources=top3,
                    metadata=meta
                )
                self._log_decision(request, intent, top_k, confidence,
                                   threshold, result.mode.value,
                                   meta.escalation_reason.name, None, meta.duration_ms)
                return result
            else:
                meta = _meta_out(
                    request, t0,
                    model_used=None,
                    snippet_count=len(top3),
                    reason=EscalationReason.DENIED_STUB
                )
                result = QueryResponse(
                    answer=FALLBACK_STRINGS.MODELS_UNAVAILABLE_LOCAL,
                    mode=ResponseMode.LOCAL,
                    confidence=confidence,
                    sources=top3,
                    metadata=meta
                )
                self._log_decision(request, intent, top_k, confidence,
                                   threshold, result.mode.value,
                                   meta.escalation_reason.name, None, meta.duration_ms)
                return result

    def _log_decision(
        self, request: QueryRequest, intent, top_k: int,
        confidence: float, threshold: float, decision: str,
        reason: str | None, model_used: str | None, duration_ms: int
    ) -> None:
        try:
            logger.info(json.dumps({
                "event": "workerbee_core_decision",
                "request_id": request.request_id,
                "intent": intent.value,
                "top_k": top_k,
                "confidence": round(confidence, 4),
                "threshold": threshold,
                "decision": decision,
                "reason": reason,
                "model_used": model_used,
                "duration_ms": duration_ms
            }))
        except Exception:
            # Logging must never take the process down.
            pass
