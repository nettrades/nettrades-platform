# scripts/docs/dump_openapi.py
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "src" / "core"

# app.py uses flat imports (`from supervisor import …`),
# so src/core must be importable as a top-level location too.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(CORE))

from src.core.app import app  # noqa: E402

json.dump(app.openapi(), sys.stdout, indent=2, sort_keys=True)
