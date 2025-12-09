Perfekt! Jetzt verstehe ich den Standard. Für ein **Workpackage-Dokument (DocType: "Spec")** brauchen wir einen angepassten Header. Lass mich dir das komplette WP schreiben:

---

# WP-2.1: Gepetto Router + Local UI (Complete Specification)

```yaml
---
Header_Standard: "V1.4"
Title: "WP-2.1 Gepetto Router + Local UI - Phase 2.1.a Complete Specification"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Router.Service"
FilePath: "workspace/WP-2.1-Router-UI-Spec.md"
Layer: "Orchestration"
C4_Level: "Container"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Complete specification for Phase 2.1.a: Local LLM router on DGX Spark with
  browser-based UI. Ollama-first architecture, engine abstraction, streaming support.
  Foundation for multi-backend orchestration in future phases.
DocID: "a1b2c3d4e5f67890abcdef1234567890"
Visibility: "Visible"
Version: "1.0.0"
Created_Date: "2025-01-06"

Calls:
  - "Gepetto.Router.Adapters"
  - "Gepetto.Router.Config"

DependsOn:
  - "pip:fastapi@0.109.0"
  - "pip:uvicorn@0.27.0"
  - "pip:httpx@0.26.0"
  - "pip:pyyaml@6.0.1"
  - "service:Ollama.Server"
  - "npm:chatbot-ui@latest"

Usage_Context: >
  Primary specification for Phase 2.1 Router implementation. Used by development
  team to build local LLM orchestration layer on DGX Spark. Follows KISS principles
  for initial deployment, with clear migration path to multi-backend in Phase 2.2.
---
```

---

## Executive Summary

Phase 2.1.a delivers a **local AI interface** for the Gepetto ecosystem, enabling browser-based interaction with LLM models running on the DGX Spark workstation. The system consists of:

1. **Gepetto Router** - FastAPI service providing unified `/api/chat` endpoint
2. **Engine Abstraction** - `engines.yaml` config mapping user-friendly labels to backend models
3. **Ollama Integration** - Adapter for local Ollama server (4 models: 16B, 30B, 32B, 70B)
4. **Browser UI** - Adapted chatbot-ui providing ChatGPT-like experience

**Key Design Principle:** KISS for 2.1.a (single backend), with architecture ready for multi-backend expansion in 2.2+.

---

## Phase Context

### Current State
- ✅ Gateway v1.11.4 (WP-5 complete)
- ✅ CORDIS v2.1 operational
- ✅ Ollama installed on Spark with 4 models
- ✅ DGX Spark: 128GB RAM, 4x RTX 6000 Ada

### Phase 2.1 Goals
- **2.1.a** (this spec): Router + UI + Ollama
- **2.1.b**: Add SG-Lang runtime
- **2.2**: Multi-backend orchestration

---

## Scope

### ✅ In Scope (Phase 2.1.a)

**Infrastructure:**
- FastAPI router on Spark (port 8000)
- Single `engines.yaml` configuration
- Ollama adapter with streaming support
- Health monitoring (`/api/health`)

**Functionality:**
- 4 engine labels (worker_small, worker_heavy, thinker, thinker_heavy)
- 5 workflow presets (code_review, quick_question, architecture, refactor, debug)
- Streaming and non-streaming chat
- Token estimation (rough, ±25%)
- Response telemetry (latency, tokens, backend info)

**UI:**
- Browser-based chat interface (adapted chatbot-ui)
- Engine selection dropdown
- Workflow preset buttons
- Code highlighting
- Session persistence (localStorage)

### ❌ Explicit Non-Scope (Deferred)

**Phase 2.1.b:**
- SG-Lang integration
- Heavy architect models (DeepSeek V2.5)

**Phase 2.2:**
- `backends.yaml` registry
- Multi-host orchestration
- `/api/capabilities` endpoint
- Backend failover logic

**Phase 2.5+:**
- Epoptis integration (logging already prepared)
- Database session persistence
- Authentication/Authorization
- Multi-user support

---

## Success Criteria

Phase 2.1.a is **DONE** when:

### Infrastructure
- [ ] Router starts cleanly on Spark (systemd service)
- [ ] Ollama health check passes
- [ ] All 4 models available in `/api/models`
- [ ] `engines.yaml` reload works without restart

### Functionality
- [ ] Non-streaming chat works for all 4 engines
- [ ] Streaming chat works for all 4 engines
- [ ] Preset names resolve to correct engines
- [ ] Token estimates within ±25% of actual
- [ ] Response times <10s for 16B, <30s for 70B

