"""Bounded, metadata-only observation of selected macOS working folders."""

from __future__ import annotations

import json
import os
import stat
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

PACKAGE_SUFFIXES = (
    ".app",
    ".bundle",
    ".framework",
    ".key",
    ".numbers",
    ".pages",
    ".photoslibrary",
    ".pkg",
    ".rtfd",
    ".scriv",
    ".sparsebundle",
    ".xcodeproj",
)
PLACEHOLDER_SUFFIX = ".icloud"
MAX_STATE_BYTES = 8 * 1024 * 1024
EVENT_LIMIT = 500


def configured_roots(raw: str) -> dict[str, Path]:
    value = json.loads(raw)
    if not isinstance(value, dict) or len(value) > 8:
        raise ValueError("Configure up to eight named folders")
    roots = {}
    for alias, name in value.items():
        if not alias.strip() or len(alias) > 64 or not isinstance(name, str):
            raise ValueError("Each folder requires a short name and an absolute path")
        path = Path(name).expanduser()
        if not path.is_absolute() or path in {Path("/"), Path.home()}:
            raise ValueError("Choose specific working folders")
        root = path.resolve()
        if root in {Path("/"), Path.home()}:
            raise ValueError("Choose specific working folders")
        if any(root.is_relative_to(existing) or existing.is_relative_to(root) for existing in roots.values()):
            raise ValueError("Choose folders that do not overlap")
        roots[alias] = root
    return roots


def placeholder_target(name: str) -> str | None:
    """Return the logical file name for an iCloud eviction placeholder."""
    body = name[1:-len(PLACEHOLDER_SUFFIX)]
    if name.startswith(".") and name.endswith(PLACEHOLDER_SUFFIX) and body:
        return body
    return None


def inventory(root: Path, *, entry_limit: int = 10_000, seconds: float = 2.0) -> tuple[dict, list[str]]:
    """Read directory metadata only. An incomplete scan cannot infer removals."""
    started = time.monotonic()
    entries = 0
    files: dict[str, dict] = {}
    placeholders: list[str] = []
    if root.is_symlink() or not root.is_dir():
        raise OSError("Working folder unavailable")
    folders = [root]
    while folders:
        folder = folders.pop()
        with os.scandir(folder) as listing:
            for item in listing:
                entries += 1
                if entries > entry_limit or time.monotonic() - started > seconds:
                    raise OSError("Scan exceeds the folder budget")
                path = Path(item.path)
                relative = path.relative_to(root).as_posix()
                if item.name.startswith("."):
                    target = placeholder_target(item.name)
                    if target:
                        placeholders.append((path.parent / target).relative_to(root).as_posix())
                    continue
                info = item.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    if item.name.endswith(PACKAGE_SUFFIXES):
                        files[relative] = {
                            "identity": [info.st_dev, info.st_ino, getattr(info, "st_birthtime", 0)],
                            "size": 0,
                            "modified_ns": info.st_mtime_ns,
                            "allocated_bytes": info.st_blocks * 512,
                            "type": "package",
                        }
                    else:
                        folders.append(path)
                elif stat.S_ISREG(info.st_mode):
                    files[relative] = {
                        "identity": [info.st_dev, info.st_ino, getattr(info, "st_birthtime", 0)],
                        "size": info.st_size,
                        "modified_ns": info.st_mtime_ns,
                        "allocated_bytes": info.st_blocks * 512,
                        "type": "file",
                    }
    return files, sorted(placeholders)


def differences(
    before: dict,
    after: dict,
    before_placeholders: list[str] | None = None,
    after_placeholders: list[str] | None = None,
) -> list[dict]:
    """Explain the change between two complete scans of the same folder."""
    evicted_now = set(after_placeholders or ())
    were_evicted = set(before_placeholders or ())
    removed = (before.keys() - after.keys()) - evicted_now
    added = (after.keys() - before.keys()) - were_evicted
    old_ids: dict[tuple, list[str]] = {}
    new_ids: dict[tuple, list[str]] = {}
    for paths, snapshot, identities in ((removed, before, old_ids), (added, after, new_ids)):
        for path in paths:
            identities.setdefault(tuple(snapshot[path]["identity"]), []).append(path)
    events = []
    for identity in old_ids.keys() & new_ids.keys():
        if len(old_ids[identity]) == len(new_ids[identity]) == 1:
            old, new = old_ids[identity][0], new_ids[identity][0]
            removed.remove(old)
            added.remove(new)
            events.append({"kind": "moved", "path": new, "previous_path": old})
    events.extend({"kind": "appeared", "path": path} for path in sorted(added))
    events.extend({"kind": "restored", "path": path} for path in sorted(after.keys() & were_evicted))
    events.extend({"kind": "evicted", "path": path} for path in sorted(before.keys() & evicted_now))
    events.extend({"kind": "disappeared", "path": path} for path in sorted(removed))
    for path in sorted(before.keys() & after.keys()):
        old, fresh = before[path], after[path]
        if any(old[key] != fresh[key] for key in ("identity", "modified_ns", "size")):
            events.append({"kind": "changed", "path": path})
        elif old["allocated_bytes"] != fresh["allocated_bytes"]:
            events.append({"kind": "allocation_changed", "path": path})
    return events



