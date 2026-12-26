#!/bin/bash
# =============================================================================
# FILE: scripts/lib/web-address.sh
# =============================================================================
# PURPOSE: The address at which people open NETTRADES (DOMAIN in .env) and the
#   e-mail address for its certificate (ADMIN_EMAIL). An installation asks for
#   nothing else that ends up in .env: everything else is generated.
#
#   nettrades_web_address ENV_FILE
#       Sets and exports DOMAIN and ADMIN_EMAIL. The first of these counts:
#         1. DOMAIN and ADMIN_EMAIL as they are (--domain=, or set by the caller)
#         2. what ENV_FILE already has
#         3. the person's answer
#         4. nettrades_default_address
#       With AUTO=true, or without a terminal, nobody is asked. Returns 1 when
#       the given DOMAIN is neither a name nor an IP address.
#   nettrades_ask_web_address DEFAULT
#       The question itself. Reads standard input and sets DOMAIN and, for a
#       public name, ADMIN_EMAIL. Enter takes DEFAULT.
#   nettrades_default_address
#       This computer's IP address in its network; on WSL localhost, because
#       WSL gets a new IP address after each restart, while Windows always
#       hands localhost on to WSL. Asks no other computer.
#   nettrades_public_name NAME
#       0 if a certificate authority on the internet can give a certificate for
#       NAME: a full domain name, not an IP address or a name that only exists
#       inside a network.
#
#   nettrades_id_host NAME
#       Where Keycloak's sign-in pages are: id.NAME for a public name. An IP
#       address and localhost have no names below them, and a name such as
#       nas.local that a device announces itself has none either, so there it
#       is NAME.
#   nettrades_save_web_address ENV_FILE
#       Writes DOMAIN, ADMIN_EMAIL and NETTRADES_ID_HOST into ENV_FILE. A
#       NETTRADES_ID_HOST below DOMAIN that somebody chose stays.
#
#   Sourced by nettrades-setup.sh, phase-env.sh and phase-deploy.sh, after
#   common.sh. Prints nothing from .env except these two values.
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

nettrades_default_address() {
    local ip=""
    if [[ "${PLATFORM:-$(detect_platform)}" == wsl ]]; then
        echo localhost
        return
    fi
    if command -v ip &>/dev/null; then
        # The address this computer uses towards other networks. The kernel
        # looks it up in its own routing table: nothing is sent.
        ip="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1)" || ip=""
    elif command -v ipconfig &>/dev/null; then # macOS
        ip="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null)" || ip=""
    fi
    echo "${ip:-localhost}"
}

nettrades_public_name() {
    local name
    name="$(tr '[:upper:]' '[:lower:]' <<< "$1")"
    [[ "$name" == *.* && ! "$name" =~ ^[0-9.]+$ ]] || return 1
    case ".$name" in
        *.local | *.lan | *.internal | *.home.arpa | *.localhost | *.test | *.example | *.invalid) return 1 ;;
    esac
}

nettrades_id_host() {
    if nettrades_public_name "$1"; then echo "id.$1"; else echo "$1"; fi
}

nettrades_save_web_address() {
    local env_file="$1" id_host key
    id_host="$(env_get NETTRADES_ID_HOST "$env_file")" || id_host=""
    [[ "$id_host" == *?."$DOMAIN" ]] || id_host="$(nettrades_id_host "$DOMAIN")"
    local -A values=([DOMAIN]="$DOMAIN" [ADMIN_EMAIL]="$ADMIN_EMAIL" [NETTRADES_ID_HOST]="$id_host")
    for key in DOMAIN ADMIN_EMAIL NETTRADES_ID_HOST; do
        [[ "$(env_get "$key" "$env_file" || true)" == "${values[$key]}" ]] \
            || safe_sed_replace "$env_file" "$key" "${values[$key]}"
    done
}

nettrades_ask_web_address() {
    local default="$1" answer hint=""
    [[ "$default" != localhost ]] || hint=" (on this computer)"
    echo ""
    echo "At which address will people open NETTRADES?"
    echo "  Press Enter for ${default}${hint}, or type a domain name"
    echo "  that leads to this computer, for example ai.example.org."
    DOMAIN=""
    for _ in 1 2 3; do
        read -rp "Address [${default}]: " answer || answer=""
        # People copy addresses from the browser: https://ai.example.org/
        answer="$(tr -d '[:space:]' <<< "$answer" | tr '[:upper:]' '[:lower:]')"
        answer="${answer#http://}"
        answer="${answer#https://}"
        answer="${answer%%/*}"
        if is_valid_domain_or_ip "${answer:=$default}"; then
            DOMAIN="$answer"
            break
        fi
        echo "'$answer' is not a domain name or an IP address."
    done
    if [[ -z "$DOMAIN" ]]; then
        DOMAIN="$default"
        echo "Using ${default}. You can change it later: DOMAIN in deploy/docker/.env."
    fi

    if nettrades_public_name "$DOMAIN" && [[ -z "${ADMIN_EMAIL:-}" ]]; then
        echo ""
        echo "$DOMAIN gets its certificate from Let's Encrypt, which registers an e-mail address."
        for _ in 1 2 3; do
            read -rp "E-mail address [admin@${DOMAIN}]: " answer || answer=""
            answer="$(tr -d '[:space:]' <<< "$answer")"
            if [[ "${answer:=admin@$DOMAIN}" =~ ^[^@\'\"]+@[^@\'\"]+\.[^@\'\"]+$ ]]; then
                ADMIN_EMAIL="$answer"
                break
            fi
            echo "'$answer' is not an e-mail address."
        done
    fi
}

nettrades_web_address() {
    local env_file="$1" value key
    # "changeit" stands in .env.example for a missing value, admin@localhost
    # for an address that nobody needed so far.
    for key in DOMAIN ADMIN_EMAIL; do
        value="${!key:-}"
        if [[ ! "$value" =~ ^(changeit|admin@localhost)?$ ]]; then continue; fi
        value="$(env_get "$key" "$env_file")" || value=""
        if [[ "$value" =~ ^(changeit|admin@localhost)$ ]]; then value=""; fi
        printf -v "$key" '%s' "$value"
    done

    if [[ -n "$DOMAIN" ]]; then
        if ! is_valid_domain_or_ip "$DOMAIN"; then
            log_error "'$DOMAIN' is not a domain name or an IP address."
            return 1
        fi
    elif [[ "${AUTO:-false}" != true && -t 0 ]]; then
        nettrades_ask_web_address "$(nettrades_default_address)"
    else
        DOMAIN="$(nettrades_default_address)"
    fi
    # Let's Encrypt refuses an address without a real domain, such as
    # admin@localhost. Without a public name nobody asks it for a certificate.
    if [[ -z "$ADMIN_EMAIL" ]]; then
        ADMIN_EMAIL="admin@localhost"
        if nettrades_public_name "$DOMAIN"; then ADMIN_EMAIL="admin@$DOMAIN"; fi
    fi
    export DOMAIN ADMIN_EMAIL
}