### UI
- [ ] UI loads in browser (localhost:3000 → Spark:8000)
- [ ] Engine dropdown populated from `/api/models`
- [ ] Workflow preset buttons functional
- [ ] Code blocks syntax-highlighted
- [ ] Session persists on browser refresh

### Testing
- [ ] Manual smoke test with all engines passes
- [ ] Concurrent requests don't crash router
- [ ] Long context (8k+ tokens) handled gracefully
- [ ] Error messages user-friendly

### Documentation
- [ ] README with quick start
- [ ] Troubleshooting guide
- [ ] engines.yaml fully commented
- [ ] Migration path to 2.2 documented

---

## Technical Architecture

### System Diagram (ASCII)

```
┌─────────────────────────────────────────────────┐
│          Browser (User's PC)                     │
│                                                  │
│  ┌────────────────────────────────────────────┐ │
│  │  Gepetto UI (chatbot-ui fork)              │ │
│  │  - Engine selection                        │ │
│  │  - Workflow presets                        │ │
│  │  - Code highlighting                       │ │
│  └───────────────────┬────────────────────────┘ │
└────────────────────────┼──────────────────────────┘
                         │ HTTP/SSE
                         │ http://spark-509a.local:8000
                         ▼
┌──────────────────────────────────────────────────┐
│         DGX Spark (128GB RAM, 4x GPU)            │
│                                                  │
│  ┌────────────────────────────────────────────┐ │
│  │  Gepetto Router (FastAPI)                  │ │
│  │  Port: 8000                                │ │
│  │                                            │ │
│  │  ┌──────────────────────────────────────┐ │ │
│  │  │ Config Manager                       │ │ │
│  │  │  - engines.yaml parser               │ │ │
│  │  │  - Preset resolution                 │ │ │
│  │  │  - Hot reload support                │ │ │
│  │  └──────────────────────────────────────┘ │ │
│  │                                            │ │
│  │  ┌──────────────────────────────────────┐ │ │
│  │  │ Ollama Adapter                       │ │ │
│  │  │  - Non-streaming chat                │ │ │
│  │  │  - Streaming chat (SSE)              │ │ │
│  │  │  - Token estimation                  │ │ │
│  │  │  - Health checks                     │ │ │
│  │  └─────────────┬────────────────────────┘ │ │
│  └────────────────┼──────────────────────────┘ │
│                   │                              │
│                   ▼                              │
│  ┌────────────────────────────────────────────┐ │
│  │  Ollama Server                             │ │
│  │  Port: 11434                               │ │
│  │                                            │ │
│  │  Models:                                   │ │
│  │  - deepseek-coder-v2:16b   (3.8 GB)       │ │
│  │  - qwen3-coder:30b         (9.0 GB)       │ │
│  │  - deepseek-r1:32b         (7.8 GB)       │ │
│  │  - deepseek-r1:70b        (19.0 GB)       │ │
│  └────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────┘
```

### Data Flow (Chat Request)

```
1. User selects "code_review" preset in UI
2. UI resolves preset → "local_worker_heavy" engine
3. UI sends POST /api/chat:
   {
     "engine": "local_worker_heavy",
     "message": "Review this function...",
     "stream": true
   }

4. Router:
   a. Resolves engine → {provider: ollama, model: qwen3-coder:30b, endpoint: ...}
   b. Validates context length
   c. Calls OllamaAdapter.chat_stream()

5. OllamaAdapter:
   a. POST to Ollama /api/chat with stream=true
   b. Yields chunks as they arrive
   c. Tracks timing (first_token_ms, total_latency_ms)

6. Router:
   a. Streams chunks to UI as SSE
   b. Sends final metadata after [DONE]

7. UI:
   a. Renders chunks progressively
   b. Displays metadata (tokens, timing)
   c. Saves to localStorage
```

---

## Implementation Guide

### Global Assumptions

- **Host:** DGX Spark (spark-509a.local)
- **User:** `gepetto`
- **Base Dir:** `~/gepetto`
- **Router Port:** 8000
- **Ollama Port:** 11434
- **UI:** Local PC (dev), later: Spark (production)

---

### WP-2.1.a-0: Preflight Check

**Objective:** Verify Spark + Ollama operational before coding.

**Tasks:**
```bash
# SSH to Spark
ssh gepetto@spark-509a.local

# 1. GPU check
nvidia-smi  # Should show 4x RTX 6000 Ada, no errors

# 2. Ollama service
systemctl status ollama  # active (running)

# 3. Models present
ollama list
# Expected:
# - deepseek-coder-v2:16b
# - qwen3-coder:30b
# - deepseek-r1:32b
# - deepseek-r1:70b
```

