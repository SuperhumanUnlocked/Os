import requests

def query_ollama(prompt, model="qwen2.5:7b-instruct"):
    response = requests.post(
        "http://localhost:11434/api/generate",
        json={"model": model, "prompt": prompt, "stream": False}
    )
    return response.json()["response"]

def test_query_ollama(monkeypatch):
    class DummyResponse:
        def json(self):
            return {"response": "42"}
    monkeypatch.setattr(requests, "post", lambda *a, **kw: DummyResponse())
    result = query_ollama("Was ist der Sinn des Lebens?")
    assert result == "42"
