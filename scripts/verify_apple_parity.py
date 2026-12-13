#!/usr/bin/env python3
"""Gated live parity harness for uCoreMac (plan subtasks 1-6).

Skips unless ``UDOS_MAC_LIVE=1`` (no network/Apple calls otherwise).
Live mode talks HTTP to a running uCore instance and exercises, in plan
order: 2 round-trips, 3 permission-denial surface (TCC revocation itself
is a manual operator step; shapes are recorded verbatim), 4 bounded
execution, 5 Mail/Messages read-only intake (archive/flag only with
explicit per-call approval), 6 disabled-extension observation (unlinking
the manifest + restart is manual; see README checklist).

All test data is prefixed ``[uCoreMac-parity-<uuid8>]``. Notes/Reminders
have no delete API here, so test items remain for manual cleanup.

Env: UDOS_MAC_LIVE=1|0, UDOS_MAC_BASE_URL (default http://127.0.0.1:8484),
UDOS_MAC_SHORTCUT=<benign echo shortcut>, UDOS_MAC_MAIL_MESSAGE_ID=<id>
plus UDOS_MAC_MAIL_APPROVE=1 for destructive mail steps,
UDOS_MAC_EVIDENCE=<path in repo>, UDOS_MAC_TIMEOUT=20.

Disable-check mode (39e02 S3): ``UDOS_MAC_DISABLE_CHECK=1`` (implies
live) performs GET-only probes — ``/api/health``,
``/api/host/capabilities``, ``/api/mac/capabilities``,
``/api/mac/files/monitor`` — and prints expected-vs-actual for both
host states. ``UDOS_MAC_DISABLE_EXPECT`` selects the expected state:
``enabled`` (default) or ``disabled``. It makes no mutating or
Apple-launching calls (the capabilities probe is non-invasive by
design) and writes evidence only under the same in-repo guard. Its
default evidence path is ``docs/DISABLE_EVIDENCE.md`` — never the
hand-written ``docs/PARITY_EVIDENCE.md`` run log/checklist, which only
the live parity mode (``UDOS_MAC_LIVE=1``) overwrites.
Exit 0 = all expectations met, 1 = mismatch, 2 = evidence refused.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Client:
    def __init__(self, base_url: str, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def call(self, method: str, path: str, body=None):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(raw or "{}")
            except json.JSONDecodeError:
                return exc.code, {"ok": False, "error": raw}
        except Exception as exc:
            return 0, {"ok": False, "error": f"transport: {exc}"}


def _step(name, status, body, extra=None):
    step = {"step": name, "http_status": status,
            "ok": bool(body.get("ok")) if isinstance(body, dict) else False}
    if isinstance(body, dict):
        for key in ("error", "error_code"):
            if key in body:
                step[key] = body[key]
    if extra:
        step.update(extra)
    return step


def run_live(client: Client, token: str) -> dict:
    steps: list[dict] = []
    prefix = f"[uCoreMac-parity-{token}]"
    note_title = f"{prefix} Notes probe"
    list_name = "uCoreMac-parity"
    reminder_title = f"{prefix} Reminder probe"

    def probe(label):
        status, body = client.call("GET", "/api/mac/capabilities")
        caps = body.get("capabilities", {}) if isinstance(body, dict) else {}
        steps.append(_step(f"probe:{label}", status, body,
                           {"messages_capability": caps.get("messages")}))
        return body

    # Subtask 2: round-trips
    probe("initial")
    status, body = client.call("GET", "/api/mac/safari/active")
    steps.append(_step("safari:active", status, body,
                       {"running": body.get("running") if isinstance(body, dict) else None}))
    if isinstance(body, dict) and body.get("ok"):
        status, intake = client.call("POST", "/api/mac/safari/intake", {"notes": f"parity {token}"})
        url = body.get("url", "")
        expected = "card_safari_" + hashlib.sha256(url.encode()).hexdigest()[:8] if url else None
        steps.append(_step("safari:intake", status, intake,
                           {"card_id": (intake.get("card") or {}).get("id"),
                            "card_id_matches_sha256": expected == (intake.get("card") or {}).get("id")}))
    else:
        steps.append({"step": "safari:intake", "http_status": 0, "ok": False,
                      "error": "skipped: Safari not running / no active tab"})
    status, body = client.call("POST", "/api/mac/notes/export",
                               {"title": note_title, "body": f"# Parity {token}\n\n{prefix} body"})
    steps.append(_step("notes:export", status, body, {"title": note_title}))
    status, body = client.call("GET", f"/api/mac/notes/intake?search={token}&limit=5")
    found = any(note_title in str(i.get("title", "")) for i in (body.get("items") or [])) if isinstance(body, dict) else False
    steps.append(_step("notes:intake-search", status, body, {"found_test_note": found}))
    status, body = client.call("POST", "/api/mac/reminders/export",
                               {"title": reminder_title, "list_name": list_name})
    steps.append(_step("reminders:export", status, body, {"list": list_name}))
    status, body = client.call("GET", f"/api/mac/reminders/intake?list={list_name}&limit=5")
    steps.append(_step("reminders:intake", status, body))
    tasks = [{"title": f"{prefix} sync {i}", "list_name": list_name} for i in range(3)]
    status, body = client.call("POST", "/api/mac/reminders/sync-outbound",
                               {"tasks": tasks, "default_list": list_name})
    steps.append(_step("reminders:sync-outbound(x3)", status, body,
                       {"synced_count": body.get("synced_count") if isinstance(body, dict) else None}))
    status, body = client.call("POST", "/api/mac/notify", {"title": "uCoreMac parity", "message": f"{prefix} notify probe"})
    steps.append(_step("notify", status, body))
    status, body = client.call("POST", "/api/mac/say", {"text": f"uCoreMac parity {token}"})
    steps.append(_step("say", status, body))
    status, body = client.call("GET", "/api/mac/shortcuts")
    steps.append(_step("shortcuts:list", status, body, {"count": body.get("count") if isinstance(body, dict) else None}))
    shortcut = os.environ.get("UDOS_MAC_SHORTCUT", "").strip()
    if shortcut:
        status, body = client.call("POST", "/api/mac/shortcuts/run", {"name": shortcut, "input": f"parity-{token}"})
        steps.append(_step("shortcuts:run", status, body, {"shortcut": shortcut}))
    else:
        steps.append({"step": "shortcuts:run", "http_status": 0, "ok": False,
                      "error": "skipped: set UDOS_MAC_SHORTCUT to a benign echo shortcut"})

    # Subtask 3: permission-denial surface (shape recorded; TCC manual)
    probe("permission-surface")

    # Subtask 4: bounded execution
    cases = [
        ("bounds:say-oversize", "POST", "/api/mac/say", {"text": "x" * 10000}),
        ("bounds:notify-oversize", "POST", "/api/mac/notify", {"title": "t" * 5000, "message": "m" * 5000}),
        ("bounds:notes-intake-limit-999", "GET", "/api/mac/notes/intake?limit=999", None),
        ("bounds:reminders-intake-limit-999", "GET", "/api/mac/reminders/intake?limit=999", None),
        ("bounds:mail-intake-limit-999", "POST", "/api/mac/mail/intake", {"limit": 999}),
        ("bounds:imessage-intake-limit-999", "POST", "/api/mac/imessage/intake", {"limit": 999}),
    ]
    if shortcut:
        cases.append(("bounds:shortcut-input-oversize", "POST", "/api/mac/shortcuts/run", {"name": shortcut, "input": "y" * 20000}))
    for name, method, path, body_in in cases:
        status, body = client.call(method, path, body_in)
        extra = {}
        if isinstance(body, dict):
            items = body.get("items") or []
            extra["items_returned"] = len(items)
            extra["error_code"] = body.get("error_code")
            if name.startswith("bounds:mail"):
                extra["max_snippet_len"] = max((len(str(i.get("snippet", ""))) for i in items), default=0)
        steps.append(_step(name, status, body if isinstance(body, dict) else {}, extra))

    # Subtask 5: Mail / Messages read-only first pass
    for unread in (True, False):
        status, body = client.call("POST", "/api/mac/mail/intake", {"limit": 5, "unread_only": unread})
        items = (body.get("items") or []) if isinstance(body, dict) else []
        steps.append(_step(f"mail:intake(unread_only={unread})", status, body,
                           {"items_returned": len(items), "max_snippet_len": max((len(str(i.get("snippet", ""))) for i in items), default=0)}))
    status, body = client.call("POST", "/api/mac/imessage/intake", {"limit": 5})
    items = (body.get("items") or []) if isinstance(body, dict) else []
    steps.append(_step("messages:intake(last-per-chat)", status, body, {"items_returned": len(items)}))
    mail_id = os.environ.get("UDOS_MAC_MAIL_MESSAGE_ID", "").strip()
    if mail_id and os.environ.get("UDOS_MAC_MAIL_APPROVE") == "1":
        status, body = client.call("POST", "/api/mac/mail/flag", {"message_id": mail_id, "flag_index": 0})
        steps.append(_step("mail:flag(approved)", status, body, {"message_id": mail_id}))
        status, body = client.call("POST", "/api/mac/mail/archive", {"message_id": mail_id})
        steps.append(_step("mail:archive(approved)", status, body, {"message_id": mail_id}))
    else:
        steps.append({"step": "mail:destructive", "http_status": 0, "ok": False,
                      "error": "skipped: archive/flag require UDOS_MAC_MAIL_APPROVE=1 plus an explicit UDOS_MAC_MAIL_MESSAGE_ID test message"})

    # Subtask 6: disabled-extension observation (manual unlink step)
    status, body = client.call("GET", "/api/mac/capabilities")
    steps.append(_step("disable-check:mac-capabilities(now)", status, body,
                       {"note": "expect 404 only after operator unlinks manifest and restarts uCore; see README"}))
    status, body = client.call("GET", "/api/health")
    steps.append(_step("disable-check:health", status, body if isinstance(body, dict) else {},
                       {"status_field": body.get("status") if isinstance(body, dict) else None}))
    probe("final")
    return {"token": token, "prefix": prefix, "steps": steps}


# --- Read-only disable-check probe (39e02 S3) -------------------------------
# GET-only by construction: every entry below is a GET and the monitor /
# capabilities handlers never launch an Apple app. Expected statuses are
# the three disabled outcomes documented in RELEASE_READINESS (S1):
#   enabled:  health 200, host caps 200, mac caps 200, monitor 200|404
#             (404 only when the monitor owner is set and the active
#             profile does not match — profile-gated, not disabled).
#   disabled: health 200, host caps 200, mac caps 404, monitor 404
#             (route gone — registrar never called).
DISABLE_CHECK_PATHS = (
    "/api/health",
    "/api/host/capabilities",
    "/api/mac/capabilities",
    "/api/mac/files/monitor",
)


def run_disable_check(client, expect: str = "enabled") -> dict:
    """Probe the four read-only paths and diff against ``expect``."""
    if expect not in ("enabled", "disabled"):
        raise ValueError("UDOS_MAC_DISABLE_EXPECT must be 'enabled' or 'disabled'")
    actual = {}
    for path in DISABLE_CHECK_PATHS:
        status, _body = client.call("GET", path)
        actual[path] = status
    expected = {
        "/api/health": 200,
        "/api/host/capabilities": 200,
        "/api/mac/capabilities": 200 if expect == "enabled" else 404,
        # Enabled: monitor is 200 when unconfigured/matching, 404 when
        # profile-gated — both are "present". Disabled: route gone → 404.
        "/api/mac/files/monitor": 200 if expect == "enabled" else 404,
    }
    checks = []
    for path in DISABLE_CHECK_PATHS:
        want = expected[path]
        got = actual[path]
        if path == "/api/mac/files/monitor" and expect == "enabled":
            passed = got in (200, 404)
            want_desc = "200 or 404 (profile-gated)"
        else:
            passed = got == want
            want_desc = str(want)
        checks.append({"path": path, "expected": want_desc, "actual": got,
                       "pass": passed})
    return {"mode": "disable-check", "expect": expect, "checks": checks,
            "pass": all(c["pass"] for c in checks)}


def _evidence_path(disable_check: bool = False) -> Path:
    default_name = "DISABLE_EVIDENCE.md" if disable_check else "PARITY_EVIDENCE.md"
    return Path(os.environ.get("UDOS_MAC_EVIDENCE", str(ROOT / "docs" / default_name)))


def _evidence_refused(evidence: Path) -> bool:
    resolved = evidence.resolve()
    return not (resolved == ROOT or ROOT in resolved.parents
                or resolved.parent == ROOT / "docs")


def main() -> int:
    disable = os.environ.get("UDOS_MAC_DISABLE_CHECK") == "1"
    if not disable and os.environ.get("UDOS_MAC_LIVE") != "1":
        print(json.dumps({"mode": "skipped", "reason": "UDOS_MAC_LIVE is not set to 1; no network or Apple-app calls made", "live": False}, indent=2))
        return 0
    base_url = os.environ.get("UDOS_MAC_BASE_URL", "http://127.0.0.1:8484")
    try:
        timeout = float(os.environ.get("UDOS_MAC_TIMEOUT", "20"))
    except ValueError:
        timeout = 20.0
    if disable:
        expect = os.environ.get("UDOS_MAC_DISABLE_EXPECT", "enabled").strip().lower()
        try:
            result = run_disable_check(Client(base_url, timeout), expect)
        except ValueError as exc:
            print(json.dumps({"mode": "disable-check", "error": str(exc)}), file=sys.stderr)
            return 2
        print(json.dumps({**result, "generated_at": _now(), "base_url": base_url}, indent=2))
        evidence = _evidence_path(disable_check=True)
        if _evidence_refused(evidence):
            print(f"evidence path outside repo refused: {evidence}", file=sys.stderr)
            return 2
        lines = ["# uCoreMac disable-check evidence (generated)", "",
                 f"- Generated: {_now()}", f"- Base URL: `{base_url}`",
                 f"- Expected state: `{expect}`",
                 f"- Result: {'PASS' if result['pass'] else 'FAIL'}", "",
                 "| Path | Expected | Actual | Pass |",
                 "|------|----------|--------|------|"]
        for check in result["checks"]:
            lines.append(f"| {check['path']} | {check['expected']} | {check['actual']} | {check['pass']} |")
        lines += ["",
                  "> Read-only GET probes only; no mutating or Apple-launching calls.",
                  "> Monitor 404 while enabled means profile-gated (owner set, "
                  "active profile differs) — not extension-disabled. See "
                  "`docs/RELEASE_READINESS.md` S1 inventory.", ""]
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text("\n".join(lines), encoding="utf-8")
        print(f"evidence written: {evidence}", file=sys.stderr)
        return 0 if result["pass"] else 1
    token = uuid.uuid4().hex[:8]
    result = run_live(Client(base_url, timeout), token)
    cleanup = ("Manual: delete the [uCoreMac-parity-%s] note, the reminder list 'uCoreMac-parity' "
               "(or its test items), and any approved test mail. Notes/Reminders expose no delete API." % token)
    summary = {"mode": "live", "generated_at": _now(), "base_url": base_url, "token": token,
               "prefix": result["prefix"], "steps": result["steps"], "cleanup": cleanup}
    print(json.dumps(summary, indent=2))
    evidence = _evidence_path()
    if _evidence_refused(evidence):
        print(f"evidence path outside repo refused: {evidence}", file=sys.stderr)
        return 2
    lines = ["# uCoreMac Apple parity evidence (generated)", "",
             f"- Generated: {summary['generated_at']}", f"- Base URL: `{base_url}`",
             f"- Test prefix: `{summary['prefix']}`", "",
             "| Step | HTTP | ok | error_code / error |", "|------|------|----|--------------------|"]
    for step in summary["steps"]:
        err = step.get("error_code") or step.get("error") or ""
        lines.append(f"| {step['step']} | {step['http_status']} | {step['ok']} | {str(err)[:120]} |")
    lines += ["", "## Cleanup (manual; no delete API for Notes/Reminders)", "", cleanup, ""]
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text("\n".join(lines), encoding="utf-8")
    print(f"evidence written: {evidence}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