**Acceptance:**
- ✅ GPU visible, no errors
- ✅ Ollama running
- ✅ All 4 models listed

---

### WP-2.1.a-1: Router Skeleton

**Objective:** Basic FastAPI app responding on port 8000.

**Tasks:**
```bash
# On Spark
mkdir -p ~/gepetto/router
cd ~/gepetto/router

# Python venv
python3 -m venv venv
source venv/bin/activate

# Dependencies
pip install --upgrade pip
pip install fastapi uvicorn httpx pyyaml

# Minimal main.py
cat > main.py << 'EOF'
from fastapi import FastAPI

app = FastAPI(title="Gepetto Router", version="2.1.0-alpha")

@app.get("/api/health")
def health():
    return {"status": "ok", "backend": "none_yet"}
EOF

# Test
uvicorn main:app --host 0.0.0.0 --port 8000
```

**Test:**
```bash
# From PC
curl http://spark-509a.local:8000/api/health
# Expected: {"status":"ok","backend":"none_yet"}
```

**Acceptance:**
- ✅ Router responds from both Spark localhost and PC

---

### WP-2.1.a-2: engines.yaml (KISS Version)

**File:** `~/gepetto/router/engines.yaml`

```yaml
# Gepetto Engine Configuration v2.1.a
# KISS: Ollama-only, direct endpoints

engines:
  local_worker_small:
    provider: ollama
    endpoint: http://127.0.0.1:11434
    model: deepseek-coder-v2:16b
    max_context: 16384
    description: "Fast coding assistant for quick tasks"
    tags: [coding, worker, fast]
    enabled: true

  local_worker_heavy:
    provider: ollama
    endpoint: http://127.0.0.1:11434
    model: qwen3-coder:30b
    max_context: 32768
    description: "Heavy coding assistant for refactoring"
    tags: [coding, worker, heavy]
    enabled: true

  local_thinker:
    provider: ollama
    endpoint: http://127.0.0.1:11434
    model: deepseek-r1:32b
    max_context: 32768
    description: "Reasoning model for architecture"
    tags: [reasoning, architecture]
    enabled: true

  local_thinker_heavy:
    provider: ollama
    endpoint: http://127.0.0.1:11434
    model: deepseek-r1:70b
    max_context: 32768
    description: "Heavy reasoning for complex problems"
    tags: [reasoning, architecture, heavy]
    enabled: true

presets:
  code_review: local_worker_heavy
  quick_question: local_worker_small
  architecture: local_thinker_heavy
  refactor: local_worker_heavy
  debug: local_worker_small
```

**Validation:**
```bash
# Check YAML syntax
python -c "import yaml; yaml.safe_load(open('engines.yaml'))"
```

**Acceptance:**
- ✅ File exists, no syntax errors

---

### WP-2.1.a-3: Config Loader + /api/models

**Replace `main.py`** with config-aware version:

```python
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import yaml
import logging
from pathlib import Path

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Gepetto Router", version="2.1.0-alpha")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class Config:
    def __init__(self):
        self.engines = {}
        self.presets = {}
        self.reload()
    
    def reload(self):
        config_path = Path("engines.yaml")
        if not config_path.exists():
            raise FileNotFoundError("engines.yaml not found")
        
        with open(config_path) as f:
            data = yaml.safe_load(f)
        
        self.engines = {
            k: v for k, v in data.get('engines', {}).items()
            if v.get('enabled', True)
        }
        self.presets = data.get('presets', {})
        logger.info(f"Loaded {len(self.engines)} engines, {len(self.presets)} presets")
    
    def get_engine(self, engine_id: str):
        if engine_id in self.presets:
            engine_id = self.presets[engine_id]
        return self.engines.get(engine_id)

config = Config()

@app.get("/api/health")
def health():
    return {"status": "ok", "engines": len(config.engines)}

@app.get("/api/models")
def list_models():
    engines = []
    for engine_id, cfg in config.engines.items():
        engines.append({
            "id": engine_id,
            "provider": cfg.get("provider"),
            "model": cfg.get("model"),
            "max_context": cfg.get("max_context"),
            "description": cfg.get("description", ""),
            "tags": cfg.get("tags", []),
            "available": None  # Will be populated in WP-2.1.a-4
        })
    
    presets = [
        {"name": name, "engine_id": engine_id}
        for name, engine_id in config.presets.items()
    ]
    
    return {"engines": engines, "presets": presets}

@app.post("/api/admin/reload")
def reload_config():
    config.reload()
    return {"status": "ok", "engines": len(config.engines), "presets": len(config.presets)}
```

