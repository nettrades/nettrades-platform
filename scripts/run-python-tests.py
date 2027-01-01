#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/run-python-tests.py
# PURPOSE:
#   Runs the Python tests in src/core/tests: all of them, or one part of
#   several. CI runs the parts at the same time, each on a computer of its own
#   (.github/workflows/tests.yml).
#
#   No test can be left out by accident. The parts are made from the test
#   files that are there, so a new file is in a part without being named
#   anywhere (src/core/tests/test_run_python_tests.py checks it). SECONDS only
#   says which files are slow, so that the parts take about equally long.
#
#   It always says how it went, in few lines: the details are in the log file.
#     all is well    what was skipped and why, the numbers, the slowest files
#     a test failed  the failures, as pytest reports them
#     too slow       ERROR, with the test that was running at the end
#
# USAGE:
#   scripts/run-python-tests.py            every test
#   scripts/run-python-tests.py 0 3        the first of three parts (0 to 2)
#   scripts/run-python-tests.py --list 3   which file is in which part
#
#   Exit code: 0 all passed, 1 a test failed or time ran out, 2 wrong use.
#   Anything else comes from pytest itself, for example 5: no tests found.
#
# WHAT IT NEEDS:
#   Python 3.12 with src/core/requirements.txt, requirements/requirements-dev.txt
#   and pytest-timeout. Some tests also need Docker (Keycloak, backups), the
#   OpenBao program `bao`, and PostgreSQL's `initdb` or NETTRADES_TEST_PG_DSN.
#   Without these they are skipped, and the end of the output says so: a run
#   with skipped tests isn't a complete one.
#
#   Two parts can also run at the same time on one computer. With
#   NETTRADES_TEST_PG_DSN, give each of them a PostgreSQL server of its own.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import os
import re
import signal
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

CORE = Path(__file__).resolve().parents[1] / "src" / "core"

# A part ends by itself after this many minutes, before the job's own limit:
# a job that is cut off says nothing about the reason.
LIMIT_MINUTES = 10

# Files that take longer than a few seconds, in seconds on GitHub's runners:
# copied from the end of a run's output ("Slowest files"). Every other file
# counts as OTHER seconds. Wrong numbers make the parts uneven, nothing else.
SECONDS = {
    "test_openbao_init.py": 422,
    "test_backup_restore.py": 225,
    "test_restore_carries_over.py": 213,
    "test_keycloak_integration.py": 92,
    "test_ai_router.py": 75,
    "test_grafana_sign_in.py": 74,
    "test_agents.py": 54,
    "test_model_console.py": 54,
    "test_other_coordinator.py": 51,
    "test_backup_console.py": 49,
    "test_inference_api.py": 48,
    "test_mail.py": 40,
    "test_reviews.py": 37,
    "test_jobs.py": 34,
    "test_conversation_access.py": 33,
    "test_files.py": 33,
    "test_providers.py": 32,
    "test_backups.py": 30,
    "test_conversation_rules.py": 30,
    "test_conversations.py": 29,
    "test_groups.py": 29,
    "test_mcp_server.py": 29,
    "test_model_store.py": 29,
    "test_assistants.py": 28,
    "test_model_rules.py": 28,
    "test_updates.py": 28,
    "test_connections.py": 27,
    "test_agent_packages.py": 26,
    "test_knowledge.py": 25,
    "test_projects.py": 24,
    "test_messages_api.py": 23,
    "test_open_views.py": 23,
    "test_service_console.py": 23,
    "test_cluster_routing.py": 22,
    "test_wireguard_console.py": 20,
    "test_service_accounts.py": 19,
    "test_agent_conversations.py": 18,
    "test_document_search.py": 18,
    "test_rpc_scheduler.py": 18,
    "test_application_keys.py": 16,
    "test_node_own_models.py": 16,
    "test_people.py": 16,
    "test_connected_changes.py": 15,
    "test_assistant_checks.py": 14,
    "test_memories.py": 14,
    "test_node_enrolment.py": 14,
    "test_people_admin.py": 13,
    "test_settings.py": 13,
    "test_first_page.py": 12,
    "test_joining.py": 12,
    "test_audit_chain.py": 11,
    "test_erasure.py": 11,
    "test_service_desk.py": 11,
    "test_key_files.py": 10,
    "test_db_roles.py": 9,
    "test_identity_access.py": 9,
    "test_identity_principals.py": 9,
    "test_responses_api.py": 9,
    "test_setup_questions.py": 9,
    "test_egress.py": 8,
    "test_inference_providers.py": 8,
    "test_mcp_systems.py": 8,
    "test_memory_in_chat.py": 8,
    "test_node_models.py": 8,
    "test_node_work.py": 8,
    "test_notifications.py": 8,
    "test_ratings.py": 8,
    "test_session_rating.py": 8,
    "test_workspaces.py": 8,
    "test_grounding.py": 7,
    "test_node_model_source.py": 7,
    "test_node_policy.py": 7,
    "test_operational_mode.py": 7,
    "test_rating_examples.py": 7,
    "test_tenancy.py": 7,
    "test_ui_access.py": 7,
    "test_changes.py": 6,
    "test_cluster_conversations.py": 6,
    "test_cluster_store.py": 6,
    "test_connected_tools.py": 6,
    "test_leavers.py": 6,
    "test_own_access.py": 6,
    "test_phase_env_prints_no_secret.py": 6,
    "test_alerts.py": 5,
    "test_connector_sql.py": 5,
    "test_fairness.py": 5,
    "test_keys_page.py": 5,
    "test_run_python_tests.py": 5,
    "test_schema_migrate.py": 5,
    "test_web_routes.py": 5,
    "test_agent_memory.py": 4,
    "test_ask_engine.py": 4,
    "test_chat_as_person.py": 4,
    "test_document_reader.py": 4,
    "test_modules.py": 4,
    "test_rpc_cluster_api.py": 4,
    "test_ui_documents_page.py": 4,
    "test_usage.py": 4,
    "test_wireguard_peers.py": 4,
    "test_working_hours.py": 4,
    "test_node_agent_tools.py": 3,
    "test_recent_sign_in.py": 3,
    "test_ui_chat.py": 3,
    "test_ui_first_page.py": 3,
    "test_ui_keys.py": 3,
    "test_ui_model_rules.py": 3,
    "test_ui_pages.py": 3,
}
OTHER = 1


