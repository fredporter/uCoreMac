"""Route validation/status contract (S4,S6 + typed-error decisions).

Outcome table pinned here (current behaviour):
- Route validation (invalid JSON / missing field / bad limit|flag_index)
  -> 400 JSON {ok:false,error,error_code:invalid_input}
- Service {ok:true} -> 200; failures map via error_code:
  permission_denied -> 403, unavailable -> 503, invalid_input -> 400,
  anything else -> 500 (notes/reminders/mail/messages/shortcuts-run/
  notify/say exports and intakes, incl. Safari intake)
- Safari active: ok->200, not-running->200 (idle), permission_denied->403,
  running-but-failed->500
- Shortcuts list: always 200 {ok:true, shortcuts, count} (empty on failure)
- Notes/Reminders intake bad ?limit= -> 400 invalid_input (strict, like
  mail/messages intake); valid limits are clamped by the service.
"""

from __future__ import annotations

import asyncio
import importlib
import os
import unittest
from pathlib import Path
from unittest import mock

from aiohttp.test_utils import AioHTTPTestCase, unittest_run_loop
from aiohttp import web

try:
    from test_extension_lifecycle import (
        FakeService,
        stub_profile,
        stub_settings,
    )
except ImportError:  # ``tests.test_routes`` module path
    from tests.test_extension_lifecycle import (
        FakeService,
        stub_profile,
        stub_settings,
    )


class StubService(FakeService):
    """FakeService whose canned results can be overridden per test."""

    def __init__(self, results=None):
        super().__init__(macos=True)
        self.results = results or {}

    def _result(self, name):
        self.calls.append((name, (), {}))
        if name in self.results:
            value = self.results[name]
            return value() if callable(value) else value
        return {"ok": True, "items": [], "count": 0}

    probe_capabilities = lambda self: self._result("probe_capabilities")  # noqa: E731
    get_active_safari_tab = lambda self: self._result("get_active_safari_tab")  # noqa: E731
    intake_safari_to_research = lambda self, notes="": self._result("intake_safari_to_research")  # noqa: E731
    export_to_apple_notes = lambda self, title="", body_markdown="", folder=None: self._result("export_to_apple_notes")  # noqa: E731
    export_to_apple_reminders = lambda self, title="", notes="", list_name=None, due_date=None: self._result("export_to_apple_reminders")  # noqa: E731
    intake_apple_reminders = lambda self, list_name=None, limit=25, completed=False: self._result("intake_apple_reminders")  # noqa: E731
    intake_apple_notes = lambda self, folder=None, limit=15, search=None: self._result("intake_apple_notes")  # noqa: E731
    notify = lambda self, title="", message="", subtitle="": self._result("notify")  # noqa: E731
    say = lambda self, text="", voice=None: self._result("say")  # noqa: E731
    list_shortcuts = lambda self: self._result("list_shortcuts")  # noqa: E731
    run_shortcut = lambda self, name="", input_text="": self._result("run_shortcut")  # noqa: E731
    archive_apple_mail = lambda self, message_id="": self._result("archive_apple_mail")  # noqa: E731
    flag_apple_mail = lambda self, message_id="", flag_index=0: self._result("flag_apple_mail")  # noqa: E731
    intake_apple_mail = lambda self, limit=25, unread_only=True: self._result("intake_apple_mail")  # noqa: E731
    intake_imessage = lambda self, limit=25: self._result("intake_imessage")  # noqa: E731
    sync_apple_reminders_outbound = lambda self, tasks=None, default_list="uDos": self._result("sync_apple_reminders_outbound")  # noqa: E731
    get_sync_status = lambda self: self._result("get_sync_status")  # noqa: E731



