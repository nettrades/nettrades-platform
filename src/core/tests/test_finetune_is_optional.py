"""The fine-tuning service starts only with --with-finetune.

Its image is made for NVIDIA GPUs and is many gigabytes. `docker compose up`
starts a service that is named, whatever its profile.
"""

from __future__ import annotations

import re

from conftest import REPO

DEPLOY = (REPO / "scripts" / "phase-deploy.sh").read_text(encoding="utf-8")


def test_started_in_one_place_and_only_on_request():
    starts = [
        m.start()
        for m in re.finditer(r"^[^#\n]*\bup\b[^\n]*self-improving", DEPLOY, re.M)
    ]
    assert len(starts) == 1
    before = DEPLOY[: starts[0]]
    asked = before.rindex('if [[ "${WITH_FINETUNE:-false}" == "true" ]]; then')
    assert "\n    fi\n" not in before[asked:]
