"""Shared pytest setup.

The service uses bare imports (``from supervisor import ...``) because the
Docker image runs with ``src/core`` as the working directory.  Mirror that here
so the modules can be imported without installing a package.
"""
import os
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
REPO = CORE.parents[1]
for p in (str(CORE),):
    if p not in sys.path:
        sys.path.insert(0, p)

# Safe defaults for importing the app; individual tests override as needed.
os.environ.setdefault("LANGGRAPH_API_KEY", "test-service-key")
os.environ.setdefault("LANGGRAPH_HEARTBEAT_SECRET", "test-heartbeat-secret")
os.environ.setdefault("ODOO_API_KEY", "x")
os.environ.setdefault("PROXY_API_KEY", "y")
os.environ.setdefault("ENVIRONMENT", "production")
