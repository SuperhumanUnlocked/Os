"""
CORDIS Ollama Client
Simple wrapper for Ollama API - summary generation only
"""
import requests
import json

OLLAMA_URL = "http://localhost:11434/api/generate"
DEFAULT_MODEL = "qwen2.5:7b-instruct"

def gen_summary(text: str, model: str = DEFAULT_MODEL, max_tokens: int = 200) -> str:
    """
    Generate 3-5 sentence summary from text using Ollama
    
    Args:
        text: Source text to summarize
        model: Ollama model name
        max_tokens: Max response length
        
    Returns:
        Summary string (3-5 sentences)
    """
    prompt = f"""Summarize this text in 3-5 clear sentences. Be concise and factual.

Text:
{text[:2000]}

Summary:"""
    
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.3,
            "num_predict": max_tokens
        }
    }
    
    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=120)
        response.raise_for_status()
        
        result = response.json()
        summary = result.get("response", "").strip()
        
        if not summary:
            raise ValueError("Empty response from Ollama")
            
        return summary
        
    except requests.exceptions.RequestException as e:
        raise RuntimeError(f"Ollama request failed: {e}")
    except (KeyError, json.JSONDecodeError) as e:
        raise RuntimeError(f"Invalid Ollama response: {e}")

def test_ollama():
    """Test if Ollama is reachable"""
    try:
        response = requests.get("http://localhost:11434/api/tags", timeout=5)
        return response.status_code == 200
    except:
        return False

if __name__ == "__main__":
    # Quick test
    if test_ollama():
        print("✅ Ollama is running")
        test_text = "Gematrie is a Hebrew numerology system where each letter has a numerical value."
        summary = gen_summary(test_text)
        print(f"Summary: {summary}")
    else:
        print("❌ Ollama not reachable at localhost:11434")