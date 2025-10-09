from __future__ import annotations
import json
import urllib.request
import urllib.error

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"

def generate(model: str, prompt: str, system: str = "", timeout: float = 60.0) -> str:
    """
    Minimal client for Ollama /api/generate with non-streaming response.
    Returns the 'response' text or raises a RuntimeError on failure.
    """
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False
    }
    if system:
        # Some models honor a 'system' key carried in 'options' or in prompt.
        # Here we inline it into the prompt to keep it portable.
        prompt = f"<<SYSTEM>>\n{system}\n<<USER>>\n{prompt}"
        payload["prompt"] = prompt

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(OLLAMA_URL, data=data, headers={"Content-Type": "application/json"})

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            parsed = json.loads(raw)
            if "response" in parsed:
                return parsed["response"].strip()
            raise RuntimeError(f"Ollama error: {parsed}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Ollama unreachable: {e}") from e
