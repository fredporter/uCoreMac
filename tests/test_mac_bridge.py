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


if __name__ == "__main__":
    unittest.main()