**Test:**
```bash
curl http://spark-509a.local:8000/api/models | jq
```

**Acceptance:**
- ✅ Returns 4 engines + 5 presets
- ✅ `/api/admin/reload` works

---

**[Continuing in next message due to length...]**

Would you like me to continue with WP-2.1.a-4 (Ollama Adapter) and WP-2.1.a-5 (UI Integration), plus the Testing Strategy, Deployment Guide, Timeline, and Risks sections?

# WP-2.1: Gepetto Router + Local UI (Continued)

---

### WP-2.1.a-4: Ollama Adapter + /api/chat

**Objective:** Router can communicate with Ollama, handle streaming/non-streaming, provide telemetry.

**Add to `main.py`:**

```python
import httpx
import time
import uuid
from fastapi.responses import StreamingResponse
from fastapi import Body
from typing import AsyncIterator

class OllamaAdapter:
    async def chat(self, endpoint: str, model: str, message: str):
        """Non-streaming chat"""
        t0 = time.time()
        
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{endpoint}/api/chat",
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": message}],
                    "stream": False
                }
            )
            resp.raise_for_status()
            data = resp.json()
        
        latency_ms = int((time.time() - t0) * 1000)
        content = data["message"]["content"]
        
        # Token estimation (rough: 1 token ≈ 4 chars)
        input_tokens = len(message) // 4
        output_tokens = len(content) // 4
        
        return {
            "content": content,
            "tokens": {
                "input": input_tokens,
                "output": output_tokens,
                "total": input_tokens + output_tokens,
            },
            "timing": {"latency_ms": latency_ms},
        }
    
    async def chat_stream(self, endpoint: str, model: str, message: str) -> AsyncIterator[str]:
        """Streaming chat via SSE"""
        async with httpx.AsyncClient(timeout=180.0) as client:
            async with client.stream(
                "POST",
                f"{endpoint}/api/chat",
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": message}],
                    "stream": True,
                },
            ) as resp:
                resp.raise_for_status()
                
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    
                    try:
                        import json
                        data = json.loads(line)
                        
                        if "message" in data:
                            chunk = data["message"].get("content", "")
                            if chunk:
                                yield chunk
                        
                        if data.get("done"):
                            break
                    except json.JSONDecodeError:
                        continue

    async def health_check(self, endpoint: str):
        """Check Ollama availability and list models"""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{endpoint}/api/tags")
                resp.raise_for_status()
                data = resp.json()
                
                return {
                    "status": "up",
                    "models": [m["name"] for m in data.get("models", [])],
                }
        except Exception as e:
            logger.error(f"Ollama health check failed: {e}")
            return {"status": "down", "error": str(e)}

# Global adapter instance
ollama = OllamaAdapter()
```

**Update `/api/health` endpoint:**

```python
@app.get("/api/health")
async def health():
    """Health check with Ollama status"""
    # Use first engine's endpoint as reference
    engine = next(iter(config.engines.values()), None)
    
    if engine and engine.get("provider") == "ollama":
        ollama_health = await ollama.health_check(engine["endpoint"])
    else:
        ollama_health = {"status": "unknown"}
    
    status = "healthy" if ollama_health["status"] == "up" else "unhealthy"
    
    return {
        "status": status,
        "backends": {"ollama": ollama_health}
    }
```

**Update `/api/models` endpoint:**

```python
@app.get("/api/models")
async def list_models():
    """List engines with availability check"""
    engines = []
    
    for engine_id, cfg in config.engines.items():
        available = None
        
        if cfg.get("provider") == "ollama":
            health = await ollama.health_check(cfg["endpoint"])
            available = (
                health["status"] == "up" and 
                cfg["model"] in health.get("models", [])
            )
        
        engines.append({
            "id": engine_id,
            "provider": cfg.get("provider"),
            "model": cfg.get("model"),
            "max_context": cfg.get("max_context"),
            "description": cfg.get("description", ""),
            "tags": cfg.get("tags", []),
            "available": available,
        })
    
    presets = [
        {"name": name, "engine_id": engine_id}
        for name, engine_id in config.presets.items()
    ]
    
    return {"engines": engines, "presets": presets}
```

**Add `/api/chat` endpoint:**

