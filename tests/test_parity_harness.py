"""Parity harness contract tests (no live calls).

The harness must skip cleanly unless UDOS_MAC_LIVE=1, reject evidence
paths outside the repo, and mirror the service bounded-execution ceilings.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify_apple_parity.py"


def load_harness():
    spec = importlib.util.spec_from_file_location("verify_apple_parity", SCRIPT)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


class HarnessGateTests(unittest.TestCase):
    def test_skips_without_live_env(self):
        harness = load_harness()
        with mock.patch.dict(os.environ, {"UDOS_MAC_LIVE": "0"}), \
             mock.patch.object(harness.Client, "call", side_effect=AssertionError("network called")):
            self.assertEqual(harness.main(), 0)

    def test_skips_when_unset(self):
        harness = load_harness()
        env = {k: v for k, v in os.environ.items() if k != "UDOS_MAC_LIVE"}
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(harness.Client, "call", side_effect=AssertionError("network called")):
            self.assertEqual(harness.main(), 0)

    def test_disable_check_skips_without_env(self):
        # Default behaviour unchanged: no disable-check, no live -> skip.
        harness = load_harness()
        with mock.patch.dict(os.environ, {"UDOS_MAC_LIVE": "0"}), \
             mock.patch.object(harness.Client, "call", side_effect=AssertionError("network called")):
            self.assertEqual(harness.main(), 0)

    def test_evidence_outside_repo_refused(self):
        harness = load_harness()

        def fake_run_live(client, token):
            return {"token": token, "prefix": f"[uCoreMac-parity-{token}]", "steps": []}

        with mock.patch.dict(os.environ, {
            "UDOS_MAC_LIVE": "1",
            "UDOS_MAC_EVIDENCE": "/tmp/evil-evidence.md",
        }), mock.patch.object(harness, "run_live", side_effect=fake_run_live):
            self.assertEqual(harness.main(), 2)
        self.assertFalse(Path("/tmp/evil-evidence.md").exists())


class FakeClient:
    """Records calls; only GETs are ever expected from run_disable_check."""

    def __init__(self, statuses):
        self.statuses = statuses
        self.calls = []

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        return self.statuses.get(path, 404), {}


class DisableCheckTests(unittest.TestCase):
    ENABLED = {"/api/health": 200, "/api/host/capabilities": 200,
               "/api/mac/capabilities": 200, "/api/mac/files/monitor": 200}
    DISABLED = {"/api/health": 200, "/api/host/capabilities": 200,
                "/api/mac/capabilities": 404, "/api/mac/files/monitor": 404}

    def test_enabled_all_pass_and_get_only(self):
        harness = load_harness()
        client = FakeClient(self.ENABLED)
        result = harness.run_disable_check(client, "enabled")
        self.assertTrue(result["pass"])
        self.assertEqual([c[0] for c in client.calls], ["GET"] * 4)
        self.assertEqual(len(client.calls), 4)

    def test_disabled_all_pass(self):
        harness = load_harness()
        result = harness.run_disable_check(FakeClient(self.DISABLED), "disabled")
        self.assertTrue(result["pass"])

    def test_enabled_monitor_profile_gated_404_still_passes(self):
        harness = load_harness()
        statuses = dict(self.ENABLED, **{"/api/mac/files/monitor": 404})
        result = harness.run_disable_check(FakeClient(statuses), "enabled")
        self.assertTrue(result["pass"])
        monitor = [c for c in result["checks"] if c["path"] == "/api/mac/files/monitor"][0]
        self.assertEqual(monitor["expected"], "200 or 404 (profile-gated)")

    def test_disabled_but_mac_present_fails(self):
        harness = load_harness()
        result = harness.run_disable_check(FakeClient(self.ENABLED), "disabled")
        self.assertFalse(result["pass"])
        failed = [c["path"] for c in result["checks"] if not c["pass"]]
        self.assertIn("/api/mac/capabilities", failed)
        self.assertIn("/api/mac/files/monitor", failed)
        # Built-ins still pass — failure is extension-side, expected.
        passed = [c["path"] for c in result["checks"] if c["pass"]]
        self.assertIn("/api/health", passed)

    def test_invalid_expect_rejected(self):
        harness = load_harness()
        with self.assertRaises(ValueError):
            harness.run_disable_check(FakeClient(self.ENABLED), "sideways")

    def test_disable_check_default_evidence_is_not_parity_evidence(self):
        # The disable-check must never overwrite the hand-written parity
        # run log/checklist: its default evidence path is
        # docs/DISABLE_EVIDENCE.md, while live mode keeps PARITY_EVIDENCE.md.
        harness = load_harness()
        env = {k: v for k, v in os.environ.items()
               if k != "UDOS_MAC_EVIDENCE"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(harness._evidence_path(disable_check=True),
                             ROOT / "docs" / "DISABLE_EVIDENCE.md")
            self.assertEqual(harness._evidence_path(),
                             ROOT / "docs" / "PARITY_EVIDENCE.md")
            self.assertEqual(harness._evidence_path(disable_check=False),
                             ROOT / "docs" / "PARITY_EVIDENCE.md")

    def test_disable_check_run_never_alters_parity_evidence(self):
        # End-to-end: a disable-check run (default evidence location)
        # leaves docs/PARITY_EVIDENCE.md byte-identical.
        harness = load_harness()
        parity_before = (ROOT / "docs" / "PARITY_EVIDENCE.md").read_bytes()
        env = {k: v for k, v in os.environ.items()
               if k != "UDOS_MAC_EVIDENCE"}
        env["UDOS_MAC_DISABLE_CHECK"] = "1"
        env["UDOS_MAC_DISABLE_EXPECT"] = "enabled"
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(harness, "run_disable_check",
                               return_value={"mode": "disable-check",
                                             "expect": "enabled",
                                             "checks": [],
                                             "pass": True}):
            self.assertEqual(harness.main(), 0)
        try:
            self.assertEqual(
                (ROOT / "docs" / "PARITY_EVIDENCE.md").read_bytes(),
                parity_before)
            disable_evidence = ROOT / "docs" / "DISABLE_EVIDENCE.md"
            self.assertTrue(disable_evidence.exists())
            self.assertIn("disable-check evidence",
                          disable_evidence.read_text())
        finally:
            (ROOT / "docs" / "DISABLE_EVIDENCE.md").unlink(missing_ok=True)

    def test_disable_check_evidence_outside_repo_refused(self):
        harness = load_harness()
        with mock.patch.dict(os.environ, {
            "UDOS_MAC_DISABLE_CHECK": "1",
            "UDOS_MAC_EVIDENCE": "/tmp/evil-disable.md",
        }), mock.patch.object(harness, "run_disable_check",
                               return_value={"mode": "disable-check",
                                             "expect": "enabled",
                                             "checks": [], "pass": True}):
            self.assertEqual(harness.main(), 2)
        self.assertFalse(Path("/tmp/evil-disable.md").exists())

    def test_disable_check_main_writes_in_repo_evidence(self):
        harness = load_harness()
        import tempfile
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            evidence = Path(tmp) / "docs" / "DISABLE_EVIDENCE.md"
            with mock.patch.dict(os.environ, {
                "UDOS_MAC_DISABLE_CHECK": "1",
                "UDOS_MAC_DISABLE_EXPECT": "enabled",
                "UDOS_MAC_EVIDENCE": str(evidence),
            }), mock.patch.object(harness, "run_disable_check",
                                   return_value={"mode": "disable-check",
                                                 "expect": "enabled",
                                                 "checks": [
                                                     {"path": "/api/health",
                                                      "expected": "200",
                                                      "actual": 200,
                                                      "pass": True}],
                                                 "pass": True}):
                self.assertEqual(harness.main(), 0)
            text = evidence.read_text()
            self.assertIn("/api/health", text)
            self.assertIn("Result: PASS", text)


if __name__ == "__main__":
    unittest.main()
    sys.exit(0)