class RouteValidationTests(AioHTTPTestCase):
    async def get_application(self):
        self.routes.set_host_pim_service(self.svc)  # type: ignore[arg-type]
        app = web.Application()
        self.routes.register_mac_routes(app)
        return app

    def setUp(self):
        self.routes = importlib.import_module("udos_mac.src.routes")
        self.svc = StubService()
        super().setUp()

    async def tearDownAsync(self):
        self.routes.set_host_pim_service(None)
        await super().tearDownAsync()

    def _set(self, name, value):
        self.svc.results[name] = value

    @unittest_run_loop
    async def test_invalid_json_notes_export_400(self):
        resp = await self.client.post("/api/mac/notes/export",
                                      data="{not json",
                                      headers={"Content-Type": "application/json"})
        self.assertEqual(resp.status, 400)
        body = await resp.json()
        self.assertFalse(body["ok"])

    @unittest_run_loop
    async def test_missing_title_notes_export_400(self):
        resp = await self.client.post("/api/mac/notes/export", json={"body": "x"})
        self.assertEqual(resp.status, 400)

    @unittest_run_loop
    async def test_missing_title_reminders_export_400(self):
        resp = await self.client.post("/api/mac/reminders/export", json={})
        self.assertEqual(resp.status, 400)

    @unittest_run_loop
    async def test_missing_message_notify_400(self):
        resp = await self.client.post("/api/mac/notify", json={"title": "t"})
        self.assertEqual(resp.status, 400)

    @unittest_run_loop
    async def test_missing_text_say_400(self):
        resp = await self.client.post("/api/mac/say", json={})
        self.assertEqual(resp.status, 400)

    @unittest_run_loop
    async def test_missing_name_shortcuts_run_400(self):
        resp = await self.client.post("/api/mac/shortcuts/run", json={})
        self.assertEqual(resp.status, 400)

    @unittest_run_loop
    async def test_missing_message_id_mail_archive_400(self):
        resp = await self.client.post("/api/mac/mail/archive", json={})
        self.assertEqual(resp.status, 400)

    @unittest_run_loop
    async def test_sync_outbound_non_list_400(self):
        resp = await self.client.post("/api/mac/reminders/sync-outbound",
                                      json={"tasks": "nope"})
        self.assertEqual(resp.status, 400)

    @unittest_run_loop
    async def test_service_failure_maps_to_500(self):
        self._set("export_to_apple_notes", {"ok": False, "error": "denied"})
        resp = await self.client.post("/api/mac/notes/export",
                                      json={"title": "t", "body": "b"})
        self.assertEqual(resp.status, 500)

    @unittest_run_loop
    async def test_permission_denied_maps_to_403_typed(self):
        # 1a60d decision 5: typed 403 + error_code, replacing generic 500.
        self._set("export_to_apple_notes",
                  {"ok": False, "error": "Not authorized to send Apple events (-1743)"})
        resp = await self.client.post("/api/mac/notes/export",
                                      json={"title": "t", "body": "b"})
        self.assertEqual(resp.status, 403)
        body = await resp.json()
        self.assertEqual(body["error_code"], "permission_denied")

    @unittest_run_loop
    async def test_unavailable_maps_to_503_typed(self):
        self._set("export_to_apple_notes",
                  {"ok": False, "error": "Apple Notes is only supported on macOS"})
        resp = await self.client.post("/api/mac/notes/export",
                                      json={"title": "t", "body": "b"})
        self.assertEqual(resp.status, 503)
        self.assertEqual((await resp.json())["error_code"], "unavailable")

    @unittest_run_loop
    async def test_invalid_input_maps_to_400_typed(self):
        self._set("say", {"ok": False, "error": "text exceeds 500 characters",
                          "error_code": "invalid_input"})
        resp = await self.client.post("/api/mac/say", json={"text": "x" * 600})
        self.assertEqual(resp.status, 400)
        self.assertEqual((await resp.json())["error_code"], "invalid_input")

    @unittest_run_loop
    async def test_safari_intake_permission_denied_403(self):
        self._set("intake_safari_to_research",
                  {"ok": False, "error": "Not authorized (-1743)"})
        resp = await self.client.post("/api/mac/safari/intake", json={})
        self.assertEqual(resp.status, 403)

    @unittest_run_loop
    async def test_safari_active_permission_denied_403(self):
        self._set("get_active_safari_tab",
                  {"ok": False, "running": False, "error": "Not authorized (-1743)"})
        resp = await self.client.get("/api/mac/safari/active")
        self.assertEqual(resp.status, 403)
        self.assertEqual((await resp.json())["error_code"], "permission_denied")

    @unittest_run_loop
    async def test_service_success_200(self):
        resp = await self.client.post("/api/mac/notes/export",
                                      json={"title": "t", "body": "b"})
        self.assertEqual(resp.status, 200)

    @unittest_run_loop
    async def test_safari_active_not_running_200(self):
        self._set("get_active_safari_tab",
                  {"ok": False, "running": False, "error": "not running"})
        resp = await self.client.get("/api/mac/safari/active")
        self.assertEqual(resp.status, 200)

    @unittest_run_loop
    async def test_safari_active_running_failure_500(self):
        self._set("get_active_safari_tab",
                  {"ok": False, "running": True, "error": "no windows"})
        resp = await self.client.get("/api/mac/safari/active")
        self.assertEqual(resp.status, 500)

    @unittest_run_loop
    async def test_safari_intake_failure_400(self):
        # Unclassifiable failure -> catch-all 500 (typed contract); the
        # typed cases above pin 403/503, invalid_input pins 400.
        self._set("intake_safari_to_research", {"ok": False, "error": "no tab"})
        resp = await self.client.post("/api/mac/safari/intake", json={})
        self.assertEqual(resp.status, 500)

    @unittest_run_loop
    async def test_safari_intake_unavailable_503(self):
        self._set("intake_safari_to_research",
                  {"ok": False, "error": "Safari is not currently running"})
        resp = await self.client.post("/api/mac/safari/intake", json={})
        self.assertEqual(resp.status, 503)
        self.assertEqual((await resp.json())["error_code"], "unavailable")

    @unittest_run_loop
    async def test_validation_failure_has_error_code(self):
        resp = await self.client.post("/api/mac/notes/export", json={"body": "x"})
        self.assertEqual(resp.status, 400)
        self.assertEqual((await resp.json())["error_code"], "invalid_input")
        resp = await self.client.post("/api/mac/mail/flag",
                                      json={"message_id": "m", "flag_index": "banana"})
        self.assertEqual(resp.status, 400)
        self.assertEqual((await resp.json())["error_code"], "invalid_input")

    @unittest_run_loop
    async def test_shortcuts_list_always_200(self):
        self._set("list_shortcuts", [])
        resp = await self.client.get("/api/mac/shortcuts")
        self.assertEqual(resp.status, 200)
        self.assertEqual((await resp.json())["count"], 0)

    @unittest_run_loop
    async def test_flagged_reminders_intake(self):
        captured = {}
        def intake(**kwargs):
            captured.update(kwargs)
            return {"ok": True, "items": []}
        self.svc.intake_apple_reminders = intake
        path = "/api/mac/reminders/intake?list=Tour&flagged_only="
        self.assertEqual((await self.client.get(path + "unexpected")).status, 400)
        self.assertFalse(captured)
        self.assertEqual((await self.client.get(path + "true")).status, 200)
        self.assertTrue(captured["flagged_only"])
        self.assertEqual(captured["list_name"], "Tour")

    @unittest_run_loop
    async def test_intake_bad_limit_400_typed(self):
        for path in ("/api/mac/notes/intake?limit=banana",
                     "/api/mac/reminders/intake?limit=banana"):
            resp = await self.client.get(path)
            self.assertEqual(resp.status, 400, path)
            self.assertEqual((await resp.json())["error_code"], "invalid_input")



