import requests

def query_ollama(prompt, model="qwen2.5:7b-instruct"):
    response = requests.post(
        "http://localhost:11434/api/generate",
        json={
            "model": model,
            "prompt": prompt,
            "stream": False
        }
    )
    return response.json()["response"]

antwort = query_ollama("Was ist der Sinn des Lebens?")
print("Antwort:", antwort)