def bounded(state: dict, limit: int = MAX_STATE_BYTES) -> dict:
    """Drop per-file detail from the largest folder until the payload fits."""
    while len(json.dumps(state, ensure_ascii=True)) > limit:
        aliases = [alias for alias, row in state["roots"].items() if "files" in row]
        if not aliases:
            break
        alias = max(aliases, key=lambda name: len(state["roots"][name]["files"]))
        row = state["roots"][alias]
        row.pop("files", None)
        row.pop("placeholders", None)
        row["state"] = "oversized"
        row["error"] = "State exceeds the size budget"
        row["baseline"] = "stale"
    return state


class FileMonitor:
    def __init__(self, roots: dict[str, Path], state_path: Path, limit: int = MAX_STATE_BYTES):
        self.roots = roots
        self.state_path = state_path
        self.limit = limit

    def _read(self) -> dict:
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return {"roots": {}, "events": []}
        if not isinstance(state, dict):
            return {"roots": {}, "events": []}
        state.setdefault("roots", {})
        state.setdefault("events", [])
        return state

    def scan(self) -> None:
        old = self._read()
        current: dict = {"roots": {}, "events": []}
        stamp = datetime.now(timezone.utc).isoformat()
        for alias, root in self.roots.items():
            previous = old["roots"].get(alias) or {}
            if previous.get("root") != str(root):
                previous = {}
            try:
                files, placeholders = inventory(root)
                space = os.statvfs(root)
            except OSError as exc:
                current["roots"][alias] = {
                    **previous,
                    "root": str(root),
                    "state": "unavailable",
                    "error": exc.strerror or str(exc),
                    "baseline": "stale",
                }
                continue
            current["roots"][alias] = {
                "root": str(root),
                "state": "observed",
                "files": files,
                "placeholders": placeholders,
                "observed_at": stamp,
                "available_bytes": space.f_bavail * space.f_frsize,
                "baseline": "fresh",
            }
            if "files" in previous and previous.get("baseline") != "stale":
                current["events"].extend(
                    {**event, "folder": alias, "observed_at": stamp}
                    for event in differences(
                        previous["files"],
                        files,
                        previous.get("placeholders", []),
                        placeholders,
                    )
                )
        current["events"] = (
            [
                event
                for event in old["events"]
                if event.get("folder") in current["roots"]
                and (old["roots"].get(event.get("folder")) or {}).get("root")
                == current["roots"][event["folder"]]["root"]
            ]
            + current["events"]
        )[-EVENT_LIMIT:]
        bounded(current, self.limit)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.state_path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(json.dumps(current, ensure_ascii=True).encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
                temporary.replace(self.state_path)
            finally:
                temporary.unlink(missing_ok=True)

    def status(self) -> dict:
        state = self._read()
        folders = {}
        for alias, root in self.roots.items():
            row = state["roots"].get(alias) or {}
            if row.get("root") != str(root):
                row = {}
            folders[alias] = {
                key: value
                for key, value in row.items()
                if key not in {"files", "root", "placeholders"}
            }
            folders[alias].setdefault("state", "waiting")
            folders[alias].setdefault("evicted", len(row.get("placeholders", [])))
            if "files" in row and row.get("state") == "observed":
                review = sorted(
                    row["files"].items(), key=lambda item: (-item[1]["allocated_bytes"], item[0])
                )
                folders[alias]["review_candidates"] = [
                    {"path": name, "allocated_bytes": info["allocated_bytes"], "size": info["size"]}
                    for name, info in review
                    if info["allocated_bytes"] > 0
                ][:20]
        events = [
            event
            for event in state["events"]
            if event.get("folder") in self.roots
            and (state["roots"].get(event["folder"]) or {}).get("root")
            == str(self.roots[event["folder"]])
        ]
        return {"folders": folders, "events": events[-100:]}
