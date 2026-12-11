#!/usr/bin/env bash
set -euo pipefail
CHECK=0
[[ "${1:-}" == "--check" ]] && CHECK=1

APP_PY=src/core/.venv/bin/python3
DOCS_RENDER=.venv-docs/bin/openapi2markdown

if [[ -x src/core/.venv/bin/python3 ]]; then
  APP_PY=src/core/.venv/bin/python3
else
  APP_PY=python3
fi

[[ -x "$APP_PY" ]]      || { echo "ERROR: missing src/core/.venv" >&2; exit 1; }
[[ -x "$DOCS_RENDER" ]] || {
  echo "ERROR: missing .venv-docs/bin/openapi2markdown" >&2
  echo "  python3 -m venv .venv-docs && .venv-docs/bin/pip install -r docs/requirements.txt" >&2
  exit 1
}

JSON_OUT=docs/developer/openapi.json
MD_OUT=docs/developer/openapi.md
TMP_JSON=$(mktemp); TMP_MD=$(mktemp)
trap 'rm -f "$TMP_JSON" "$TMP_MD"' EXIT

"$APP_PY" scripts/docs/dump_openapi.py > "$TMP_JSON"
"$APP_PY" -c 'import json,sys; json.load(open(sys.argv[1]))' "$TMP_JSON" \
  || { echo "ERROR: dump_openapi.py produced invalid JSON." >&2; exit 1; }

"$DOCS_RENDER" "$TMP_JSON" "$TMP_MD"

if [[ $CHECK -eq 1 ]]; then
  FAIL=0
  diff -u "$JSON_OUT" "$TMP_JSON" || { echo "ERROR: openapi.json is stale." >&2; FAIL=1; }
  diff -u "$MD_OUT"   "$TMP_MD"   || { echo "ERROR: openapi.md is stale."   >&2; FAIL=1; }
  exit "$FAIL"
else
  mv "$TMP_JSON" "$JSON_OUT"
  mv "$TMP_MD"   "$MD_OUT"
  echo "wrote: $JSON_OUT"
  echo "wrote: $MD_OUT"
fi

