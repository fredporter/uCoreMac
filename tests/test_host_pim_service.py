"""Characterization tests for HostPIMService with a fake runner (S3).

No real osascript/shortcuts execution: every service is built with an
injected fake ``runner`` and ``is_macos``/``shutil.which`` are patched.
Current (pre-fix) behaviours are pinned, including defects tracked for
the parity card (hash(url) card ids, ~/Vault path, raw-stderr errors).
"""

from __future__ import annotations

import json
import unittest
from unittest import mock

from udos_mac.src import service as service_module
from udos_mac.src.service import HostPIMService

PERMISSION = RuntimeError("Not authorized to send Apple events (-1743)")


def macos_service(runner):
    svc = HostPIMService(runner=runner)
    svc.is_macos = lambda: True  # type: ignore[method-assign]
    return svc


class FakeRunner:
    def __init__(self, responses=None, default="{}"):
        self.calls = []
        self.responses = responses or []
        self.default = default

    def __call__(self, cmd, input_data=None):
        self.calls.append((list(cmd), input_data))
        for pred, outcome in self.responses:
            if pred(cmd):
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
        if isinstance(self.default, Exception):
            raise self.default
        return self.default

    @property
    def scripts(self):
        return [" ".join(cmd) for cmd, _ in self.calls]



class SafariTests(unittest.TestCase):
    def test_active_tab_success(self):
        runner = FakeRunner(default=json.dumps(
            {"ok": True, "running": True, "url": "https://example.com/a", "title": "A"}))
        data = macos_service(runner).get_active_safari_tab()
        self.assertTrue(data["ok"])
        self.assertEqual(data["url"], "https://example.com/a")
        self.assertIn("Safari", runner.scripts[0])
        self.assertIn("currentTab", runner.scripts[0])

    def test_active_tab_not_running(self):
        runner = FakeRunner(default=json.dumps(
            {"ok": False, "running": False,
             "error": "Safari is not currently running", "url": "", "title": ""}))
        data = macos_service(runner).get_active_safari_tab()
        self.assertIs(data["running"], False)

    def test_active_tab_runner_failure_unavailable(self):
        runner = FakeRunner(default=RuntimeError("osascript not found"))
        data = macos_service(runner).get_active_safari_tab()
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "osascript not found")

    def test_active_tab_permission_denied(self):
        runner = FakeRunner(default=PERMISSION)
        data = macos_service(runner).get_active_safari_tab()
        self.assertFalse(data["ok"])
        self.assertIn("-1743", data["error"])

    def test_intake_card_shape(self):
        runner = FakeRunner(default=json.dumps(
            {"ok": True, "running": True, "url": "https://example.com/a", "title": "A"}))
        res = macos_service(runner).intake_safari_to_research(notes="n")
        self.assertTrue(res["ok"])
        self.assertEqual(res["card"]["source"], "safari")
        self.assertEqual(res["card"]["notes"], "n")
        self.assertTrue(res["card"]["id"].startswith("card_safari_"))
        # CP2: id is stable for a given URL (sha256, not hash()).
        import hashlib
        expected = hashlib.sha256(b"https://example.com/a").hexdigest()[:8]
        self.assertEqual(res["card"]["id"], f"card_safari_{expected}")
        again = macos_service(runner).intake_safari_to_research()
        self.assertEqual(again["card"]["id"], res["card"]["id"])

    def test_intake_propagates_failure(self):
        runner = FakeRunner(default=json.dumps(
            {"ok": False, "running": False,
             "error": "Safari is not currently running", "url": "", "title": ""}))
        res = macos_service(runner).intake_safari_to_research()
        self.assertFalse(res["ok"])
        self.assertIn("not currently running", res["error"])


