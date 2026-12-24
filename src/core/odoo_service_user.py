# =============================================================================
# FILE: src/core/odoo_service_user.py
# =============================================================================
# PURPOSE:
#   The one Odoo account the Coordinator's own calls to Odoo use (#3).
#
#   scripts/configure-odoo-admin.sh creates `nettrades-service`, a user with
#   only the rights the control plane needs, and scripts/phase-deploy.sh
#   writes its id and password to .env as NETTRADES_SERVICE_UID and
#   NETTRADES_SERVICE_PASSWORD. docker-compose.yaml passes them to
#   langgraph-server and odoo-proxy as ODOO_USER and ODOO_PASSWORD, and
#   nothing else is passed there.
#
#   Every module that calls Odoo through the proxy's /jsonrpc reads its
#   credentials here, so there is no default account:
#     - service_credentials() returns (uid, password), or None when the
#       service user is not set;
#     - require_service_credentials() raises ServiceUserNotConfigured
#       instead, with a message that says what to run.
#   User ids 1 (Odoo's superuser, which skips every record rule) and 2 (the
#   administrator made when the database is created) are refused: the
#   service user is always created after them, so either id here means the
#   administrator's account was configured by mistake.
#
#   Odoo leaves the platform (ADR-043, #269); this module goes with it.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

import os
from typing import Optional, Tuple

# Odoo's superuser (1) and the administrator created with the database (2).
_ADMIN_UIDS = (1, 2)

NOT_CONFIGURED = (
    "the Odoo service user (nettrades-service) is not set up: run "
    "scripts/phase-deploy.sh, which creates it with "
    "configure-odoo-admin.sh and writes NETTRADES_SERVICE_UID and "
    "NETTRADES_SERVICE_PASSWORD to .env"
)


class ServiceUserNotConfigured(RuntimeError):
    """The service user's id or password is missing, or names an admin."""


def service_credentials() -> Optional[Tuple[int, str]]:
    """(uid, password) of the Odoo service user, or None if it is not set."""
    raw_uid = os.getenv("ODOO_USER", "").strip()
    password = os.getenv("ODOO_PASSWORD", "")
    if not raw_uid.isdigit() or not password:
        return None
    uid = int(raw_uid)
    if uid in _ADMIN_UIDS:
        return None
    return uid, password


def require_service_credentials() -> Tuple[int, str]:
    """(uid, password) of the Odoo service user; raises if it is not set."""
    creds = service_credentials()
    if creds is None:
        raise ServiceUserNotConfigured(NOT_CONFIGURED)
    return creds
