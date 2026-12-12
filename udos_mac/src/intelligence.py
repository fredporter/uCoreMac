"""Apple Intelligence capture bridge for uCoreMac.

Provides scoped capture from macOS Shortcuts / Apple Intelligence into uCore
via uFlow receipts. Follows the SnackMachine Apple Intelligence bridge plan:
typed or dictated text is reviewed by the user before submission to a
profile-approved Vault destination.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

log = logging.getLogger("udos_mac.intelligence")


@dataclass
class CaptureRequest:
    """A user-reviewed capture request from Shortcuts / Apple Intelligence."""

    request_id: str
    text: str
    destination: str
    profile_id: str
    created_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )
    status: str = "pending_review"


@dataclass
class CaptureReceipt:
    """Receipt returned after a successful capture."""

    request_id: str
    run_id: str
    status: str
    file_path: str
    created_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )


class AppleIntelligenceBridge:
    """Bridge between Apple Intelligence/Shortcuts capture and uCore uFlow.

    The bridge does NOT choose actions, destinations, execution parameters,
    or grants. Apple model output is plain text with no authority to act.
    All submissions require explicit user review before being written.
    """

    def __init__(self) -> None:
        self._pending: dict[str, CaptureRequest] = {}

    def propose_capture(
        self,
        text: str,
        destination: str,
        profile_id: str,
    ) -> CaptureRequest:
        """Create a pending capture request for user review.

        Does not write anything. Returns a request the user must approve
        before submission.
        """
        if not text or not text.strip():
            raise ValueError("Capture text is required")
        if not destination or not destination.strip():
            raise ValueError("Capture destination is required")
        if not profile_id or not profile_id.strip():
            raise ValueError("Capture profile is required")
        if len(text) > 4096:
            raise ValueError("Capture text exceeds 4096 character limit")

        request_id = f"cap-{uuid.uuid4().hex[:12]}"
        request = CaptureRequest(
            request_id=request_id,
            text=text,
            destination=destination,
            profile_id=profile_id,
        )
        self._pending[request_id] = request
        log.info(
            "Proposed capture %s: %d chars to %s for profile %s",
            request_id,
            len(text),
            destination,
            profile_id,
        )
        return request

    def approve_capture(self, request_id: str) -> CaptureRequest:
        """Mark a pending capture request as approved by the user."""
        request = self._pending.get(request_id)
        if request is None:
            raise KeyError(f"Unknown capture request: {request_id}")
        if request.status != "pending_review":
            raise ValueError(
                f"Capture request {request_id} is not pending review (status: {request.status})"
            )
        request.status = "approved"
        return request

    def submit_capture(
        self,
        request_id: str,
        run_id: str,
        file_path: str,
    ) -> CaptureReceipt:
        """Record a completed capture submission.

        Call only after the uCore service has written the file to Vault
        and returned a uFlow run ID.
        """
        if not run_id or not str(run_id).strip():
            raise ValueError("Capture run ID is required")
        if not file_path or not str(file_path).strip():
            raise ValueError("Capture file path is required")
        request = self._pending.get(request_id)
        if request is None:
            raise KeyError(f"Unknown capture request: {request_id}")
        if request.status != "approved":
            raise ValueError(
                f"Capture request {request_id} is not approved (status: {request.status})"
            )

        request.status = "submitted"
        receipt = CaptureReceipt(
            request_id=request_id,
            run_id=run_id,
            status="submitted",
            file_path=file_path,
        )
        log.info(
            "Capture %s submitted: run=%s file=%s",
            request_id,
            run_id,
            file_path,
        )
        return receipt

    def reject_capture(self, request_id: str, reason: str = "") -> CaptureRequest:
        """Reject a pending capture request."""
        request = self._pending.get(request_id)
        if request is None:
            raise KeyError(f"Unknown capture request: {request_id}")
        if request.status != "pending_review":
            raise ValueError(
                f"Capture request {request_id} is not pending review (status: {request.status})"
            )
        request.status = "rejected"
        log.info("Capture %s rejected: %s", request_id, reason)
        return request

    def get_pending(self, request_id: str) -> CaptureRequest | None:
        """Return a pending capture request by ID, or None."""
        return self._pending.get(request_id)
