"""Odoo works in its own database only.

Without a database name, Odoo's cron runs on every database the odoo
PostgreSQL user owns, and connects to each to look for an Odoo install;
nettrades_infra and checkpoints among them, as a superuser. The control
plane's database is reached only by the roles meant for it
(verify-deployment.sh checks this). So the odoo service is started on the
odoo database alone, and its database list is off.
"""

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]


def test_the_odoo_service_is_started_on_its_own_database_only():
    compose = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())
    command = compose["services"]["odoo"].get("command") or []
    assert "--database=odoo" in command
    assert "--db-filter=^odoo$$" in command  # Compose turns $$ into $
    assert "--no-database-list" in command
    # The image's entrypoint passes options on to odoo when the first word
    # is an option; a first word that isn't would replace odoo itself.
    assert command[0].startswith("--")
