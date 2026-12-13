#!/usr/bin/env bash
# Run after the Agent Workflow label parser is deployed to the default branch.
# Existing class labels are renamed in place so their issue/PR associations stay.
set -euo pipefail

LABELS=$(gh label list --limit 1000 --json name)

label_exists() {
  jq -e --arg name "$1" 'any(.[]; .name == $name)' <<< "$LABELS" >/dev/null
}

rename_or_create() {
  local old="$1" name="$2" color="$3" description="$4"
  if label_exists "$old"; then
    if label_exists "$name"; then
      echo "Both $old and $name exist; resolve the duplicate labels before migration." >&2
      return 1
    fi
    gh label edit "$old" --name "$name" --color "$color" --description "$description"
    echo "Renamed $old to $name"
  elif label_exists "$name"; then
    gh label edit "$name" --color "$color" --description "$description"
    echo "Updated $name"
  else
    gh label create "$name" --color "$color" --description "$description"
    echo "Created $name"
  fi
  LABELS=$(gh label list --limit 1000 --json name)
}

ensure_label() {
  local name="$1" color="$2" description="$3"
  if label_exists "$name"; then
    gh label edit "$name" --color "$color" --description "$description"
    echo "Updated $name"
  else
    gh label create "$name" --color "$color" --description "$description"
    echo "Created $name"
  fi
  LABELS=$(gh label list --limit 1000 --json name)
}

rename_or_create "class:0" "Agent Workflow:0" "0E8A16" "Agent proceeds autonomously; full suite must pass"
rename_or_create "class:1" "Agent Workflow:1" "FBCA04" "Agent proceeds with evidence; draft PR includes before/after test results"
rename_or_create "class:2" "Agent Workflow:2" "F9D0C4" "Agent pauses and requests clarification"
rename_or_create "class:3" "Agent Workflow:3" "D93F0B" "Agent pauses for maintainer decision; DECISION REQUEST and human:approved required"
rename_or_create "class:4" "Agent Workflow:4" "B60205" "Agent must not proceed; a human authors and opens the PR"
ensure_label "human:approved" "0E8A16" "Maintainer approval after DECISION REQUEST"