def test_files(core: Path = CORE) -> list[str]:
    """Every test file, as pytest finds them, relative to src/core."""
    return sorted(
        p.relative_to(core).as_posix() for p in core.glob("tests/**/test_*.py")
    )


def split(files: list[str], parts: int) -> list[list[str]]:
    """The files in ``parts`` groups that take about equally long. The longest
    file is placed first, each one into the group with the least work."""

    def seconds(file: str) -> float:
        return SECONDS.get(file.rsplit("/", 1)[-1], OTHER)

    groups: list[list[str]] = [[] for _ in range(parts)]
    load = [0.0] * parts
    for file in sorted(files, key=lambda f: (-seconds(f), f)):
        k = load.index(min(load))
        groups[k].append(file)
        load[k] += seconds(file)
    return [sorted(g) for g in groups]


def slowest(report: Path, count: int = 6) -> str:
    """The files that took longest, with their seconds, from pytest's report."""
    seconds: Counter[str] = Counter()
    for case in ElementTree.parse(report).iter("testcase"):
        # "tests.test_a", or "tests.test_a.TestSomething" for a test in a class
        names = case.get("classname", "").split(".")
        file = next((n for n in names if n.startswith("test_")), names[-1])
        seconds[f"{file}.py"] += float(case.get("time", 0))
    return ", ".join(f"{file} {s:.0f}" for file, s in seconds.most_common(count))


def run(files: list[str], log: Path, minutes: float, core: Path = CORE) -> int:
    """Run the files with pytest. The log has everything; what is printed is
    what somebody needs who reads the job."""
    report = log.with_suffix(".xml")
    command = [
        sys.executable, "-m", "pytest", *files, "-v", "-rs", f"--junitxml={report}",
        "--timeout=60", "--timeout-method=signal", "-o", "faulthandler_timeout=90",
        "--cache-clear",
    ]  # fmt: skip
    env = {**os.environ, "PYTHONFAULTHANDLER": "1", "PYTHONUNBUFFERED": "1"}
    with log.open("wb") as out:
        # A session of its own, so that what the tests started ends with it.
        p = subprocess.Popen(
            command, cwd=core, env=env, stdout=out, stderr=out, start_new_session=True
        )
        try:
            code = p.wait(minutes * 60)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            if p.poll() is None:  # time ran out, or somebody pressed Ctrl+C
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
    text = log.read_text(encoding="utf-8", errors="replace")
    if code is None:
        lines = [line for line in text.splitlines() if line.strip()]
        print("\n".join(lines[-15:]))
        print(
            f"ERROR: not finished after {minutes:g} minutes."
            " The last line is the test that was running."
        )
        return 1
    if code:
        # From the first failure (or error) to the end, without the list of
        # every test before it.
        start = re.search(r"^=+ (FAILURES|ERRORS) =+$", text, re.M)
        print(text[start.start() :] if start else "\n".join(text.splitlines()[-100:]))
        return code
    start = re.search(r"^=+ short test summary", text, re.M)
    print(text[start.start() :].strip() if start else text.splitlines()[-1])
    print(f"Slowest files, in seconds: {slowest(report)}")
    return 0


def main(argv: list[str]) -> int:
    files = test_files()
    try:
        if argv[:1] == ["--list"]:
            for k, group in enumerate(split(files, int(argv[1]))):
                print(f"part {k}: {len(group)} files\n  " + "\n  ".join(group))
            return 0
        part, parts = (int(a) for a in argv) if argv else (0, 1)
        if not 0 <= part < parts:
            raise ValueError
    except (ValueError, IndexError):
        print("usage: run-python-tests.py [part parts | --list parts]", file=sys.stderr)
        return 2
    mine = split(files, parts)[part]
    log = Path(tempfile.gettempdir()) / f"python-tests-{part}.log"
    print(f"Part {part + 1} of {parts}: {len(mine)} of {len(files)} test files.")
    print(f"Everything they print is in {log}", flush=True)
    return run(mine, log, LIMIT_MINUTES)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