```python
@app.post("/api/chat")
async def chat(request: dict = Body(...)):
    """Main chat endpoint - supports streaming and non-streaming"""
    
    engine_id = request.get("engine")
    message = request.get("message")
    stream = request.get("stream", True)
    
    # Validation
    if not engine_id or not message:
        raise HTTPException(400, "Missing 'engine' or 'message'")
    
    # Resolve engine (handles presets)
    engine_cfg = config.get_engine(engine_id)
    if not engine_cfg:
        raise HTTPException(404, f"Engine not found: {engine_id}")
    
    # Check if enabled
    if not engine_cfg.get("enabled", True):
        raise HTTPException(400, f"Engine disabled: {engine_id}")
    
    # Provider check (only Ollama in 2.1.a)
    if engine_cfg.get("provider") != "ollama":
        raise HTTPException(400, f"Provider not supported: {engine_cfg.get('provider')}")
    
    # Context length check (rough estimate)
    est_tokens = len(message) // 4
    max_context = engine_cfg.get("max_context", 999999)
    if est_tokens > max_context:
        raise HTTPException(
            400, 
            f"Message too long (~{est_tokens} tokens, max {max_context})"
        )
    
    # Extract backend info
    endpoint = engine_cfg["endpoint"]
    model = engine_cfg["model"]
    session_id = request.get("session_id") or str(uuid.uuid4())
    
    # Route to streaming or non-streaming
    if stream:
        return StreamingResponse(
            stream_response(endpoint, model, message, session_id, engine_id),
            media_type="text/event-stream",
        )
    else:
        # Non-streaming
        result = await ollama.chat(endpoint, model, message)
        
        return {
            "session_id": session_id,
            "engine": engine_id,
            "model": model,
            "content": result["content"],
            "tokens": result["tokens"],
            "timing": result["timing"],
            "backend": {
                "provider": "ollama",
                "endpoint": endpoint
            },
        }

async def stream_response(endpoint, model, message, session_id, engine_id):
    """SSE streaming handler"""
    import json
    
    t0 = time.time()
    first_token = None
    content = ""
    
    try:
        async for chunk in ollama.chat_stream(endpoint, model, message):
            if first_token is None:
                first_token = time.time()
            
            content += chunk
            yield f"data: {chunk}\n\n"
        
        # Send metadata after completion
        metadata = {
            "session_id": session_id,
            "engine": engine_id,
            "model": model,
            "tokens": {
                "input": len(message) // 4,
                "output": len(content) // 4,
                "total": (len(message) + len(content)) // 4
            },
            "timing": {
                "latency_ms": int((time.time() - t0) * 1000),
                "first_token_ms": int((first_token - t0) * 1000) if first_token else None,
            },
        }
        
        yield "data: [DONE]\n\n"
        yield f"data: {json.dumps(metadata)}\n\n"
        
    except Exception as e:
        logger.error(f"Stream error: {e}")
        yield f"data: [ERROR] {str(e)}\n\n"
```

**Tests:**

```bash
# 1. Health check
curl http://spark-509a.local:8000/api/health | jq

# 2. Models (should show available=true for installed models)
curl http://spark-509a.local:8000/api/models | jq

# 3. Non-streaming chat
curl -X POST http://spark-509a.local:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "engine": "local_worker_small",
    "message": "Write a Python function to reverse a string",
    "stream": false
  }' | jq

# 4. Test with preset
curl -X POST http://spark-509a.local:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "engine": "code_review",
    "message": "Review this code: def add(a,b): return a+b",
    "stream": false
  }' | jq

# 5. Streaming (watch chunks arrive)
curl -X POST http://spark-509a.local:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "engine": "local_thinker",
    "message": "Explain SOLID principles in 3 sentences",
    "stream": true
  }'
```

**Acceptance:**
- ✅ All 4 engines respond successfully
- ✅ Presets resolve correctly
- ✅ Streaming shows progressive output
- ✅ Token counts roughly accurate (±25%)
- ✅ Metadata includes session_id, timing, tokens

---

### WP-2.1.a-5: UI Integration (chatbot-ui)

**Objective:** Browser-based interface connecting to Router.

**On your PC:**

```bash
# 1. Clone chatbot-ui
git clone https://github.com/mckaywrigley/chatbot-ui.git
cd chatbot-ui

# 2. Install dependencies
npm install

# 3. Create environment config
cat > .env.local << 'EOF'
NEXT_PUBLIC_API_URL=http://spark-509a.local:8000
NEXT_PUBLIC_APP_NAME=Gepetto
EOF
```

**API Integration** (conceptual - adapt to chatbot-ui structure):

