"""Disable / revoke / state-survival matrix (39e02 S2).

Offline only: real aiohttp test server + the existing FakeService /
stub_profile patterns (tests/test_extension_lifecycle.py). No
subprocess, no Apple-app calls, no live host. Each case is named
``test_<revoke>_<expected>`` per plan S2 acceptance. Zero production
diff is the invariant for this subtask — behaviour is characterized
as-is, including the D2(a) semantics: revoking the monitor profile
gates only the monitor route; clearing the owner yields
``200 {configured: false}`` for any profile.

Cross-referenced, not duplicated (plan S2.2/4/9): non-Darwin
registers nothing and monitor matching/wrong profile are pinned in
test_extension_lifecycle.py / test_routes.py; bridge restart-loss is
pinned in test_mac_bridge.py::test_restart_loss_fresh_instance.

Case 6 (profile() is None) and the register→env-clear→re-register
rollback cycle run here because the primary checkout's
``connections_api.profile()`` cannot be imported from this snapshot;
``stub_profile(None)`` exercises the same ``selected != owner``
guard. Registration itself never touches the monitor snapshot —
only ``FileMonitor.scan()`` writes it.
"""

from __future__ import annotations

import hashlib
import importlib
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, unittest_run_loop

try:
    from test_extension_lifecycle import (
        EXPECTED_ROUTES,
        FakeService,
        stub_profile,
    )
except ImportError:  # ``tests.test_routes`` module path
    from tests.test_extension_lifecycle import (
        EXPECTED_ROUTES,
        FakeService,
        stub_profile,
    )


class _SettingsStub:
    """Stub ``app.core.settings.settings`` via ``mock.patch.dict``.

    Context manager or ``start()``/``stop()``; ``sys.modules`` is
    restored on exit so nothing leaks between tests.
    """

    def __init__(self, data_dir: Path):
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


def _stub_settings(data_dir: Path):
    """Install ``app.core.settings.settings`` with a temp data_dir."""
    return _SettingsStub(data_dir)


def _register(app, svc=None):
    routes = importlib.import_module("udos_mac.src.routes")
    routes.set_host_pim_service(svc or FakeService(macos=True))  # type: ignore[arg-type]
    try:
        routes.register_mac_routes(app)
    finally:
        routes.set_host_pim_service(None)
    return app


class ExtensionOffTests(AioHTTPTestCase):
    """S2.1: built-ins composed with the extension; registrar never
    called (manifest unlinked) → mac routes 404, built-ins survive."""

    async def get_application(self):
        app = web.Application()
        app.router.add_get("/api/health",
                           lambda r: web.json_response({"status": "ok"}))
        app.router.add_get("/api/host/capabilities",
                           lambda r: web.json_response({"os": "darwin"}))
        # Registrar deliberately NOT called — this is the disabled state.
        return app

    @unittest_run_loop
    async def test_extension_off_builtins_survive_mac_404(self):
        for path in ("/api/health", "/api/host/capabilities"):
            resp = await self.client.get(path)
            self.assertEqual(resp.status, 200, path)
        for method, path in sorted(EXPECTED_ROUTES):
            if method == "GET":
                resp = await self.client.get(path)
            else:
                resp = await self.client.post(path, json={})
            self.assertEqual(resp.status, 404, f"{method} {path}")
        self.assertEqual(len(list(self.client.app.router.resources())), 2)


class MonitorEnvClearedTests(AioHTTPTestCase):
    """S2.3/5: env cleared → route present, 200 configured:false for
    any profile (incl. arbitrary and None), no cleanup_ctx, no state
    file created. Registration must not create the snapshot."""

    async def get_application(self):
        self._profile_stub = stub_profile("any-profile").start()
        env = {k: v for k, v in os.environ.items()
               if k not in ("UCORE_MAC_MONITOR_PROFILE", "UCORE_MAC_MONITOR_ROOTS")}
        self._env_patch = mock.patch.dict(os.environ, env, clear=True)
        self._env_patch.start()
        self._tmp = tempfile.TemporaryDirectory()
        self._settings_stub = _stub_settings(
            Path(self._tmp.name) / "data").start()
        app = web.Application()
        _register(app)
        return app

    async def tearDownAsync(self):
        self._settings_stub.stop()
        self._profile_stub.stop()
        self._env_patch.stop()
        self._tmp.cleanup()
        await super().tearDownAsync()

    def _data_dir(self) -> Path:
        return Path(self._tmp.name) / "data"

    @unittest_run_loop
    async def test_monitor_env_cleared_200_not_configured_any_profile(self):
        resp = await self.client.get("/api/mac/files/monitor")
        self.assertEqual(resp.status, 200)
        body = await resp.json()
        self.assertFalse(body["configured"])
        self._profile_stub.set("someone-else")
        resp = await self.client.get("/api/mac/files/monitor")
        self.assertEqual(resp.status, 200)
        self.assertFalse((await resp.json())["configured"])
        self._profile_stub.set(None)
        resp = await self.client.get("/api/mac/files/monitor")
        self.assertEqual(resp.status, 200)
        self.assertFalse((await resp.json())["configured"])
        self._profile_stub.set("any-profile")

    @unittest_run_loop
    async def test_monitor_env_cleared_no_task_no_state_file(self):
        self.assertEqual(self.client.app.cleanup_ctx, [])
        # Registration alone must not create the data dir or snapshot.
        self.assertFalse((self._data_dir() / "mac-file-monitor").exists())


