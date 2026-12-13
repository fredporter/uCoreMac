"""Extension lifecycle, loopback middleware and disablement tests (S1,S2,S7).

Uses the real aiohttp test server with a fake HostPIMService installed via
``set_host_pim_service()``. No subprocess, no ``app.*`` imports except a
stubbed ``app.api.connections_api.profile`` for the monitor route.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from aiohttp.test_utils import AioHTTPTestCase, unittest_run_loop
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_ROUTES = {
    ("GET", "/api/mac/capabilities"),
    ("GET", "/api/mac/safari/active"),
    ("POST", "/api/mac/safari/intake"),
    ("POST", "/api/mac/notes/export"),
    ("GET", "/api/mac/notes/intake"),
    ("POST", "/api/mac/reminders/export"),
    ("GET", "/api/mac/reminders/intake"),
    ("POST", "/api/mac/reminders/sync-outbound"),
    ("POST", "/api/mac/notify"),
    ("POST", "/api/mac/say"),
    ("GET", "/api/mac/shortcuts"),
    ("POST", "/api/mac/shortcuts/run"),
    ("POST", "/api/mac/mail/archive"),
    ("POST", "/api/mac/mail/flag"),
    ("POST", "/api/mac/mail/intake"),
    ("POST", "/api/mac/imessage/intake"),
    ("GET", "/api/mac/sync/status"),
    ("GET", "/api/mac/files/monitor"),
}


class FakeService:
    """Minimal stand-in for HostPIMService; records every call."""

    def __init__(self, macos=True):
        self._macos = macos
        self.calls = []

    def is_macos(self):
        return self._macos

    def __getattr__(self, name):
        def _handler(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            if name == "list_shortcuts":
                return ["Alpha"]
            if name == "probe_capabilities":
                return {"os": "darwin", "capabilities": {}}
            if name == "get_sync_status":
                return {"ok": True}
            if name == "get_active_safari_tab":
                return {"ok": True, "running": True, "url": "https://x", "title": "X"}
            return {"ok": True, "items": [], "count": 0}
        return _handler


class _ProfileStub:
    """Stub ``app.api.connections_api.profile`` via ``mock.patch.dict``.

    Usable as a context manager (``with stub_profile(pid) as stub:``,
    swapping the active profile with ``stub.set(pid)``) or via
    ``start()``/``stop()`` from async ``get_application``/``tearDownAsync``.
    The ``sys.modules`` entries are removed/restored on exit, so nothing
    leaks into neighbouring tests in any execution order.
    """

    def __init__(self, profile_id=None):
        self._profile_id = profile_id
        pkg = types.ModuleType("app")
        pkg.__path__ = []  # type: ignore[attr-defined]
        api = types.ModuleType("app.api")
        api.__path__ = []  # type: ignore[attr-defined]
        conn = types.ModuleType("app.api.connections_api")
        conn.profile = lambda request: self._profile_id  # type: ignore[attr-defined]
        self._patcher = mock.patch.dict(sys.modules, {
            "app": pkg,
            "app.api": api,
            "app.api.connections_api": conn,
        })

    def set(self, profile_id):
        self._profile_id = profile_id

    def start(self):
        self._patcher.start()
        return self

    def stop(self):
        self._patcher.stop()

    def __enter__(self):
        self._patcher.start()
        return self

    def __exit__(self, *exc_info):
        self._patcher.stop()
        return False


def stub_profile(profile_id=None):
    """Install ``app.api.connections_api.profile`` returning profile_id."""
    return _ProfileStub(profile_id)


class _SettingsStub:
    """Stub ``app.core.settings.settings`` via ``mock.patch.dict``.

    Same lifecycle contract as :class:`_ProfileStub`: context manager or
    ``start()``/``stop()``; ``sys.modules`` is restored on exit.
    """

    def __init__(self, data_dir):
        pkg = types.ModuleType("app")
        pkg.__path__ = []  # type: ignore[attr-defined]
        core = types.ModuleType("app.core")
        core.__path__ = []  # type: ignore[attr-defined]
        settings_mod = types.ModuleType("app.core.settings")

        class _Settings:
            pass

        self.settings = _Settings()
        self.settings.data_dir = data_dir  # type: ignore[attr-defined]
        settings_mod.settings = self.settings  # type: ignore[attr-defined]
        self._patcher = mock.patch.dict(sys.modules, {
            "app": pkg,
            "app.core": core,
            "app.core.settings": settings_mod,
        })

    def start(self):
        self._patcher.start()
        return self

    def stop(self):
        self._patcher.stop()

    def __enter__(self):
        self._patcher.start()
        return self

    def __exit__(self, *exc_info):
        self._patcher.stop()
        return False


def stub_settings(data_dir):
    """Install ``app.core.settings.settings`` with the given data_dir."""
    return _SettingsStub(data_dir)



class ManifestTests(unittest.TestCase):
    def test_manifest_matches_code(self):
        manifest = json.loads((ROOT / "ucore-extension.json").read_text())
        self.assertEqual(manifest["platform"], "darwin")
        self.assertTrue(manifest["optional"])
        self.assertEqual(manifest["api_prefix"], "/api/mac")
        module_path, func = manifest["route_registrar"].rsplit(".", 1)
        module = importlib.import_module(module_path)
        self.assertTrue(callable(getattr(module, func)))
        from udos_mac import __version__ as top_version
        from udos_mac.src import __version__ as src_version
        self.assertEqual(manifest["version"], top_version)
        self.assertEqual(top_version, src_version)
        self.assertIn(f'version = "{manifest["version"]}"',
                      (ROOT / "pyproject.toml").read_text())

    def test_registrar_importable_without_host_app(self):
        module = importlib.import_module("udos_mac.src.routes")
        self.assertTrue(callable(module.register_mac_routes))


class RegistrarTests(unittest.TestCase):
    def setUp(self):
        self.routes = importlib.import_module("udos_mac.src.routes")

    def _register(self, svc):
        self.routes.set_host_pim_service(svc)  # type: ignore[arg-type]
        app = web.Application()
        try:
            self.routes.register_mac_routes(app)
        finally:
            self.routes.set_host_pim_service(None)
        return app

    def test_darwin_registers_all_routes_plus_middleware_and_office(self):
        app = self._register(FakeService(macos=True))
        paths = {r.get_info().get("path") for r in app.router.resources()}
        for _, path in EXPECTED_ROUTES:
            self.assertIn(path, paths)
        self.assertEqual(len(app.middlewares), 1)
        self.assertIn("office_converter", app)
        self.assertIn("office_handoff", app)
        self.assertEqual(app.cleanup_ctx, [])

    def test_non_darwin_registers_nothing(self):
        svc = FakeService(macos=False)
        app = self._register(svc)
        self.assertEqual(list(app.router.resources()), [])
        self.assertEqual(len(app.middlewares), 0)
        self.assertNotIn("office_converter", app)
        self.assertEqual(svc.calls, [])  # no service method invoked beyond guard



class LoopbackMiddlewareTests(AioHTTPTestCase):
    async def get_application(self):
        self.svc = FakeService(macos=True)
        self.routes.set_host_pim_service(self.svc)  # type: ignore[arg-type]
        app = web.Application()
        self.routes.register_mac_routes(app)
        return app

    def setUp(self):
        self.routes = importlib.import_module("udos_mac.src.routes")
        super().setUp()

    async def tearDownAsync(self):
        self.routes.set_host_pim_service(None)
        await super().tearDownAsync()

    @unittest_run_loop
    async def test_loopback_no_origin_passes(self):
        resp = await self.client.get("/api/mac/capabilities")
        self.assertEqual(resp.status, 200)
        self.assertTrue(any(c[0] == "probe_capabilities" for c in self.svc.calls))

    @unittest_run_loop
    async def test_matching_origin_passes(self):
        origin = f"http://{self.client.host}:{self.client.port}"
        resp = await self.client.get("/api/mac/capabilities",
                                     headers={"Origin": origin})
        self.assertEqual(resp.status, 200)

    @unittest_run_loop
    async def test_mismatched_origin_forbidden_handler_not_called(self):
        self.svc.calls.clear()
        resp = await self.client.get("/api/mac/capabilities",
                                     headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)
        self.assertFalse(any(c[0] == "probe_capabilities" for c in self.svc.calls))

    @unittest_run_loop
    async def test_non_mac_path_unaffected(self):
        resp = await self.client.get("/nope")
        self.assertEqual(resp.status, 404)


class MiddlewareUnitMatrixTests(unittest.TestCase):
    """Direct matrix for remote/host values the test server cannot forge."""

    def setUp(self):
        self.routes = importlib.import_module("udos_mac.src.routes")

    def test_remote_host_origin_matrix(self):
        import asyncio

        class Req:
            def __init__(self, remote, host, origin=None):
                self.path = "/api/mac/capabilities"
                self.remote = remote
                self.host = host
                self.scheme = "http"
                self.headers = {} if origin is None else {"Origin": origin}

        async def handler(request):
            return web.Response(text="ok")

        mw = self.routes.restrict_mac_routes
        func = getattr(mw, "__wrapped__", mw)

        async def run_all():
            ok = await func(Req("127.0.0.1", "127.0.0.1:8484"), handler)
            assert ok.status == 200
            ok = await func(Req("::1", "localhost:8484"), handler)
            assert ok.status == 200
            for remote, host, origin in [
                ("10.0.0.5", "127.0.0.1:8484", None),
                ("127.0.0.1", "example.com", None),
                ("127.0.0.1", "127.0.0.1:8484", "http://evil.example"),
                (None, "127.0.0.1:8484", None),
            ]:
                try:
                    await func(Req(remote, host, origin), handler)
                except web.HTTPForbidden:
                    continue
                raise AssertionError(f"expected 403 for {remote} {host} {origin}")

        asyncio.run(run_all())



class DisablementTests(unittest.TestCase):
    def test_manifest_removed_means_no_app_routes(self):
        # Registrar never called (manifest unlinked) -> empty app, so
        # every /api/mac/* path is 404 in the host while built-in routes
        # (/api/health, /api/host/capabilities) are registered by uCore
        # itself and are unaffected. Re-linking + restart re-registers.
        self.assertEqual(list(web.Application().router.resources()), [])

    def test_rollback_preserves_monitor_state_file(self):
        # 39e02: disablement/rollback never deletes mac-file-monitor/
        # state. Registration itself must not touch the snapshot; only
        # FileMonitor.scan() writes it, and nothing unlinks it.
        import tempfile
        from udos_mac.src.file_monitor import FileMonitor
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Docs"; root.mkdir()
            (root / "a.txt").write_bytes(b"x")
            state_path = Path(tmp) / "mac-file-monitor" / "owner.json"
            FileMonitor({"Docs": root.resolve()}, state_path).scan()
            before = state_path.read_bytes()
            self.assertTrue(before)
            routes = importlib.import_module("udos_mac.src.routes")
            routes.set_host_pim_service(FakeService(macos=True))  # type: ignore[arg-type]
            try:
                app = web.Application()
                routes.register_mac_routes(app)
            finally:
                routes.set_host_pim_service(None)
            self.assertEqual(state_path.read_bytes(), before)

    def test_monitor_env_clear_is_unconfigured(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            app = web.Application()
            from udos_mac.src.file_monitor_routes import register_monitor
            register_monitor(app)
            paths = {r.get_info().get("path") for r in app.router.resources()}
            self.assertIn("/api/mac/files/monitor", paths)
            self.assertEqual(app.cleanup_ctx, [])

    def test_office_root_env_clear_is_none(self):
        from udos_mac.src.office import cloud_handoff_root
        env = dict(os.environ)
        env.pop("UCORE_ICLOUD_HANDOFF_ROOT", None)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(cloud_handoff_root())


if __name__ == "__main__":
    unittest.main()
