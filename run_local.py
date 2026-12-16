"""Localhost launcher script.

Run this script to start the server:
    python run_local.py
"""

import os
import uvicorn

if __name__ == "__main__":
    os.environ.setdefault("ALLOW_DEV_HEADER_AUTH", "true")
    print("================================================================")
    print("Starting AI Repository Validation Platform on Localhost...")
    print("Student & Reviewer Portal : http://127.0.0.1:8000/")
    print("Interactive Swagger UI    : http://127.0.0.1:8000/docs")
    print("Health Check              : http://127.0.0.1:8000/health")
    print("================================================================")
    uvicorn.run("src.api.main:app", host="127.0.0.1", port=8000, reload=True)