class MonitorOwnerSetProfileNoneTests(AioHTTPTestCase):
    """S2.6: owner set + profile() is None → 404 (same guard as a
    wrong profile: ``selected != owner``)."""

    async def get_application(self):
        self._profile_stub = stub_profile(None).start()
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name) / "Docs"
        root.mkdir()
        env = dict(os.environ)
        env["UCORE_MAC_MONITOR_PROFILE"] = "owner-profile"
        env["UCORE_MAC_MONITOR_ROOTS"] = f'{{"work": "{root}"}}'
        self._env_patch = mock.patch.dict(os.environ, env, clear=True)
        self._env_patch.start()
        self._settings_stub = _stub_settings(
            Path(self._tmp.name) / "data").start()
        app = web.Application()
        _register(app)
        return app

    async def tearDownAsync(self):
        self._settings_stub.stop()
        self._profile_stub.stop()
        self._env_patch.stop()
        self._tmp.cleanup()
        await super().tearDownAsync()

    @unittest_run_loop
    async def test_monitor_owner_set_profile_none_404(self):
        resp = await self.client.get("/api/mac/files/monitor")
        self.assertEqual(resp.status, 404)


class ICloudHandoffRevokeTests(unittest.TestCase):
    """S2.7: UCORE_ICLOUD_HANDOFF_ROOT cleared → cloud_handoff_root()
    is None while app["office_handoff"] remains registered."""

    def test_iclould_root_cleared_none_but_handoff_registered(self):
        from udos_mac.src.office import cloud_handoff_root

        with tempfile.TemporaryDirectory() as tmp:
            with _stub_settings(Path(tmp) / "data"):
                env = {k: v for k, v in os.environ.items()
                       if k != "UCORE_ICLOUD_HANDOFF_ROOT"}
                with mock.patch.dict(os.environ, env, clear=True):
                    app = web.Application()
                    _register(app)
                    self.assertIn("office_handoff", app)
                    self.assertIsNone(cloud_handoff_root())
                    # The registered callable is cloud_handoff_root itself.
                    self.assertIs(app["office_handoff"][1], cloud_handoff_root)

    def test_iclould_root_set_resolves_when_dir_exists(self):
        from udos_mac.src.office import cloud_handoff_root

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env["UCORE_ICLOUD_HANDOFF_ROOT"] = tmp
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(cloud_handoff_root(), Path(tmp).resolve())


class RollbackPreservesStateTests(unittest.TestCase):
    """S2.8: snapshot bytes identical across register → env-clear →
    re-register cycles; owner change orphans (never deletes) the old
    hashed snapshot file."""

    def test_rollback_snapshot_identical_across_reregister_cycles(self):
        from udos_mac.src.file_monitor import FileMonitor

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Docs"
            root.mkdir()
            (root / "a.txt").write_bytes(b"x")
            data_dir = Path(tmp) / "data"
            key = hashlib.sha256(b"owner-profile").hexdigest()[:24]
            state_path = data_dir / "mac-file-monitor" / f"{key}.json"
            FileMonitor({"Docs": root.resolve()}, state_path).scan()
            before = state_path.read_bytes()
            self.assertTrue(before)

            with _stub_settings(data_dir):
                env_on = dict(os.environ)
                env_on["UCORE_MAC_MONITOR_PROFILE"] = "owner-profile"
                env_on["UCORE_MAC_MONITOR_ROOTS"] = f'{{"work": "{root}"}}'
                env_off = {k: v for k, v in os.environ.items()
                           if k not in ("UCORE_MAC_MONITOR_PROFILE",
                                        "UCORE_MAC_MONITOR_ROOTS")}
                for env in (env_on, env_off, env_on):
                    with mock.patch.dict(os.environ, env, clear=True):
                        app = web.Application()
                        _register(app)
                        # Registration never scans or rewrites the snapshot.
                        self.assertEqual(state_path.read_bytes(), before)

    def test_owner_change_orphans_old_snapshot_unchanged(self):
        from udos_mac.src.file_monitor import FileMonitor

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Docs"
            root.mkdir()
            (root / "a.txt").write_bytes(b"x")
            data_dir = Path(tmp) / "data"

            def _path(owner: str) -> Path:
                key = hashlib.sha256(owner.encode()).hexdigest()[:24]
                return data_dir / "mac-file-monitor" / f"{key}.json"

            old_path = _path("owner-profile")
            FileMonitor({"Docs": root.resolve()}, old_path).scan()
            before = old_path.read_bytes()

            with _stub_settings(data_dir):
                env = dict(os.environ)
                env["UCORE_MAC_MONITOR_PROFILE"] = "other-owner"
                env["UCORE_MAC_MONITOR_ROOTS"] = f'{{"work": "{root}"}}'
                with mock.patch.dict(os.environ, env, clear=True):
                    app = web.Application()
                    _register(app)
            new_path = _path("other-owner")
            self.assertNotEqual(old_path, new_path)
            # Orphaned, not deleted; the new owner's file is not
            # created by registration alone (no scan ran).
            self.assertEqual(old_path.read_bytes(), before)
            self.assertFalse(new_path.exists())


if __name__ == "__main__":
    unittest.main()


