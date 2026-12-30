"""What has left the organisation, after everything else was tried.

Its name puts this file last: the tests before it have asked questions, read
documents, joined a NODE, restored a backup and more.

LOOK FOR: a new installation is in 100% Sovereign AI. Then nothing may have
gone outside, whatever the other tests did.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import pytest

pytestmark = pytest.mark.on_host


@pytest.mark.scenario("outside.nothing-left")
def test_nothing_has_left_in_sovereign_mode(target):
    said = target.service_api("GET", "/egress?days=1")
    assert said.status == 200, said.status
    said = said.json()
    if said["mode"]["allows"]["external"]:
        pytest.skip("an administrator has chosen a mode that lets requests out")
    assert said["outside"] == 0, said["targets"]


@pytest.mark.scenario("outside.no-way-out")
@pytest.mark.parametrize("name", ["postgres", "valkey", "openbao", "document-reader"])
def test_a_service_that_needs_no_internet_has_no_way_to_it(target, name):
    routes = target.run(
        "bash", "scripts/compose.sh", "exec", "-T", name, "cat", "/proc/net/route"
    ).stdout
    ways = [line.split() for line in routes.splitlines()[1:] if line.strip()]
    assert ways, "the container has no network at all"
    assert "00000000" not in [way[1] for way in ways], "it has a default route"