class NotesTests(unittest.TestCase):
    def test_export_success_targets_notes(self):
        runner = FakeRunner(default="")
        res = macos_service(runner).export_to_apple_notes("T", "# Hi", folder="Work")
        self.assertTrue(res["ok"])
        script = runner.calls[0][0][-1]
        self.assertIn('tell application "Notes"', script)
        self.assertIn('at folder "Work"', script)
        self.assertIn("<h1>Hi</h1>", script)

    def test_export_permission_denied(self):
        runner = FakeRunner(default=PERMISSION)
        res = macos_service(runner).export_to_apple_notes("T", "body")
        self.assertFalse(res["ok"])
        self.assertIn("-1743", res["error"])

    def test_export_escapes_backslash_and_quote(self):
        runner = FakeRunner(default="")
        macos_service(runner).export_to_apple_notes('a"b\\c', "body")
        script = runner.calls[0][0][-1]
        self.assertIn('a\\"b\\\\c', script)

    def test_intake_success_and_limit_clamp(self):
        runner = FakeRunner(default=json.dumps({"ok": True, "items": [{"id": "1"}]}))
        res = macos_service(runner).intake_apple_notes(limit=999)
        self.assertTrue(res["ok"])
        self.assertIn("const limit = 50;", runner.scripts[0])

    def test_intake_folder_not_found(self):
        runner = FakeRunner(default=json.dumps(
            {"ok": False, "error": "Folder not found: X", "items": []}))
        res = macos_service(runner).intake_apple_notes(folder="X")
        self.assertFalse(res["ok"])
        self.assertEqual(res["items"], [])

    def test_intake_script_truncates_body(self):
        runner = FakeRunner(default=json.dumps({"ok": True, "items": []}))
        macos_service(runner).intake_apple_notes()
        self.assertIn("slice(0, 1000)", runner.scripts[0])



class RemindersTests(unittest.TestCase):
    def test_export_creates_missing_list(self):
        runner = FakeRunner(default="")
        res = macos_service(runner).export_to_apple_reminders("t", list_name="Home")
        self.assertTrue(res["ok"])
        script = runner.calls[0][0][-1]
        self.assertIn('exists list "Home"', script)
        self.assertIn("make new list", script)

    def test_export_permission_denied(self):
        res = macos_service(FakeRunner(default=PERMISSION)).export_to_apple_reminders("t")
        self.assertFalse(res["ok"])
        self.assertIn("-1743", res["error"])

    def test_intake_limit_clamp_100(self):
        runner = FakeRunner(default=json.dumps({"ok": True, "items": []}))
        macos_service(runner).intake_apple_reminders(limit=9999)
        self.assertIn("const limit = 100;", runner.scripts[0])

    def test_flagged_reminders_filtered_before_limit(self):
        runner = FakeRunner(default=json.dumps({"ok": True, "items": []}))
        macos_service(runner).intake_apple_reminders(list_name="Tour's list", flagged_only=True)
        self.assertIn('whose({"completed": false, "flagged": true})', runner.scripts[0])
        self.assertIn('flagged: Boolean(r.flagged())', runner.scripts[0])

    def test_intake_list_not_found(self):
        runner = FakeRunner(default=json.dumps(
            {"ok": False, "error": "List not found: X", "items": []}))
        res = macos_service(runner).intake_apple_reminders(list_name="X")
        self.assertFalse(res["ok"])

    def test_sync_outbound_partial_failure_ok_if_any_synced(self):
        runner = FakeRunner(responses=[(lambda cmd: "good task" in cmd[-1], "")],
                            default=RuntimeError("boom"))
        res = macos_service(runner).sync_apple_reminders_outbound(
            [{"title": "good task"}, {"title": "bad task"}])
        self.assertTrue(res["ok"])
        self.assertEqual(res["synced_count"], 1)
        self.assertEqual(len(res["errors"]), 1)

    def test_sync_outbound_all_fail_not_ok(self):
        runner = FakeRunner(default=RuntimeError("boom"))
        res = macos_service(runner).sync_apple_reminders_outbound([{"title": "x"}])
        self.assertFalse(res["ok"])
        self.assertEqual(res["synced_count"], 0)


