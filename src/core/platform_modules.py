# =============================================================================
# FILE: src/core/platform_modules.py
# PURPOSE:
#   Which optional parts of the platform are on (#589). The names are those of
#   deploy/docker/catalogue.json. `nettrades modules` changes the choice and
#   starts the services that read it again, so it never changes while they run.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
"""Which optional parts of the platform are on."""

import os


def on(name: str, env=os.environ) -> bool:
    """Whether this module is on. Without NETTRADES_MODULES, for example when
    a developer starts the program by hand, every module is."""
    names = env.get("NETTRADES_MODULES")
    return names is None or name in {n.strip() for n in names.split(",")}
