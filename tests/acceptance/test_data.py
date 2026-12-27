"""People's data survives a backup and restore, and installing again.

LOOK FOR: the data, not the exit code of the script.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import re
import time
import uuid

import pytest
from target import ROOT

pytestmark = [pytest.mark.on_host, pytest.mark.changes_data]

ACCOUNTS = "/identity/service-accounts"


def _make(target):
    """A record, as an administrator would have made it."""
    name = f"acceptance {uuid.uuid4().hex[:12]}"
    assert target.service_api("POST", ACCOUNTS, {"name": name}).status == 201
    assert _exists(target, name)
    return name


def _exists(target, name) -> bool:
    for _ in range(60):  # the API begins again after a restore
        try:
            found = target.service_api("GET", f"{ACCOUNTS}?q={name.split()[1]}")
        except OSError:
            found = None
        if found and found.status == 200:
            return name in found.text
        time.sleep(3)
    pytest.fail("the Coordinator's API didn't come back within three minutes")


def _at_its_address(target) -> bool:
    """The proxy knows the API again a moment after the API itself answers."""
    for _ in range(40):
        if target.https("GET", "/api/nodes").status == 401:
            return True
        time.sleep(3)
    return False


@pytest.mark.scenario("data.backup-restore")
def test_a_restored_backup_brings_the_data_back(target):
    before = _make(target)
    made = target.run("bash", ROOT / "scripts" / "backup.sh", "--auto", timeout=1800)
    backup = re.findall(r"(/\S+/nettrades-backup-[\w.-]+\.tar\.gz)", made.stdout)[-1]
    later = _make(target)
    target.run("bash", ROOT / "scripts" / "restore.sh", backup, "--auto", timeout=1800)
    assert _exists(target, before), "the restore lost a record"
    # It is really the backup that is there now, not what was there before
    assert not _exists(target, later)
    assert _at_its_address(target), "other computers don't reach the API again"


@pytest.mark.scenario("data.install-again")
@pytest.mark.slow
def test_installing_again_with_force_keeps_the_data(target):
    name = _make(target)
    setup = ROOT / "scripts" / "nettrades-setup.sh"
    target.run(
        "bash", setup, "coordinator", "--phases=2", "--force", "--auto", timeout=5400
    )
    assert _exists(target, name), "installing again deleted a record"
    assert _at_its_address(target), "other computers don't reach the API again"