class MailTests(unittest.TestCase):
    def test_archive_success(self):
        runner = FakeRunner(default=json.dumps({"ok": True, "count": 1, "archived": True}))
        res = macos_service(runner).archive_apple_mail("mid-1")
        self.assertTrue(res["ok"])
        self.assertIn('Application("Mail")', runner.scripts[0])
        self.assertIn("mid-1", runner.scripts[0])

    def test_archive_not_found(self):
        runner = FakeRunner(default=json.dumps(
            {"ok": False, "error": "Message not found in inbox", "archived": False}))
        self.assertFalse(macos_service(runner).archive_apple_mail("nope")["ok"])

    def test_archive_permission_denied(self):
        res = macos_service(FakeRunner(default=PERMISSION)).archive_apple_mail("mid-1")
        self.assertFalse(res["ok"])
        self.assertFalse(res["archived"])

    def test_flag_clear(self):
        runner = FakeRunner(default=json.dumps({"ok": True, "count": 1, "flag_index": -1}))
        res = macos_service(runner).flag_apple_mail("mid-1", flag_index=-1)
        self.assertTrue(res["ok"])
        self.assertIn("flaggedStatus = false", runner.scripts[0])

    def test_intake_unread_default(self):
        runner = FakeRunner(default=json.dumps({"ok": True, "items": [], "count": 0}))
        self.assertTrue(macos_service(runner).intake_apple_mail()["ok"])
        self.assertIn("if (!m.readStatus())", runner.scripts[0])

    def test_intake_permission_denied_shape(self):
        res = macos_service(FakeRunner(default=PERMISSION)).intake_apple_mail()
        self.assertEqual((res["ok"], res["items"], res["count"]), (False, [], 0))


class MessagesTests(unittest.TestCase):
    def test_intake_success_last_message_only(self):
        runner = FakeRunner(default=json.dumps({"ok": True, "items": [], "count": 0}))
        self.assertTrue(macos_service(runner).intake_imessage(limit=5)["ok"])
        self.assertIn('Application("Messages")', runner.scripts[0])
        self.assertIn("msgs[msgs.length - 1]", runner.scripts[0])
        self.assertIn("const limit = 5;", runner.scripts[0])

    def test_intake_permission_denied(self):
        res = macos_service(FakeRunner(default=PERMISSION)).intake_imessage()
        self.assertFalse(res["ok"])
        self.assertEqual(res["count"], 0)



class ShortcutsAndCoreTests(unittest.TestCase):
    def test_list_shortcuts_success(self):
        svc = macos_service(FakeRunner(default="Alpha\nBeta\n\n"))
        with mock.patch.object(service_module.shutil, "which", return_value="/usr/bin/shortcuts"):
            self.assertEqual(svc.list_shortcuts(), ["Alpha", "Beta"])

    def test_list_shortcuts_failure_is_empty(self):
        svc = macos_service(FakeRunner(default=RuntimeError("boom")))
        with mock.patch.object(service_module.shutil, "which", return_value="/usr/bin/shortcuts"):
            self.assertEqual(svc.list_shortcuts(), [])

    def test_list_shortcuts_missing_cli(self):
        svc = macos_service(FakeRunner())
        with mock.patch.object(service_module.shutil, "which", return_value=None):
            self.assertEqual(svc.list_shortcuts(), [])

    def test_run_shortcut_success(self):
        runner = FakeRunner(default="done")
        svc = macos_service(runner)
        with mock.patch.object(service_module.shutil, "which", return_value="/usr/bin/shortcuts"):
            res = svc.run_shortcut("Alpha", "input-text")
        self.assertTrue(res["ok"])
        self.assertEqual(res["output"], "done")
        self.assertEqual(runner.calls[0][1], "input-text")

    def test_run_shortcut_missing_cli(self):
        svc = macos_service(FakeRunner())
        with mock.patch.object(service_module.shutil, "which", return_value=None):
            self.assertFalse(svc.run_shortcut("Alpha")["ok"])

    def test_run_shortcut_permission_denied(self):
        svc = macos_service(FakeRunner(default=PERMISSION))
        with mock.patch.object(service_module.shutil, "which", return_value="/usr/bin/shortcuts"):
            res = svc.run_shortcut("Alpha")
        self.assertFalse(res["ok"])
        self.assertIn("-1743", res["error"])

    def test_notify_success(self):
        runner = FakeRunner(default="")
        self.assertTrue(macos_service(runner).notify("T", "hello", "sub")["ok"])
        self.assertIn('display notification "hello"', runner.scripts[0])

    def test_say_success(self):
        runner = FakeRunner(default="")
        svc = macos_service(runner)
        with mock.patch.object(service_module.shutil, "which", return_value="/usr/bin/say"):
            res = svc.say("speak this", voice="Samantha")
        self.assertTrue(res["ok"])
        self.assertEqual(runner.calls[0][0][:3], ["say", "-v", "Samantha"])

    def test_say_unavailable(self):
        svc = macos_service(FakeRunner())
        with mock.patch.object(service_module.shutil, "which", return_value=None):
            self.assertFalse(svc.say("hi")["ok"])