class UnguardedIntDefectTests(AioHTTPTestCase):
    """CP2 fix: bad int fields now return JSON 400 (was non-JSON 500)."""

    async def get_application(self):
        self.routes.set_host_pim_service(self.svc)  # type: ignore[arg-type]
        app = web.Application()
        self.routes.register_mac_routes(app)
        return app

    def setUp(self):
        self.routes = importlib.import_module("udos_mac.src.routes")
        self.svc = StubService()
        super().setUp()

    async def tearDownAsync(self):
        self.routes.set_host_pim_service(None)
        await super().tearDownAsync()

    @unittest_run_loop
    async def test_mail_flag_bad_flag_index_json_400(self):
        resp = await self.client.post("/api/mac/mail/flag",
                                      json={"message_id": "m", "flag_index": "banana"})
        self.assertEqual(resp.status, 400)
        self.assertFalse((await resp.json())["ok"])

    @unittest_run_loop
    async def test_mail_intake_bad_limit_json_400(self):
        resp = await self.client.post("/api/mac/mail/intake", json={"limit": "banana"})
        self.assertEqual(resp.status, 400)
        self.assertFalse((await resp.json())["ok"])

    @unittest_run_loop
    async def test_imessage_intake_bad_limit_json_400(self):
        resp = await self.client.post("/api/mac/imessage/intake", json={"limit": "banana"})
        self.assertEqual(resp.status, 400)
        self.assertFalse((await resp.json())["ok"])


