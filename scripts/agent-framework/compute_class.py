#!/usr/bin/env python3
"""Single source of truth for PR class computation.

Reads changed file paths from stdin (one per line), prints the class (0-4).

Called by:
  - .github/workflows/agent-guard.yml
  - .github/workflows/pr-guide.yml

Uses regex (not fnmatch) so `src/core/app.py` matches class 3 patterns
correctly — the fnmatch `**` bug that silently classified app.py as
class 1 is fixed here.
"""

import re
import sys

CLASS4 = [
    # The agent constitution (#94): it sets the rules agents follow, so a
    # change to it is authored and opened by a human, like the documents below.
    re.compile(r"^AGENTS\.md$"),
    re.compile(r"^DECISIONS\.md$"),
    re.compile(r"^ETHICAL-STATEMENT\.md$"),
    re.compile(r"^LEGAL/"),
]

CLASS3 = [
    re.compile(r"^src/core/[^/]+\.py$"),  # top-level: app.py, supervisor.py, ...
    re.compile(r"^src/core/.+/.+\.py$"),  # submodules: agents/, tools/, ...
    re.compile(r"^\.github/workflows/"),
    re.compile(r"^src/core/requirements\.txt$"),
    re.compile(r"^requirements/.+\.in$"),
    re.compile(r"^deploy/docker/init-infra\.sql$"),
    re.compile(r"^deploy/docker/migrations/"),
    re.compile(r"^src/mcp/"),
    # Node daemon (AGENT-DECISION-WORKFLOW.md: "Node daemon change",
    # ships to every Node). Was missing, so daemon PRs computed as class 1.
    re.compile(r"^nettrades-node/"),
    # The Coordinator's updater: installs releases on the host.
    re.compile(r"^nettrades-updater/"),
    # The Connector Gateway: it alone holds the credentials of the
    # organisation's business systems (#267).
    re.compile(r"^nettrades-connectors/"),
    # The document reader: it opens files that anybody may have made (#281).
    re.compile(r"^nettrades-reader/"),
    # Launcher process / IPC / packaging surface: spawns the daemon, holds
    # the API token, runs elevated installs, declares dependencies.
    re.compile(r"^launcher/(main|preload|node-daemon)\.js$"),
    # Everything else the Launcher ships runs in the same app, which holds
    # the NODE's token and installs updates; update-signing-key.js decides
    # which Linux updates are trusted (#231). Styles, the README and tests
    # (launcher/test/, launcher/test-e2e/) stay class 1.
    re.compile(r"^launcher/((main|page)/)?[^/]+\.(js|html)$"),
    re.compile(r"^launcher/build-scripts/"),
    re.compile(r"^launcher/package(-lock)?\.json$"),
    re.compile(r"^launcher/node-runtime\.lock\.json$"),
    # What ships to every Node: the bundle builder picks the pinned
    # llama.cpp binary, the checker gates each bundle's libraries, and the
    # arm64 engine is built from source.
    re.compile(r"^scripts/build-node-bundle\.sh$"),
    re.compile(r"^scripts/check-node-bundle\.py$"),
    re.compile(r"^scripts/build-llama-arm64\.sh$"),
    # Windows installer tooling: install-node.ps1 sets the service token
    # ACL and removes firewall rules; the others fetch/build the WireGuard
    # DLLs and prepare the NSIS service payload.
    re.compile(r"^scripts/windows/"),
    # Scripts that make keys, secrets or certificates; that install as root
    # or change servers; or that back up, restore or recover data (#231).
    re.compile(
        r"^scripts/(init-openbao|init-node-tls|ensure-session-secret"
        r"|make-update-signing-key|sign-update-metadata)\.sh$"
    ),
    re.compile(
        r"^scripts/(nettrades-setup|phase-[a-z-]+|install-node|install-spoke"
        r"|create-join-token|configure-hub-for-spokes|add-wireguard-user)\.sh$"
    ),
    re.compile(r"^scripts/(backup|restore|recover-hub)\.sh$"),
    # Deployment: published ports and mounted secrets, and the web UI's
    # sign-in and sessions (#231).
    re.compile(r"^deploy/docker/docker-compose[^/]*\.ya?ml$"),
    re.compile(r"^deploy/docker/nettrades-ui/app/"),
    # The .deb afterInstall hook (launcher/scripts/postinstall.sh) runs as
    # root under dpkg on every Linux install.
    re.compile(r"^launcher/scripts/"),
    # The guard's own classifier and the agent-governance documents: a change
    # here changes what every later PR is allowed to do.
    re.compile(r"^scripts/agent-framework/"),
    re.compile(r"^\.github/AGENT-[A-Z-]+\.md$"),
    re.compile(r"^\.github/change-risk-map\.yml$"),
]

DOC_PREFIXES = ("docs/", "README")
DOC_FILES = ("CODEOWNERS",)
TEST_PREFIX = "src/core/tests/"


def compute_class(files):
    files = [f for f in files if f]
    if not files:
        return 1

    if any(p.match(f) for f in files for p in CLASS4):
        return 4

    non_test = [f for f in files if not f.startswith(TEST_PREFIX)]
    if any(p.match(f) for f in non_test for p in CLASS3):
        return 3

    if all(f.startswith(DOC_PREFIXES) or f in DOC_FILES for f in files):
        return 0

    return 1


if __name__ == "__main__":
    files = [line.strip() for line in sys.stdin if line.strip()]
    print(compute_class(files))
