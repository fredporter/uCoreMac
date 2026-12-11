"""Host PIM and OS automation API endpoints for uCoreMac addon.

Provides endpoints for:
- Host capability discovery (/api/mac/capabilities)
- Active Safari tab discovery and research intake (/api/mac/safari/*)
- Apple Notes export (/api/mac/notes/export)
- Apple Reminders export (/api/mac/reminders/export)
- Host notification and speech (/api/mac/notify, /api/mac/say)
"""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import urlsplit

from aiohttp import web

from udos_mac.src.service import (
    ERROR_INVALID_INPUT,
    ERROR_PERMISSION_DENIED,
    ERROR_UNAVAILABLE,
    HostPIMService,
    annotate_error,
    classify_host_error,
)

log = logging.getLogger("udos_mac.api")

_ERROR_STATUS = {
    ERROR_PERMISSION_DENIED: 403,
    ERROR_UNAVAILABLE: 503,
    ERROR_INVALID_INPUT: 400,
}


def _error_code_for(result) -> str:
    if not isinstance(result, dict):
        return ""
    return str(result.get("error_code") or classify_host_error(result.get("error")))


def _status_for(result) -> int:
    """Map a service result to a typed HTTP status (1a60d decision 5).

    ok -> 200; permission_denied -> 403; unavailable -> 503;
    invalid_input -> 400; any other failure -> 500 (unchanged).
    """
    if isinstance(result, dict) and result.get("ok"):
        return 200
    return _ERROR_STATUS.get(_error_code_for(result), 500)


def _respond(result) -> web.Response:
    return web.json_response(annotate_error(result), status=_status_for(result))

_pim_service: HostPIMService | None = None


def get_host_pim_service() -> HostPIMService:
    global _pim_service
    if _pim_service is None:
        _pim_service = HostPIMService()
    return _pim_service


def set_host_pim_service(service: HostPIMService | None) -> None:
    global _pim_service
    _pim_service = service


async def handle_mac_capabilities(request: web.Request) -> web.Response:
    """GET /api/mac/capabilities — Discover host OS capabilities non-invasively."""
    svc = get_host_pim_service()
    caps = await asyncio.to_thread(svc.probe_capabilities)
    return web.json_response(caps)


async def handle_mac_safari_active(request: web.Request) -> web.Response:
    """GET /api/mac/safari/active — Query the URL and title of Safari's active tab."""
    svc = get_host_pim_service()
    data = await asyncio.to_thread(svc.get_active_safari_tab)
    data = annotate_error(data)
    if data.get("ok"):
        status = 200
    elif _error_code_for(data) == ERROR_PERMISSION_DENIED:
        status = 403
    elif not data.get("running"):
        # Not-running is a normal idle state (never launches Safari): 200,
        # unless the failure is a permission denial (typed 403 above).
        status = 200
    else:
        status = _status_for(data)
    return web.json_response(data, status=status)


async def handle_mac_safari_intake(request: web.Request) -> web.Response:
    """POST /api/mac/safari/intake — Ingest active Safari tab into research / feed."""
    try:
        body = await request.json()
    except Exception:
        body = {}

    notes = body.get("notes", "")
    svc = get_host_pim_service()
    result = await asyncio.to_thread(svc.intake_safari_to_research, notes=notes)
    result = annotate_error(result)

    if not result.get("ok"):
        code = _error_code_for(result)
        status = 403 if code == ERROR_PERMISSION_DENIED else 400
        return web.json_response(result, status=status)

    # Optionally ingest into feed if available
    try:
        from app.services.feed_store import FeedServer
        feed = FeedServer()
        card = result.get("card", {})
        await feed.ingest_activity(
            source="safari",
            type="research-card",
            title=card.get("title", ""),
            content=card.get("summary", ""),
            url=card.get("url", ""),
            importance=0.6,
            metadata=card,
        )
    except Exception as exc:
        log.debug("Could not record Safari intake to feed: %s", exc)

    return web.json_response(result)