class MonitorProfileRoutingTests(AioHTTPTestCase):
    """S6: monitor is the only profile-gated route; env-clear disables it."""

    async def get_application(self):
        self._profile_stub = stub_profile("owner-profile").start()
        roots = '{"work": "/tmp"}'
        env = {"UCORE_MAC_MONITOR_PROFILE": "owner-profile",
               "UCORE_MAC_MONITOR_ROOTS": roots}
        self._env_patch = mock.patch.dict(os.environ, env, clear=False)
        self._env_patch.start()
        # settings stub: register_monitor imports app.core.settings only
        # when owner+roots are set.
        self._settings_stub = stub_settings(
            Path("/tmp/ucore-mac-test-data")).start()
        self.routes.set_host_pim_service(StubService())  # type: ignore[arg-type]
        app = web.Application()
        self.routes.register_mac_routes(app)
        return app

    def setUp(self):
        self.routes = importlib.import_module("udos_mac.src.routes")
        super().setUp()

    async def tearDownAsync(self):
        self.routes.set_host_pim_service(None)
        self._settings_stub.stop()
        self._profile_stub.stop()
        self._env_patch.stop()
        await super().tearDownAsync()

    @unittest_run_loop
    async def test_monitor_matching_profile_200(self):
        resp = await self.client.get("/api/mac/files/monitor")
        self.assertEqual(resp.status, 200)
        body = await resp.json()
        self.assertTrue(body.get("configured"))

    @unittest_run_loop
    async def test_monitor_wrong_profile_404(self):
        self._profile_stub.set("someone-else")
        try:
            resp = await self.client.get("/api/mac/files/monitor")
        finally:
            self._profile_stub.set("owner-profile")
        self.assertEqual(resp.status, 404)

    @unittest_run_loop
    async def test_pim_routes_have_no_profile_gate(self):
        # Loopback-only: even with a different active profile, PIM passes.
        self._profile_stub.set("someone-else")
        try:
            resp = await self.client.get("/api/mac/capabilities")
        finally:
            self._profile_stub.set("owner-profile")
        self.assertEqual(resp.status, 200)


class MonitorUnconfiguredTests(AioHTTPTestCase):
    async def get_application(self):
        self._profile_stub = stub_profile("owner-profile").start()
        self._env_patch = mock.patch.dict(
            os.environ,
            {"UCORE_MAC_MONITOR_PROFILE": "", "UCORE_MAC_MONITOR_ROOTS": "{}"},
            clear=False)
        self._env_patch.start()
        self.routes.set_host_pim_service(StubService())  # type: ignore[arg-type]
        app = web.Application()
        self.routes.register_mac_routes(app)
        return app

    def setUp(self):
        self.routes = importlib.import_module("udos_mac.src.routes")
        super().setUp()

    async def tearDownAsync(self):
        self.routes.set_host_pim_service(None)
        self._profile_stub.stop()
        self._env_patch.stop()
        await super().tearDownAsync()

    @unittest_run_loop
    async def test_unconfigured_monitor_reports_not_configured(self):
        resp = await self.client.get("/api/mac/files/monitor")
        self.assertEqual(resp.status, 200)
        self.assertFalse((await resp.json())["configured"])


if __name__ == "__main__":
    unittest.main()