class ProbeAndSyncTests(unittest.TestCase):
    def test_probe_capabilities_success(self):
        runner = FakeRunner(responses=[
            (lambda c: "Safari" in c[-1], "com.apple.Safari"),
            (lambda c: "Notes" in c[-1], "com.apple.Notes"),
            (lambda c: "Reminders" in c[-1], "com.apple.reminders"),
            (lambda c: "Mail" in c[-1], "com.apple.mail"),
            (lambda c: "Messages" in c[-1], "com.apple.MobileSMS"),
        ], default="")
        svc = macos_service(runner)
        with mock.patch.object(service_module.platform, "system", return_value="Darwin"), \
             mock.patch.object(service_module.shutil, "which", return_value="/usr/bin/x"):
            report = svc.probe_capabilities()
        self.assertTrue(report["capabilities"]["browser_intake"])
        self.assertTrue(report["capabilities"]["shortcuts"])
        # 1a60d CP2: messages capability added (was pinned absent pre-fix).
        self.assertTrue(report["capabilities"]["messages"])
        self.assertTrue(report["capabilities"]["messages_intake"])
        self.assertIn("messages", report["host_native"])

    def test_probe_capabilities_app_unavailable(self):
        runner = FakeRunner(default=RuntimeError("Application not found"))
        svc = macos_service(runner)
        with mock.patch.object(service_module.platform, "system", return_value="Darwin"), \
             mock.patch.object(service_module.shutil, "which", return_value="/usr/bin/osascript"):
            report = svc.probe_capabilities()
        self.assertFalse(report["host_native"]["safari"]["available"])
        self.assertFalse(report["capabilities"]["browser_intake"])

    def test_sync_status_vault_path_characterized(self):
        svc = macos_service(FakeRunner(default=RuntimeError("no apps")))
        with mock.patch.object(service_module.platform, "system", return_value="Darwin"), \
             mock.patch.object(service_module.shutil, "which", return_value=None):
            status = svc.get_sync_status()
        self.assertTrue(status["ok"])
        self.assertTrue(status["google_drive"]["vault_path"].endswith("/Documents/Vault"))
        self.assertTrue(status["bitchat_mesh"]["active"])
        self.assertTrue(status["apple_sync"]["reminders"]["bidirectional"])


