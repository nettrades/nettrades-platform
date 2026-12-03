# =============================================================================
# FILE: src/core/auth.py
# PURPOSE: One auth dependency for the whole app. Replaces the per-route
#          checks that left /threads, /runs, /nodes, /tokens open.
# =============================================================================
import hmac
import os
from fastapi import Header, HTTPException

async def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    api_key = os.environ.get("LANGGRAPH_API_KEY", "")
    if not api_key:
        raise HTTPException(status_code=503, detail="API key not configured")
    if not x_api_key or not hmac.compare_digest(x_api_key, api_key):
        raise HTTPException(status_code=401, detail="Unauthorized")