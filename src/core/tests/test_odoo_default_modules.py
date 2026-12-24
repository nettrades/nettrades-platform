"""The default Odoo install follows ADR-039 §6 (#320).

scripts/lib/odoo-modules.sh is the one list install-modules.sh,
phase-scale.sh and verify-deployment.sh use. These tests read it in bash
and check it against the module manifests.
"""

import ast
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
LIB = REPO / "scripts" / "lib" / "odoo-modules.sh"
MODULES = REPO / "odoo-modules"

PARKED = {
    "nettrades_good_answer",
    "nettrades_ask_someone",
    "nettrades_fairness",
    "nettrades_data_collection",
    "nettrades_self_improving",
}
RETIRED = {"nettrades_bridge"}


def _list(name):
    script = 'source "$1"; printf "%s\\n" "${' + name + '[@]}"'
    out = subprocess.run(
        ["bash", "-c", script, "x", str(LIB)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return out.split()


def _depends(module):
    path = MODULES / module / "__manifest__.py"
    if not path.exists():
        return None
    return ast.literal_eval(path.read_text()).get("depends", [])


def test_no_parked_or_retired_module_in_the_default_install():
    default = _list("NETTRADES_DEFAULT_MODULES")
    assert default, "the default list is empty"
    assert not set(default) & PARKED, set(default) & PARKED
    assert not set(default) & RETIRED, set(default) & RETIRED


def test_the_lists_name_exactly_the_parked_and_retired_modules():
    assert set(_list("NETTRADES_PARKED_MODULES")) == PARKED
    assert set(_list("NETTRADES_RETIRED_MODULES")) == RETIRED


def test_every_nettrades_module_is_in_exactly_one_list():
    on_disk = {
        p.name for p in MODULES.glob("nettrades_*") if (p / "__manifest__.py").exists()
    }
    lists = [
        set(_list("NETTRADES_DEFAULT_MODULES")),
        set(_list("NETTRADES_PARKED_MODULES")),
        set(_list("NETTRADES_RETIRED_MODULES")),
    ]
    named = set().union(*lists)
    assert on_disk - named == set(), "modules no list names"
    assert {
        m for m in named if m.startswith("nettrades_")
    } - on_disk == set(), "listed but missing"
    assert sum(len(x) for x in lists) == len(named), "a module is in two lists"


def test_dependencies_come_first_and_stay_in_the_install():
    default = _list("NETTRADES_DEFAULT_MODULES")
    full = default + _list("NETTRADES_PARKED_MODULES")
    for order, allowed in ((default, set(default)), (full, set(full))):
        for i, m in enumerate(order):
            deps = _depends(m)
            if deps is None:
                continue  # a third-party module (llm_openai)
            for d in deps:
                if d.startswith("nettrades_") or d in allowed:
                    assert d in allowed, "%s needs %s, which is not installed" % (m, d)
                    assert order.index(d) < i, "%s must come after %s" % (m, d)


def test_the_scripts_use_the_shared_list():
    for name in ("install-modules.sh", "phase-scale.sh", "verify-deployment.sh"):
        s = (REPO / "scripts" / name).read_text()
        assert 'source "$SCRIPT_DIR/lib/odoo-modules.sh"' in s, name
        assert "nettrades_bridge" not in s, name
    admin = (REPO / "scripts" / "configure-odoo-admin.sh").read_text()
    assert "nettrades_bridge" not in admin


def test_a_retired_module_is_refused_by_name():
    s = (REPO / "scripts" / "install-modules.sh").read_text()
    i = s.index('if [[ -n "$MODULES_LIST" ]]; then')
    assert "nettrades_module_retired" in s[i : i + 600]
    ok = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; nettrades_module_retired nettrades_bridge',
            "x",
            str(LIB),
        ]
    )
    no = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; nettrades_module_retired nettrades_core',
            "x",
            str(LIB),
        ]
    )
    assert ok.returncode == 0 and no.returncode == 1
