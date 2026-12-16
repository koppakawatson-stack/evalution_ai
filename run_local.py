"""Localhost launcher script.

Run this script to start the server:
    python run_local.py

Or with reload:
    python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --reload
"""

import uvicorn

if __name__ == "__main__":
    print("================================================================")
    print("Starting AI Repository Validation Platform on Localhost...")
    print("Interactive Swagger UI : http://127.0.0.1:8000/docs")
    print("Alternative ReDoc UI   : http://127.0.0.1:8000/redoc")
    print("Health Check           : http://127.0.0.1:8000/health")
    print("================================================================")
    uvicorn.run("src.api.main:app", host="127.0.0.1", port=8000, reload=True)