class TypedErrorAndBoundsTests(unittest.TestCase):
    """1a60d CP2: typed error_code + bounded execution (subtasks 3-4)."""

    def test_classify_permission_denied(self):
        self.assertEqual(
            service_module.classify_host_error("Not authorized to send Apple events (-1743)"),
            "permission_denied",
        )

    def test_classify_unavailable(self):
        self.assertEqual(
            service_module.classify_host_error("Safari is not currently running"),
            "unavailable",
        )

    def test_classify_generic(self):
        self.assertEqual(service_module.classify_host_error("boom"), "error")

    def test_annotate_error_adds_code_preserving_shape(self):
        out = service_module.annotate_error({"ok": False, "error": "x (-1743)", "items": []})
        self.assertEqual(out["error_code"], "permission_denied")
        self.assertEqual(out["items"], [])
        ok = service_module.annotate_error({"ok": True})
        self.assertNotIn("error_code", ok)

    def test_all_surfaces_permission_code_via_annotate(self):
        svc = macos_service(FakeRunner(default=PERMISSION))
        cases = [
            svc.export_to_apple_notes("t", "b"),
            svc.export_to_apple_reminders("t"),
            svc.intake_apple_notes(),
            svc.intake_apple_reminders(),
            svc.archive_apple_mail("m"),
            svc.flag_apple_mail("m"),
            svc.intake_apple_mail(),
            svc.intake_imessage(),
            svc.notify("t", "m"),
        ]
        for res in cases:
            self.assertFalse(res["ok"])
            self.assertEqual(
                service_module.annotate_error(res)["error_code"], "permission_denied")

    def test_say_oversize_rejected_without_runner(self):
        runner = FakeRunner(default="")
        res = macos_service(runner).say("x" * 10000)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_code"], "invalid_input")
        self.assertEqual(runner.calls, [])

    def test_notify_oversize_rejected_without_runner(self):
        runner = FakeRunner(default="")
        res = macos_service(runner).notify("t" * 5000, "m")
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_code"], "invalid_input")
        res2 = macos_service(runner).notify("t", "m" * 5000)
        self.assertEqual(res2["error_code"], "invalid_input")
        self.assertEqual(runner.calls, [])

    def test_run_shortcut_oversize_input_rejected(self):
        runner = FakeRunner(default="done")
        svc = macos_service(runner)
        with mock.patch.object(service_module.shutil, "which", return_value="/usr/bin/shortcuts"):
            res = svc.run_shortcut("Alpha", "y" * 20000)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_code"], "invalid_input")
        self.assertEqual(runner.calls, [])

    def test_run_shortcut_output_truncated(self):
        svc = macos_service(FakeRunner(default="z" * 20000))
        with mock.patch.object(service_module.shutil, "which", return_value="/usr/bin/shortcuts"):
            res = svc.run_shortcut("Alpha")
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["output"]), service_module.SHORTCUT_OUTPUT_LIMIT)
        self.assertTrue(res["output_truncated"])


class NonMacosTests(unittest.TestCase):
    def test_all_entry_points_fail_closed(self):
        runner = FakeRunner()
        svc = HostPIMService(runner=runner)
        svc.is_macos = lambda: False  # type: ignore[method-assign]
        with mock.patch.object(service_module.platform, "system", return_value="Linux"):
            self.assertFalse(svc.get_active_safari_tab()["ok"])
            self.assertFalse(svc.export_to_apple_notes("t", "b")["ok"])
            self.assertFalse(svc.intake_apple_notes()["ok"])
            self.assertFalse(svc.export_to_apple_reminders("t")["ok"])
            self.assertFalse(svc.intake_apple_reminders()["ok"])
            self.assertFalse(svc.archive_apple_mail("m")["ok"])
            self.assertFalse(svc.flag_apple_mail("m")["ok"])
            self.assertFalse(svc.intake_apple_mail()["ok"])
            self.assertFalse(svc.intake_imessage()["ok"])
            self.assertEqual(svc.list_shortcuts(), [])
            self.assertFalse(svc.run_shortcut("x")["ok"])
        self.assertEqual(runner.calls, [])


if __name__ == "__main__":
    unittest.main()
