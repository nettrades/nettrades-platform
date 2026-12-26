#!/usr/bin/env python3
"""Tests for compute_class.py. Run: python3 -m unittest scripts/agent-framework/test_compute_class.py"""

import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location(
    "compute_class", pathlib.Path(__file__).with_name("compute_class.py")
)
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)


class ComputeClassTest(unittest.TestCase):
    def c(self, *files):
        return cc.compute_class(list(files))

    def test_class4(self):
        self.assertEqual(self.c("DECISIONS.md"), 4)
        self.assertEqual(self.c("LEGAL/IP-AND-PATENTS.md", "README.md"), 4)
        self.assertEqual(self.c("ETHICAL-STATEMENT.md"), 4)

    def test_the_agent_constitution_is_class4(self):
        # #94: AGENTS.md sets the rules agents follow, so an agent never
        # changes it: a human authors and opens that PR.
        self.assertEqual(self.c("AGENTS.md"), 4)
        self.assertEqual(self.c("AGENTS.md", "docs/developer/index.md"), 4)
        self.assertEqual(self.c("src/core/tests/test_x.py", "AGENTS.md"), 4)
        # Only the file at the root: another file of that name is not it.
        self.assertEqual(self.c("docs/AGENTS.md"), 0)

    def test_node_daemon_is_class3(self):
        for f in [
            "nettrades-node/main.go",
            "nettrades-node/internal/api/api.go",
            "nettrades-node/go.mod",
            "nettrades-node/internal/secrets/testdata/contract.json",
        ]:
            self.assertEqual(self.c(f), 3, f)

    def test_the_coordinators_updater_is_class3(self):
        for f in ["nettrades-updater/main.go", "nettrades-updater/go.mod"]:
            self.assertEqual(self.c(f), 3, f)

    def test_connector_gateway_is_class3(self):
        for f in [
            "nettrades-connectors/Dockerfile",
            "nettrades-connectors/requirements.txt",
            "nettrades-connectors/gateway/access.py",
            "nettrades-connectors/adapters/odoo.py",
            "nettrades-reader/Dockerfile",
            "nettrades-reader/requirements.txt",
            "nettrades-reader/reader/child.py",
        ]:
            self.assertEqual(self.c(f), 3, f)

    def test_launcher_surface_is_class3(self):
        for f in [
            "launcher/main.js",
            "launcher/preload.js",
            "launcher/node-daemon.js",
            "launcher/package.json",
            "launcher/package-lock.json",
            "launcher/node-runtime.lock.json",
        ]:
            self.assertEqual(self.c(f), 3, f)
        self.assertEqual(self.c("launcher/styles.css"), 1)
        self.assertEqual(self.c("launcher/test/node-daemon.test.js"), 1)

    def test_node_build_and_install_tooling_is_class3(self):
        self.assertEqual(self.c("scripts/check-node-bundle.py"), 3)
        self.assertEqual(self.c("scripts/build-llama-arm64.sh"), 3)
        for f in [
            "scripts/windows/install-node.ps1",
            "scripts/windows/prepare-nsis-service.sh",
            "scripts/windows/fetch-wireguard-dlls.sh",
            "scripts/windows/build-wireguard-dlls.sh",
        ]:
            self.assertEqual(self.c(f), 3, f)
        # .deb afterInstall hook, run as root by dpkg.
        self.assertEqual(self.c("launcher/scripts/postinstall.sh"), 3)
        # Exact-name rules: similarly named files are not swept in.
        self.assertEqual(self.c("scripts/build-node-bundle.sh.bak"), 1)
        self.assertEqual(self.c("scripts/check-node-bundle.py.orig"), 1)

    def test_launcher_class1_exceptions_remain(self):
        # Styles, the README and the tests don't change what the app does.
        for f in [
            "launcher/styles.css",
            "launcher/README.md",
            "launcher/test/node-daemon.test.js",
            "launcher/test/page-source.js",
            "launcher/test-e2e/every-screen.js",
            "launcher/styles/base.css",
        ]:
            self.assertEqual(self.c(f), 1, f)

    def test_launcher_app_code_is_class3(self):
        # Every script and page the Launcher ships runs in an app that holds
        # the NODE's token and installs updates (#231).
        for f in [
            "launcher/page/start.js",
            "launcher/index.html",
            "launcher/page/services.js",
            "launcher/main/node.js",
            "launcher/app-keys.js",
            "launcher/ipc-validate.js",
            "launcher/selling-view.js",
            "launcher/main/coordinator.js",
            "launcher/coordinator-api.js",
            "launcher/updater.js",
            "launcher/update-signature.js",
            "launcher/update-signing-key.js",
            "launcher/build-scripts/verify-node-bundle.js",
        ]:
            self.assertEqual(self.c(f), 3, f)

    def test_key_install_and_data_scripts_are_class3(self):
        # Scripts that make keys, secrets or certificates, install as root,
        # or back up and restore data (#231).
        for f in [
            "scripts/init-openbao.sh",
            "scripts/init-node-tls.sh",
            "scripts/ensure-session-secret.sh",
            "scripts/make-update-signing-key.sh",
            "scripts/sign-update-metadata.sh",
            "scripts/nettrades-setup.sh",
            "scripts/phase-deploy.sh",
            "scripts/phase-system.sh",
            "scripts/install-node.sh",
            "scripts/install-spoke.sh",
            "scripts/create-join-token.sh",
            "scripts/add-wireguard-user.sh",
            "scripts/backup.sh",
            "scripts/restore.sh",
            "scripts/recover-hub.sh",
        ]:
            self.assertEqual(self.c(f), 3, f)
        self.assertEqual(self.c("scripts/verify-deployment.sh"), 1)

    def test_deployment_is_class3(self):
        # Published ports and mounted secrets, and the web UI's sign-in (#231).
        for f in [
            "deploy/docker/docker-compose.yaml",
            "deploy/docker/docker-compose.gpu.yaml",
            "deploy/docker/nettrades-ui/app/admin.py",
            "deploy/docker/nettrades-ui/app/main.py",
        ]:
            self.assertEqual(self.c(f), 3, f)

    def test_governance_is_class3(self):
        self.assertEqual(self.c("scripts/agent-framework/compute_class.py"), 3)
        self.assertEqual(self.c(".github/AGENT-DECISION-WORKFLOW.md"), 3)
        self.assertEqual(self.c(".github/workflows/tests.yml"), 3)

    def test_existing_rules_unchanged(self):
        self.assertEqual(self.c("src/core/app.py"), 3)
        self.assertEqual(self.c("src/core/agents/x.py"), 3)
        self.assertEqual(self.c("src/core/tests/test_x.py"), 1)
        self.assertEqual(self.c("docs/developer/node-architecture.md"), 0)
        self.assertEqual(self.c("README.md", "CODEOWNERS"), 0)
        # Was class 1; the bundle builder decides what ships to every Node.
        self.assertEqual(self.c("scripts/build-node-bundle.sh"), 3)
        # Read-only health check (header: "without changing state"): stays class 1.
        self.assertEqual(self.c("scripts/verify-deployment.sh"), 1)
        self.assertEqual(self.c(), 1)


if __name__ == "__main__":
    unittest.main()
