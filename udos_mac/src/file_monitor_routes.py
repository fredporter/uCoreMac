"""Bind the optional monitor to the uCore macOS service lifecycle."""

import asyncio
import hashlib
import logging
import os

from aiohttp import web

from .file_monitor import FileMonitor, configured_roots

log = logging.getLogger(__name__)

SCAN_SECONDS = 60
SHUTDOWN_SECONDS = 5


def register_monitor(app: web.Application) -> None:
    owner = os.environ.get("UCORE_MAC_MONITOR_PROFILE", "").strip()
    raw = os.environ.get("UCORE_MAC_MONITOR_ROOTS", "{}")
    monitor = None
    error = ""
    try:
        roots = configured_roots(raw)
        if roots and not owner:
            error = "Set the local profile that owns the monitor"
        if owner and roots:
            from app.core.settings import settings

            key = hashlib.sha256(owner.encode()).hexdigest()[:24]
            monitor = FileMonitor(roots, settings.data_dir / "mac-file-monitor" / f"{key}.json")
    except (ValueError, OSError, RuntimeError):
        error = "Invalid working folder configuration"

    if monitor:
        async def lifecycle(_app):
            stop = asyncio.Event()

            async def observe():
                while not stop.is_set():
                    try:
                        await asyncio.to_thread(monitor.scan)
                    except Exception:
                        log.warning("Mac file monitor scan could not be recorded", exc_info=True)
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=SCAN_SECONDS)
                    except asyncio.TimeoutError:
                        pass

            task = asyncio.create_task(observe())
            yield
            stop.set()
            try:
                await asyncio.wait_for(task, timeout=SHUTDOWN_SECONDS)
            except asyncio.TimeoutError:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                log.warning(
                    "Mac file monitor scan did not stop within %s seconds", SHUTDOWN_SECONDS
                )

        app.cleanup_ctx.append(lifecycle)

    async def status(request):
        from app.api.connections_api import profile

        selected = profile(request)
        if owner and selected != owner:
            raise web.HTTPNotFound()
        if not monitor:
            return web.json_response({"configured": False, "error": error})
        try:
            return web.json_response({"configured": True, **await asyncio.to_thread(monitor.status)})
        except (OSError, ValueError):
            return web.json_response({"error": "Monitor status unavailable"}, status=503)

    app.router.add_get("/api/mac/files/monitor", status)
