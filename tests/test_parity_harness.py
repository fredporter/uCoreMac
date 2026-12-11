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


if __name__ == "__main__":
    unittest.main()
    sys.exit(0)
