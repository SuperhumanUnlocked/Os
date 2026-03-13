"""
CORDIS API Service Launcher
Starts Flask API on port 8081
"""
import sys
import os

# Ensure proper imports
sys.path.insert(0, os.path.dirname(__file__))

from api.cordis_service import app

if __name__ == "__main__":
    print("Starting CORDIS API Service...")
    print("Endpoint: http://127.0.0.1:8081")
    print("")
    app.run(host="127.0.0.1", port=8081, debug=False)