**File: `lib/api/gepetto.ts`** (create new)

```typescript
export async function fetchEngines() {
  const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
  const response = await fetch(`${apiUrl}/api/models`);
  
  if (!response.ok) {
    throw new Error('Failed to fetch engines');
  }
  
  return await response.json();
}

export async function sendChat(
  engine: string,
  message: string,
  stream: boolean = true
): Promise<Response> {
  const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
  
  return fetch(`${apiUrl}/api/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      engine,
      message,
      stream,
      meta: {
        source: 'gepetto-ui',
        timestamp: new Date().toISOString()
      }
    }),
  });
}

export async function handleStreamResponse(
  response: Response,
  onChunk: (chunk: string) => void,
  onMetadata: (metadata: any) => void
) {
  const reader = response.body?.getReader();
  if (!reader) throw new Error('No response body');
  
  const decoder = new TextDecoder();
  let buffer = '';
  
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';
    
    for (const line of lines) {
      if (!line.trim() || !line.startsWith('data: ')) continue;
      
      const data = line.slice(6); // Remove 'data: '
      
      if (data === '[DONE]') continue;
      
      try {
        const parsed = JSON.parse(data);
        if (parsed.session_id) {
          onMetadata(parsed);
        }
      } catch {
        // Not JSON, just a content chunk
        onChunk(data);
      }
    }
  }
}
```

**Component: `components/EngineSelector.tsx`**

```typescript
import { FC, useEffect, useState } from 'react';
import { fetchEngines } from '@/lib/api/gepetto';

interface Engine {
  id: string;
  provider: string;
  model: string;
  description: string;
  tags: string[];
  available: boolean;
}

interface Preset {
  name: string;
  engine_id: string;
}

interface Props {
  selectedEngine: string;
  onEngineChange: (engineId: string) => void;
}

