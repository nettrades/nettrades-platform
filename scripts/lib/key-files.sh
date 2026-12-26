#!/bin/bash
# =============================================================================
# FILE: scripts/lib/key-files.sh
# PURPOSE:
#   Tells the Coordinator when a recovery kit was made and when the key files
#   last changed (#240), so that the administrator screen can remind.
#
#   nettrades_record_key_files <deploy/docker folder> [kit file]
#       Records the time of the newest change to the files a kit holds
#       (secrets/ and .env) and, with a kit, its time and SHA-256. It reads
#       the times from the files, so calling it twice records nothing twice,
#       and a call that failed is made good by the next one: backup.sh calls
#       it every night.
#       Returns 1 when it can't be recorded, for example because the
#       database isn't running yet. It prints nothing: the caller decides
#       whether that is worth a line.
#
#   What is sent: two times and the hash. Never a file's name, a key, the
#   passphrase or where the kit is.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

nettrades_record_key_files() {
    local docker_dir="$1" kit="${2:-}" changed="" kit_time="" kit_sha=""
    # The newest time below secrets/ and of .env, in seconds with a fraction.
    # A folder counts too: its time changes when a file is added or removed.
    changed="$(find "$docker_dir/secrets" "$docker_dir/.env" -printf '%T@\n' 2>/dev/null \
        | sort -n | tail -1)" || true
    if [[ -n "$kit" ]]; then
        kit_time="$(stat -c %.6Y "$kit")" || return 1
        kit_sha="$(sha256sum < "$kit")" || return 1
        kit_sha="${kit_sha%% *}"
    fi
    [[ -n "$changed$kit_time" ]] || return 0
    # Six decimals, as PostgreSQL keeps them, so the same time stays the same.
    changed="${changed:+$(LC_ALL=C printf '%.17s' "$changed")}"
    # psql fills :'name' in safely, as text. The time limit is for a database
    # that is there but doesn't answer.
    (cd "$docker_dir" && timeout 20 docker compose -f "$docker_dir/docker-compose.yaml" exec -T postgres \
        psql -X -q -U odoo -d nettrades_infra -v ON_ERROR_STOP=1 \
        -v changed="$changed" -v kit_time="$kit_time" -v kit_sha="$kit_sha") \
        >/dev/null 2>&1 <<'SQL' || return 1
INSERT INTO nettrades_key_file_event (event, happened_at)
SELECT 'keys_changed', to_timestamp(NULLIF(:'changed', '')::double precision)
 WHERE :'changed' <> '' AND NOT EXISTS (
    SELECT 1 FROM nettrades_key_file_event WHERE event = 'keys_changed'
       AND happened_at >= to_timestamp(NULLIF(:'changed', '')::double precision))
ON CONFLICT DO NOTHING;
INSERT INTO nettrades_key_file_event (event, happened_at, kit_sha256)
SELECT 'kit_created', to_timestamp(NULLIF(:'kit_time', '')::double precision), :'kit_sha'
 WHERE :'kit_time' <> ''
ON CONFLICT DO NOTHING;
SQL
}
