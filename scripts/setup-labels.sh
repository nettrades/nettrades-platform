#!/usr/bin/env bash
# One-time: create the class and approval labels.
# Idempotent — safe to re-run.
set -euo pipefail

create() {
  gh label create "$1" --color "$2" --description "$3" 2>/dev/null \
    && echo "✓ Created $1" \
    || echo "· $1 already exists"
}

create "class:0" "0E8A16" "Docs-only change"
create "class:1" "FBCA04" "Autonomous candidate"
create "class:2" "F9D0C4" "Elevated (reserved)"
create "class:3" "D93F0B" "Needs DECISION REQUEST + human:approved"
create "class:4" "B60205" "Human-only governance/legal"
create "human:approved" "0E8A16" "Maintainer approval after DECISION REQUEST"