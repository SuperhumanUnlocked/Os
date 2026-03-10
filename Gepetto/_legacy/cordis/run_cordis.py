"""
CORDIS Bootstrap Runner
Configures sys.path for legacy flat imports and starts API service
"""
import sys
import pathlib

# Bootstrap sys.path for legacy imports
ROOT = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [
    str(ROOT / "src"),
    str(ROOT / "planner"),
    str(ROOT / "adapters"),
    str(ROOT)
]

# Now import and run the service
from api.cordis_service import app

if __name__ == "__main__":
    print("="*60)
    print("CORDIS API Service")
    print("="*60)
    print(f"Endpoint: http://127.0.0.1:8081")
    print(f"Health: http://127.0.0.1:8081/health")
    print(f"Query: POST http://127.0.0.1:8081/query")
    print("="*60)
    print("")
    
    app.run(host="127.0.0.1", port=8081, debug=False)
