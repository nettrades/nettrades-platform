#!/usr/bin/env bash
# shellcheck shell=bash
# odoo-modules.sh — which Odoo modules a Coordinator installs (ADR-039 §6).
#
# Sourced by install-modules.sh (what it installs), phase-scale.sh and
# verify-deployment.sh (what it checks). src/core/tests/
# test_odoo_default_modules.py checks the lists against the manifests.
#
# Default: what the platform needs today, in dependency order.
#   nettrades_gpu_admin stays: besides the parked marketplace models it
#   holds NODE registration (gpu.registration.token, /api/v1/gpu/register),
#   which the GPU-worker installer uses until the Go daemon takes it over
#   (#322) — the "parity before removal" rule of ADR-043.
# Parked: Odoo prototypes frozen as reference (ADR-039 §6); installed only
#   with --with-parked (WITH_PARKED=true) or by name with --modules=.
# Retired: never installed (nettrades_bridge: routing is the Coordinator's).

export NETTRADES_DEFAULT_MODULES=(
    # Apexive llm service module: the "Service" choices on llm.provider
    # (llama.cpp and vLLM speak the OpenAI protocol).
    llm_openai
    nettrades_core
    nettrades_queue
    nettrades_notifications
    nettrades_llm_config
    nettrades_gpu_admin
    nettrades_wireguard
    nettrades_onboarding
)

export NETTRADES_PARKED_MODULES=(
    nettrades_good_answer
    nettrades_ask_someone
    nettrades_fairness
    nettrades_data_collection
    nettrades_self_improving
)

export NETTRADES_RETIRED_MODULES=(
    nettrades_bridge
)

# nettrades_module_retired NAME: succeeds when NAME must never be installed.
nettrades_module_retired() {
    local m
    for m in "${NETTRADES_RETIRED_MODULES[@]}"; do
        [[ "$m" == "$1" ]] && return 0
    done
    return 1
}

# nettrades_module_states MODULE...: a line "name|state" for every one of them
# that Odoo's database knows. Returns 1 when the database gives no answer. Run
# it in the folder of docker-compose.yaml.
nettrades_module_states() {
    local IFS=,
    timeout 30 docker compose exec -T postgres psql -qtAX -U odoo -d odoo \
        -v ON_ERROR_STOP=1 -v names="$*" <<'SQL'
SELECT name, state FROM ir_module_module WHERE name = ANY (string_to_array(:'names', ','));
SQL
}
