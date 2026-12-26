"""The platform runs without Odoo (#269, ADR-043).

An organisation may still connect its own Odoo as a business system. That is
the Connector Gateway's work (nettrades-connectors), and an administrator sets
it up. Everything else here is checked to have no part of Odoo: no container,
no setting, no account and no call.
"""

import re
import subprocess

import pytest
import yaml

from conftest import REPO

COMPOSE = REPO / "deploy" / "docker" / "docker-compose.yaml"

# Where the word may stand, and why. Everything else that is delivered or run
# is searched.
MAY_NAME_ODOO = {
    # A business system that an administrator connects
    "nettrades-connectors/": "the connector itself",
    "launcher/connections-admin.js": "how to make a key for it",
    # An installation that had Odoo before
    "scripts/phase-deploy.sh": "removes its container; --reset-data its volume",
    "scripts/destroy-rebuild.sh": "deletes its volume",
    "scripts/verify-deployment.sh": "checks that it is gone",
    "scripts/lib/doctor-hints.sh": "what to do when it isn't",
    "scripts/nettrades-setup.sh": "why there is no Phase 4",
    # The record of tests that went with Odoo. Only the check of the tests reads it
    "scripts/testing/accepted-test-changes.yml": "why those tests were replaced",
    # Migrations are never changed after their release (ADR-041)
    "deploy/docker/migrations/": "tables that were copied from there once",
    # Comments that say where something came from
    "src/core/": "comments, see test_no_code_of_the_coordinator_knows_odoo",
}
# The name of PostgreSQL's administrator, from the time when Odoo made it.
ADMINISTRATOR = re.compile(
    r"-U odoo\b|POSTGRES_USER: odoo|//odoo:|ALTER ROLE odoo|user=odoo"
    r"|DB_USER[^\n]*odoo|\bOWNER odoo\b"
)


def _tracked(*folders):
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", *folders],
        cwd=REPO, capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return [f for f in out.splitlines() if (REPO / f).is_file()]


def test_nothing_that_is_delivered_or_run_knows_odoo():
    found = []
    for name in _tracked("deploy/docker", "scripts", "launcher", "src", "nettrades-*"):
        if name.startswith((*MAY_NAME_ODOO, "launcher/test", "src/core/tests/")):
            continue
        if name.startswith("scripts/agent-framework/test_"):
            continue
        try:
            text = (REPO / name).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # a picture
        for number, line in enumerate(text.splitlines(), 1):
            if re.search("odoo", ADMINISTRATOR.sub("", line), re.IGNORECASE):
                found.append(f"{name}:{number}: {line.strip()[:90]}")
    assert found == []


def test_every_exception_is_still_needed():
    for name in MAY_NAME_ODOO:
        files = _tracked(name)
        assert files, name
        assert any(
            "odoo" in (REPO / f).read_text(encoding="utf-8", errors="ignore").lower()
            for f in files
        ), name


def test_no_code_of_the_coordinator_knows_odoo():
    """No setting, address or module name: comments and the texts that a model
    reads may still explain."""
    import ast

    found = []
    for name in _tracked("src/core/*.py"):
        if name.startswith("src/core/tests/"):
            continue
        tree = ast.parse((REPO / name).read_text(encoding="utf-8"))
        docs = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
        }  # fmt: skip
        for node in ast.walk(tree):
            words = [
                getattr(node, "id", None),
                getattr(node, "attr", None),
                getattr(node, "module", None),
                getattr(node, "arg", None),
            ]
            words += [a.name for a in getattr(node, "names", []) if hasattr(a, "name")]
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                words.append(None if id(node) in docs else node.value)
            if any(re.search("odoo", str(w), re.I) for w in words if w):
                found.append(f"{name}:{node.lineno}")
    assert found == []


def test_the_settings_that_only_odoo_needed_are_gone():
    """A setting that nothing reads makes people think that it does something."""
    old = re.compile(
        r"\b(ODOO_\w+|USE_ODOO\w*|PROXY_API_KEY|ENTERPRISE_BACKEND|NETTRADES_SERVICE_\w+"
        r"|RUNTIME_ODOO|RUNTIME_SELF_IMPROVING|DB_MANAGER_UI_PASSWORD"
        r"|THRESHOLD_EPISODES|THRESHOLD_QUALITY|FINE_TUNE_\w+|(?:SF|SAP|ORACLE)_\w+)\b"
    )
    found = []
    for name in _tracked("deploy/docker", "deploy/kubernetes/.env.example", "scripts", "src", "launcher"):  # fmt: skip
        # verify-deployment.sh looks for them; a released migration never changes.
        if "test" in name or "/migrations/" in name or "verify-dep" in name:
            continue
        text = (REPO / name).read_text(encoding="utf-8", errors="ignore")
        found += [f"{name}: {m}" for m in sorted(set(old.findall(text)))]
    assert found == []


@pytest.mark.parametrize(
    "overlay", sorted(p.name for p in COMPOSE.parent.glob("docker-compose*.yaml"))
)
def test_compose_starts_no_odoo_and_nothing_that_belonged_to_it(overlay):
    config = yaml.safe_load((COMPOSE.parent / overlay).read_text()) or {}
    services = config.get("services") or {}
    assert not {"odoo", "odoo-proxy", "self-improving"} & set(services)
    for name, service in services.items():
        about = {k: v for k, v in service.items() if k in ("image", "build", "volumes")}
        assert "odoo" not in str(about).lower(), name
        assert "8069" not in str(service.get("ports", "")), name
    assert "odoo_data" not in (config.get("volumes") or {})


def test_no_code_writes_into_odoos_tables():
    """What an organisation's own Odoo keeps is changed by nobody here."""
    sql = re.compile(
        r"(UPDATE|INSERT\s+INTO|DELETE\s+FROM)\s+(res|ir|crm|hr)_\w+", re.I
    )
    names = [n for n in _tracked("scripts", "launcher", "src", "nettrades-connectors")
             if n.endswith((".sh", ".js", ".py", ".sql")) and "/test" not in n]  # fmt: skip
    assert len(names) > 200
    assert [n for n in names if sql.search((REPO / n).read_text("utf-8"))] == []


def test_the_add_ons_that_are_still_here_name_no_account():
    """odoo-modules/ stays in the repository until it is archived. A fallback to
    Odoo's superuser or administrator must not come back with a copy of it."""
    defaulted = re.compile(
        r"getenv\(\s*[\"']ODOO_(USER|PASSWORD)[\"']\s*,(?!\s*[\"'][\"']\s*\))"
    )
    found = [
        n
        for n in _tracked("odoo-modules")
        if n.endswith(".py") and defaulted.search((REPO / n).read_text("utf-8"))
    ]
    assert found == []
