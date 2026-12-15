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

    def test_node_daemon_is_class3(self):
        for f in [
            "nettrades-netsvc/main.go",
            "nettrades-netsvc/internal/api/api.go",
            "nettrades-netsvc/go.mod",
            "nettrades-netsvc/internal/secrets/testdata/contract.json",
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
            "scripts/windows/install-netsvc.ps1",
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
        # Only the process/IPC/packaging surface is class 3; ^launcher/ is not
        # broadened in this change (modules.js, compose-gpu.js, index.html are
        # a separate decision).
        for f in [
            "launcher/styles.css",
            "launcher/README.md",
            "launcher/test/node-daemon.test.js",
            "launcher/modules.js",
            "launcher/compose-gpu.js",
            "launcher/index.html",
        ]:
            self.assertEqual(self.c(f), 1, f)

    def test_governance_is_class3(self):
        self.assertEqual(self.c("scripts/agent-framework/compute_class.py"), 3)
        self.assertEqual(self.c(".github/AGENT-DECISION-WORKFLOW.md"), 3)
        self.assertEqual(self.c(".github/workflows/tests.yml"), 3)

    def test_existing_rules_unchanged(self):
        self.assertEqual(self.c("src/core/app.py"), 3)
        self.assertEqual(self.c("src/core/agents/x.py"), 3)
        self.assertEqual(self.c("src/core/tests/test_x.py"), 1)
        self.assertEqual(self.c("docs/developer/node-architecture.md"), 0)
        self.assertEqual(self.c("README.md", "AGENTS.md"), 0)
        # Was class 1; the bundle builder decides what ships to every Node.
        self.assertEqual(self.c("scripts/build-node-bundle.sh"), 3)
        # Read-only health check (header: "without changing state"): stays class 1.
        self.assertEqual(self.c("scripts/verify-deployment.sh"), 1)
        self.assertEqual(self.c(), 1)


if __name__ == "__main__":
    unittest.main()