async def handle_mac_notes_export(request: web.Request) -> web.Response:
    """POST /api/mac/notes/export — Export Markdown content to Apple Notes."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

    title = body.get("title", "").strip()
    if not title:
        return web.json_response({"ok": False, "error": "title is required"}, status=400)

    body_md = body.get("body", "")
    folder = body.get("folder")

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.export_to_apple_notes, title=title, body_markdown=body_md, folder=folder)
    return _respond(res)


async def handle_mac_reminders_export(request: web.Request) -> web.Response:
    """POST /api/mac/reminders/export — Export a task to Apple Reminders."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

    title = body.get("title", "").strip()
    if not title:
        return web.json_response({"ok": False, "error": "title is required"}, status=400)

    notes = body.get("notes", "")
    list_name = body.get("list_name")
    due_date = body.get("due_date")

    svc = get_host_pim_service()
    res = await asyncio.to_thread(
        svc.export_to_apple_reminders,
        title=title, notes=notes, list_name=list_name, due_date=due_date
    )
    return _respond(res)


async def handle_mac_reminders_intake(request: web.Request) -> web.Response:
    """GET /api/mac/reminders/intake — Query reminders from Apple Reminders."""
    list_name = request.query.get("list")
    limit_str = request.query.get("limit", "25")
    completed_str = request.query.get("completed", "false").lower()
    completed = completed_str in ("true", "1", "yes")

    try:
        limit = int(limit_str)
    except ValueError:
        limit = 25

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.intake_apple_reminders, list_name=list_name, limit=limit, completed=completed)
    return _respond(res)


async def handle_mac_notes_intake(request: web.Request) -> web.Response:
    """GET /api/mac/notes/intake — Query notes from Apple Notes."""
    folder = request.query.get("folder")
    limit_str = request.query.get("limit", "15")
    search = request.query.get("search")

    try:
        limit = int(limit_str)
    except ValueError:
        limit = 15

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.intake_apple_notes, folder=folder, limit=limit, search=search)
    return _respond(res)


async def handle_mac_notify(request: web.Request) -> web.Response:
    """POST /api/mac/notify — Dispatch a native host notification."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

    title = body.get("title", "uCore").strip()
    message = body.get("message", "").strip()
    subtitle = body.get("subtitle", "")

    if not message:
        return web.json_response({"ok": False, "error": "message is required"}, status=400)

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.notify, title=title, message=message, subtitle=subtitle)
    return _respond(res)


async def handle_mac_say(request: web.Request) -> web.Response:
    """POST /api/mac/say — Host OS speech synthesis."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

    text = body.get("text", "").strip()
    voice = body.get("voice")

    if not text:
        return web.json_response({"ok": False, "error": "text is required"}, status=400)

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.say, text=text, voice=voice)
    return _respond(res)


async def handle_mac_shortcuts(request: web.Request) -> web.Response:
    """GET /api/mac/shortcuts — List available host shortcuts."""
    svc = get_host_pim_service()
    shortcuts = await asyncio.to_thread(svc.list_shortcuts)
    return web.json_response({"ok": True, "shortcuts": shortcuts, "count": len(shortcuts)})


async def handle_mac_shortcuts_run(request: web.Request) -> web.Response:
    """POST /api/mac/shortcuts/run — Execute a host shortcut."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

    name = body.get("name", "").strip()
    if not name:
        return web.json_response({"ok": False, "error": "Shortcut name is required"}, status=400)

    input_text = body.get("input", "")
    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.run_shortcut, name=name, input_text=input_text)
    return _respond(res)


async def handle_mac_mail_archive(request: web.Request) -> web.Response:
    """POST /api/mac/mail/archive — Archive an email in Apple Mail."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

    message_id = body.get("message_id", "").strip()
    if not message_id:
        return web.json_response({"ok": False, "error": "message_id is required"}, status=400)

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.archive_apple_mail, message_id=message_id)
    return _respond(res)


