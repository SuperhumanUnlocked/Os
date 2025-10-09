from flask import Flask
from werkzeug.serving import run_simple

app = Flask(__name__)

@app.get("/health")
def h():
    return {"status": "ok"}

if __name__ == "__main__":
    print("toy up")
    run_simple("127.0.0.1", 8081, app, use_reloader=False, threaded=True)