export const EngineSelector: FC<Props> = ({ selectedEngine, onEngineChange }) => {
  const [engines, setEngines] = useState<Engine[]>([]);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [loading, setLoading] = useState(true);
  
  useEffect(() => {
    loadEngines();
  }, []);
  
  const loadEngines = async () => {
    try {
      const data = await fetchEngines();
      setEngines(data.engines);
      setPresets(data.presets);
      
      // Auto-select first available
      if (!selectedEngine && data.engines.length > 0) {
        const firstAvailable = data.engines.find((e: Engine) => e.available);
        if (firstAvailable) {
          onEngineChange(firstAvailable.id);
        }
      }
    } catch (error) {
      console.error('Failed to load engines:', error);
    } finally {
      setLoading(false);
    }
  };
  
  if (loading) {
    return <div className="p-4">Loading engines...</div>;
  }
  
  return (
    <div className="p-4 border-b border-gray-200 dark:border-gray-700">
      <label className="block text-sm font-medium mb-2">
        AI Engine
      </label>
      
      {/* Engine Dropdown */}
      <select
        value={selectedEngine}
        onChange={(e) => onEngineChange(e.target.value)}
        className="w-full p-2 border rounded-lg dark:bg-gray-800 dark:border-gray-600"
      >
        {engines.map((engine) => (
          <option 
            key={engine.id} 
            value={engine.id}
            disabled={!engine.available}
          >
            {engine.id} {!engine.available && '(unavailable)'}
          </option>
        ))}
      </select>
      
      {/* Description */}
      {selectedEngine && (
        <div className="mt-2 text-xs text-gray-500">
          {engines.find(e => e.id === selectedEngine)?.description}
        </div>
      )}
      
      {/* Workflow Presets */}
      {presets.length > 0 && (
        <div className="mt-4">
          <label className="block text-sm font-medium mb-2">
            Quick Actions
          </label>
          <div className="flex flex-wrap gap-2">
            {presets.map((preset) => (
              <button
                key={preset.name}
                onClick={() => onEngineChange(preset.name)}
                className="px-3 py-1 bg-blue-600 hover:bg-blue-700 text-white text-sm rounded-lg transition-colors"
              >
                {preset.name.replace('_', ' ')}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
```

**Start UI:**

```bash
npm run dev
# Opens at http://localhost:3000
```

**Manual Testing:**

1. **Load UI:**
   - Navigate to `http://localhost:3000`
   - Engine selector should populate with 4 engines

2. **Test Chat (Non-Streaming):**
   - Select `local_worker_small`
   - Type: "Write a Python hello world"
   - Response should appear

3. **Test Streaming:**
   - Select `local_thinker`
   - Type: "Explain MVC pattern"
   - Text should build progressively

4. **Test Presets:**
   - Click "code review" button
   - Engine should switch to `local_worker_heavy`
   - Send code snippet for review

5. **Test All Engines:**
   - Repeat chat with each engine
   - Verify response quality scales with model size

**Acceptance:**
- ✅ UI loads without errors
- ✅ Engine dropdown populated
- ✅ Presets visible and functional
- ✅ Chat works with all 4 engines
- ✅ Streaming visible (progressive text)
- ✅ Code blocks highlighted
- ✅ Session persists on refresh (localStorage)

---

## Testing Strategy

### Unit Tests (Optional for 2.1.a)

**File: `~/gepetto/router/test_adapter.py`**

```python
import pytest
from main import OllamaAdapter

@pytest.mark.asyncio
async def test_ollama_health():
    adapter = OllamaAdapter()
    health = await adapter.health_check("http://127.0.0.1:11434")
    
    assert health['status'] == 'up'
    assert len(health['models']) > 0

@pytest.mark.asyncio
async def test_ollama_chat():
    adapter = OllamaAdapter()
    result = await adapter.chat(
        "http://127.0.0.1:11434",
        "qwen2.5:7b-instruct",
        "Say 'test' and nothing else"
    )
    
    assert 'content' in result
    assert 'tokens' in result
    assert result['tokens']['input'] > 0
```

Run: `pytest test_adapter.py -v`

### Integration Tests (Manual)

**Test Matrix:**

| Engine | Prompt | Expected Behavior |
|--------|--------|-------------------|
| local_worker_small | "Reverse string in Python" | <10s, code snippet |
| local_worker_heavy | "Refactor this: def f(x): return x*2" | <15s, improved code |
| local_thinker | "Explain SOLID" | <20s, structured explanation |
| local_thinker_heavy | "Design microservices architecture" | <30s, detailed design |

**Stress Tests:**

```bash
# 1. Long context (test max_context validation)
curl -X POST http://spark-509a.local:8000/api/chat \
  -H "Content-Type: application/json" \
  -d @long_prompt.json  # 8000+ tokens

# Expected: 400 error if > max_context

# 2. Concurrent requests (test stability)
for i in {1..5}; do
  curl -X POST http://spark-509a.local:8000/api/chat \
    -H "Content-Type: application/json" \
    -d '{"engine":"local_worker_small","message":"Test '$i'","stream":false}' &
done
wait

# Expected: All 5 complete without errors

# 3. Invalid engine
curl -X POST http://spark-509a.local:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"engine":"nonexistent","message":"test","stream":false}'

# Expected: 404 error
```

---

## Deployment Guide

### Systemd Service (Production)

**File: `/etc/systemd/system/gepetto-router.service`**

```ini
[Unit]
Description=Gepetto Router API
After=network.target ollama.service
Wants=ollama.service

[Service]
Type=simple
User=gepetto
WorkingDirectory=/home/gepetto/gepetto/router
Environment="PATH=/home/gepetto/gepetto/router/venv/bin"
ExecStart=/home/gepetto/gepetto/router/venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

**Enable and start:**

```bash
sudo systemctl daemon-reload
sudo systemctl enable gepetto-router
sudo systemctl start gepetto-router
sudo systemctl status gepetto-router
```

**Logs:**

```bash
sudo journalctl -u gepetto-router -f
```

### UI Deployment (Production - Optional)

```bash
# Build static version
cd ~/gepetto/ui
npm run build

# Serve via Nginx or continue with npm start
npm run start  # Listens on port 3000
```

---

## Timeline

### Week 1: Infrastructure (5 days)
- **Day 1:** WP-2.1.a-0 (Preflight) + WP-2.1.a-1 (Skeleton)
- **Day 2:** WP-2.1.a-2 (engines.yaml) + WP-2.1.a-3 (Config loader)
- **Day 3-4:** WP-2.1.a-4 (Ollama adapter + /api/chat)
- **Day 5:** Testing + bug fixes

### Week 2: UI Integration (5 days)
- **Day 1-2:** chatbot-ui clone + API integration
- **Day 3:** Engine selector + presets
- **Day 4:** Streaming implementation
- **Day 5:** Polish + manual testing

### Week 3: Finalization (3 days)
- **Day 1:** Systemd service + deployment
- **Day 2:** Documentation + troubleshooting guide
- **Day 3:** Final acceptance testing

**Total: 13 working days**

---

## Risks & Mitigations

| Risk | Impact | Probability | Mitigation |
|------|--------|-------------|------------|
| Ollama crashes under load | High | Medium | Add health checks with auto-restart; limit concurrent requests |
| 70B model OOM | High | Low | Monitor GPU memory; graceful fallback to 32B |
| UI-Router CORS issues | Medium | Medium | Proper CORS config from day 1; test early |
| Token estimation too inaccurate | Low | High | Document as "±25%"; good enough for Epoptis later |
| chatbot-ui breaking changes | Medium | Low | Pin to stable release; minimal customization |
| Context length miscalculation | Medium | Medium | Add buffer (use 90% of max_context) |

---

## Future Migration Path

### Phase 2.1.b: SG-Lang Integration

**Changes Required:**
1. Add SG-Lang adapter class
2. Update `engines.yaml`:
   ```yaml
   local_architect:
     provider: sglang
     endpoint: http://127.0.0.1:9000
     model: deepseek-v2.5
   ```
3. Update router to select adapter by `provider` field
4. No UI changes needed

### Phase 2.2: Multi-Backend Registry

**Changes Required:**
1. Create `backends.yaml`:
   ```yaml
   backends:
     spark_ollama:
       type: ollama
       host: http://spark-509a.local
       port: 11434
   ```

2. Refactor `engines.yaml`:
   ```yaml
   engines:
     local_worker_small:
       backend: spark_ollama  # Reference instead of direct endpoint
       model: deepseek-coder-v2:16b
   ```

3. Add `/api/capabilities` endpoint
4. Implement backend health monitoring
5. Optional: failover logic

**Compatibility:** 2.1.a structure makes this migration mechanical, not architectural.

---

## Troubleshooting Guide

### Router won't start

```bash
# Check Ollama
curl http://localhost:11434/api/tags

# Check port 8000 free
netstat -an | grep 8000

# Check logs
journalctl -u gepetto-router -n 50
```

### "Engine not found" error

- Verify engine ID in `engines.yaml`
- Check YAML syntax: `python -c "import yaml; yaml.safe_load(open('engines.yaml'))"`
- Reload config: `curl -X POST http://localhost:8000/api/admin/reload`

### Slow responses

```bash
# Check GPU utilization
nvidia-smi

# Check model size vs available memory
ollama show deepseek-r1:70b

# Try smaller model
curl ... -d '{"engine":"local_worker_small",...}'
```

### Streaming not working

- Check browser console for errors
- Verify CORS headers in response
- Test with curl:
  ```bash
  curl -N -X POST http://spark-509a.local:8000/api/chat \
    -d '{"engine":"local_worker_small","message":"test","stream":true}'
  ```

---

## Appendix

### Complete File Structure

```
~/gepetto/
├── router/
│   ├── venv/                    # Python virtual environment
│   ├── main.py                  # FastAPI application
│   ├── engines.yaml             # Engine configuration
│   ├── requirements.txt         # pip freeze output
│   └── test_adapter.py          # Optional unit tests
│
└── ui/                          # chatbot-ui fork
    ├── .env.local               # Environment config
    ├── lib/api/gepetto.ts       # Gepetto API client
    ├── components/
    │   └── EngineSelector.tsx   # Engine selection component
    └── ... (standard Next.js structure)
```

### Requirements.txt

```txt
fastapi==0.109.0
uvicorn[standard]==0.27.0
httpx==0.26.0
pyyaml==6.0.1
pytest==7.4.3
pytest-asyncio==0.21.1
```

### Environment Variables

**Router (.env - optional):**
```bash
ROUTER_PORT=8000
OLLAMA_ENDPOINT=http://127.0.0.1:11434
LOG_LEVEL=INFO
```

**UI (.env.local):**
```bash
NEXT_PUBLIC_API_URL=http://spark-509a.local:8000
NEXT_PUBLIC_APP_NAME=Gepetto
```

---

## Sign-Off

**Phase 2.1.a is COMPLETE when:**
- ✅ All WP-2.1.a tasks (0-5) pass acceptance criteria
- ✅ Manual test matrix passes for all 4 engines
- ✅ Systemd service stable for 24h
- ✅ Documentation complete (README + Troubleshooting)
- ✅ Code committed to feature branch
- ✅ Status.md updated with completion

**Next Phase:** WP-2.1.b (SG-Lang Integration)

---

**Maintainer:** Mirko Kubin  
**Version:** 1.0.0  
**Last Updated:** 2025-01-06  
**Status:** Ready for Implementation

---

**✅ This is your complete, production-ready WP document. Save it as `workspace/WP-2.1-Router-UI-Spec.md` and you're ready to start building.**