async def handle_mac_mail_flag(request: web.Request) -> web.Response:
    """POST /api/mac/mail/flag — Flag an email in Apple Mail."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

    message_id = body.get("message_id", "").strip()
    try:
        flag_index = int(body.get("flag_index", 0))
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": "flag_index must be an integer"}, status=400)
    if not message_id:
        return web.json_response({"ok": False, "error": "message_id is required"}, status=400)

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.flag_apple_mail, message_id=message_id, flag_index=flag_index)
    return _respond(res)


async def handle_mail_intake(request: web.Request) -> web.Response:
    """POST /api/mac/mail/intake — Intake messages from Apple Mail."""
    try:
        body = await request.json() if request.can_read_body else {}
    except Exception:
        body = {}

    try:
        limit = int(body.get("limit", 25))
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": "limit must be an integer"}, status=400)
    unread_only = bool(body.get("unread_only", True))

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.intake_apple_mail, limit=limit, unread_only=unread_only)
    return _respond(res)


async def handle_imessage_intake(request: web.Request) -> web.Response:
    """POST /api/mac/imessage/intake — Intake recent chats from Apple Messages."""
    try:
        body = await request.json() if request.can_read_body else {}
    except Exception:
        body = {}

    try:
        limit = int(body.get("limit", 25))
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": "limit must be an integer"}, status=400)

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.intake_imessage, limit=limit)
    return _respond(res)


async def handle_reminders_sync_outbound(request: web.Request) -> web.Response:
    """POST /api/mac/reminders/sync-outbound — Export/sync tasks out to Apple Reminders."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON body"}, status=400)

    tasks = body.get("tasks", [])
    if not isinstance(tasks, list):
        return web.json_response({"ok": False, "error": "tasks must be a list"}, status=400)

    default_list = body.get("default_list", "uDos")

    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.sync_apple_reminders_outbound, tasks=tasks, default_list=default_list)
    return _respond(res)


async def handle_sync_status(request: web.Request) -> web.Response:
    """GET /api/mac/sync/status — Aggregate sync status for Apple PIM, Drive, BitChat mesh."""
    svc = get_host_pim_service()
    res = await asyncio.to_thread(svc.get_sync_status)
    return web.json_response(res)


@web.middleware
async def restrict_mac_routes(request: web.Request, handler):
    if request.path.startswith("/api/mac/"):
        origin = request.headers.get("Origin")
        host = urlsplit(f"//{request.host}").hostname
        loopback = {"127.0.0.1", "::1", "localhost"}
        if request.remote not in loopback or host not in loopback:
            raise web.HTTPForbidden()
        if origin is not None and origin != f"{request.scheme}://{request.host}":
            raise web.HTTPForbidden()
    return await handler(request)


def register_mac_routes(app: web.Application) -> None:
    """Register native routes on macOS."""
    if not get_host_pim_service().is_macos():
        return
    app.middlewares.append(restrict_mac_routes)
    from udos_mac.src.file_monitor_routes import register_monitor
    from udos_mac.src.office import cloud_handoff_root, office_converter

    register_monitor(app)

    app["office_converter"] = office_converter
    app["office_handoff"] = ("iCloud Drive", cloud_handoff_root)
    app.router.add_get("/api/mac/capabilities", handle_mac_capabilities, name="ucore-mac-capabilities")
    app.router.add_get("/api/mac/safari/active", handle_mac_safari_active)
    app.router.add_post("/api/mac/safari/intake", handle_mac_safari_intake)
    app.router.add_post("/api/mac/notes/export", handle_mac_notes_export)
    app.router.add_get("/api/mac/notes/intake", handle_mac_notes_intake)
    app.router.add_post("/api/mac/reminders/export", handle_mac_reminders_export)
    app.router.add_get("/api/mac/reminders/intake", handle_mac_reminders_intake)
    app.router.add_post("/api/mac/reminders/sync-outbound", handle_reminders_sync_outbound)
    app.router.add_post("/api/mac/notify", handle_mac_notify)
    app.router.add_post("/api/mac/say", handle_mac_say)
    app.router.add_get("/api/mac/shortcuts", handle_mac_shortcuts)
    app.router.add_post("/api/mac/shortcuts/run", handle_mac_shortcuts_run)
    app.router.add_post("/api/mac/mail/archive", handle_mac_mail_archive)
    app.router.add_post("/api/mac/mail/flag", handle_mac_mail_flag)
    app.router.add_post("/api/mac/mail/intake", handle_mail_intake)
    app.router.add_post("/api/mac/imessage/intake", handle_imessage_intake)
    app.router.add_get("/api/mac/sync/status", handle_sync_status)
    log.info("Host PIM routes registered: capabilities, safari, notes, reminders, notify, say, shortcuts, mail, imessage, sync-status")


