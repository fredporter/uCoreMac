"""Tests for uCoreMac Apple Intelligence bridge."""

from __future__ import annotations

import unittest

from udos_mac.src.intelligence import AppleIntelligenceBridge


class TestAppleIntelligenceBridge(unittest.TestCase):
    def setUp(self) -> None:
        self.bridge = AppleIntelligenceBridge()

    def test_propose_and_approve_capture(self) -> None:
        req = self.bridge.propose_capture(
            text="Review the quarterly binder",
            destination="vault://notes/quarterly.md",
            profile_id="default",
        )
        self.assertEqual(req.status, "pending_review")
        self.assertEqual(req.text, "Review the quarterly binder")
        self.assertEqual(req.profile_id, "default")

        approved = self.bridge.approve_capture(req.request_id)
        self.assertEqual(approved.status, "approved")

    def test_submit_capture_requires_approval(self) -> None:
        req = self.bridge.propose_capture(
            text="Test capture",
            destination="vault://notes/test.md",
            profile_id="default",
        )
        with self.assertRaises(ValueError):
            self.bridge.submit_capture(
                req.request_id, run_id="run-1", file_path="vault://notes/test.md"
            )

    def test_reject_capture(self) -> None:
        req = self.bridge.propose_capture(
            text="Should be rejected",
            destination="vault://notes/rejected.md",
            profile_id="default",
        )
        rejected = self.bridge.reject_capture(req.request_id, reason="User declined")
        self.assertEqual(rejected.status, "rejected")

    def test_text_length_limit(self) -> None:
        with self.assertRaises(ValueError):
            self.bridge.propose_capture(
                text="x" * 4097,
                destination="vault://notes/long.md",
                profile_id="default",
            )

    def test_unknown_request_rejected(self) -> None:
        with self.assertRaises(KeyError):
            self.bridge.approve_capture("unknown-request-id")


class BridgeStateMachineTests(unittest.TestCase):
    """S5 characterization (+ CP2 guards). Bridge is orphaned: no route
    imports it; state is in-memory only (lost on restart)."""

    def setUp(self) -> None:
        self.bridge = AppleIntelligenceBridge()

    def _propose(self, **kw):
        defaults = {"text": "note", "destination": "vault://notes/a.md",
                    "profile_id": "default"}
        defaults.update(kw)
        return self.bridge.propose_capture(**defaults)

    def test_double_approve_rejected(self):
        req = self._propose()
        self.bridge.approve_capture(req.request_id)
        with self.assertRaises(ValueError):
            self.bridge.approve_capture(req.request_id)

    def test_reject_after_approve_rejected(self):
        req = self._propose()
        self.bridge.approve_capture(req.request_id)
        with self.assertRaises(ValueError):
            self.bridge.reject_capture(req.request_id)

    def test_reject_after_submit_rejected(self):
        req = self._propose()
        self.bridge.approve_capture(req.request_id)
        self.bridge.submit_capture(req.request_id, "run-1", "vault://notes/a.md")
        with self.assertRaises(ValueError):
            self.bridge.reject_capture(req.request_id)

    def test_submit_happy_path(self):
        req = self._propose()
        self.bridge.approve_capture(req.request_id)
        receipt = self.bridge.submit_capture(req.request_id, "run-9", "vault://notes/a.md")
        self.assertEqual((receipt.run_id, receipt.file_path), ("run-9", "vault://notes/a.md"))
        self.assertEqual(req.status, "submitted")

    def test_submit_trusts_caller_run_and_path_characterized(self):
        # Characterized: no destination/run matching against the request
        # yet. Per SnackMachine APPLE_INTELLIGENCE_BRIDGE.md the server
        # derives profile/destination/file_path and uFlow issues the
        # run_id; matching belongs to that future wiring (39e02), not
        # this in-memory bridge. Empty run_id/file_path are rejected.
        req = self._propose()
        self.bridge.approve_capture(req.request_id)
        receipt = self.bridge.submit_capture(
            req.request_id, run_id="any-run", file_path="vault://elsewhere/x.md")
        self.assertEqual(receipt.file_path, "vault://elsewhere/x.md")

    def test_submit_empty_run_or_path_rejected(self):
        req = self._propose()
        self.bridge.approve_capture(req.request_id)
        with self.assertRaises(ValueError):
            self.bridge.submit_capture(req.request_id, "", "vault://notes/a.md")
        with self.assertRaises(ValueError):
            self.bridge.submit_capture(req.request_id, "run-1", "  ")
        # Rejected submissions must not consume the approved request.
        self.assertEqual(req.status, "approved")

    def test_empty_text_rejected(self):
        with self.assertRaises(ValueError):
            self._propose(text="   ")

    def test_empty_destination_rejected(self):
        with self.assertRaises(ValueError):
            self._propose(destination="")

    def test_empty_profile_rejected(self):
        with self.assertRaises(ValueError):
            self._propose(profile_id="")

    def test_restart_loss_fresh_instance(self):
        req = self._propose()
        fresh = AppleIntelligenceBridge()
        self.assertIsNone(fresh.get_pending(req.request_id))
        with self.assertRaises(KeyError):
            fresh.approve_capture(req.request_id)

    def test_no_route_registers_bridge(self):
        import inspect
        from udos_mac.src import routes
        source = inspect.getsource(routes)
        self.assertNotIn("AppleIntelligenceBridge", source)
        self.assertNotIn("intelligence", source)


if __name__ == "__main__":
    unittest.main()
