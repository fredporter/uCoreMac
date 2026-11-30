"""Discover LibreOffice for local macOS office conversion."""
from pathlib import Path
import os
from shutil import which


def office_converter() -> str | None:
    bundled = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    return which("soffice") or (str(bundled) if bundled.is_file() else None)


def cloud_handoff_root() -> Path | None:
    configured = os.environ.get("UCORE_ICLOUD_HANDOFF_ROOT", "").strip()
    if not configured:
        return None
    candidate = Path(configured).expanduser()
    return candidate.resolve() if candidate.is_absolute() and candidate.is_dir() else None
