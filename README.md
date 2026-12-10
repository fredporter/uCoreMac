# uCoreMac

macOS platform addon for the uDos ecosystem. Provides Apple PIM integration,
Shortcuts execution, and Apple Intelligence capture as an optional uCore extension.

## Purpose & Scope

uCoreMac follows the same addon pattern as uCoreGoo (Google bridge): it is a
separate, optional plugin repository that extends uCore with platform-native
macOS capabilities. uCore core remains cross-platform; macOS-specific features
live here.

- **Apple PIM:** Safari tab intake, Apple Notes export/intake, Apple Reminders
  export/intake, Apple Mail archive/flag/intake, Apple Messages intake
- **macOS Shortcuts:** List and run shortcuts via the `shortcuts` CLI
- **Host notifications and speech:** `osascript` notifications and `say` TTS
- **Apple Intelligence bridge:** Scoped capture state machine
  (`propose → approve → submit`) in `intelligence.py`. It is **not yet wired
  to any route and creates no durable receipt** — state is in-memory only and
  lost on restart. Wiring routes plus uFlow's durable profile-scoped receipts
  is deferred to the parity/release work (see SnackMachine Apple
  Intelligence bridge plan); until then treat capture as a library-level
  contract under test, not an exposed endpoint.

## Repository Structure

```text
/
├── ucore-extension.json   # uCore extension manifest (optional plugin)
├── pyproject.toml         # Python packaging
├── README.md
├── udos_mac/
│   ├── AppleSummary.swift # On-device Foundation Models helper (uFlow step)
│   └── src/
│       ├── __init__.py
│       ├── service.py     # HostPIMService (macOS Apple Events via osascript)
│       ├── routes.py      # /api/mac/* route handlers + loopback middleware
│       ├── intelligence.py # Apple Intelligence capture bridge (in-memory)
│       ├── file_monitor.py # Working-folder metadata monitor (bounded state)
│       ├── file_monitor_routes.py # Monitor lifecycle + profile-gated route
│       └── office.py      # LibreOffice discovery + iCloud handoff root
├── tests/
│   ├── test_mac_bridge.py
│   ├── test_file_monitor.py
│   ├── test_host_pim_service.py    # Fake-runner PIM characterization
│   ├── test_extension_lifecycle.py # Manifest, Darwin guard, loopback, disablement
│   └── test_routes.py              # Route status table + monitor profile routing
└── .gitignore
```

## Installation

uCore discovers this checkout through `UCORE_EXTENSION_MANIFEST_PATHS` or
through a manifest link at
`UDOS_HOME/extensions/ucore-mac/ucore-extension.json`. Resolve `UDOS_HOME` from
uCore settings. Point the link at this repository's `ucore-extension.json`
and restart the existing uCore service. The extension uses uCore's Python
environment and lifecycle.

On the development Mac, verify `GET /api/health`,
`GET /api/mac/capabilities` and `GET /api/host/capabilities` on port 8484.
The Mac API is available through localhost. macOS may request Automation
permission when an Apple app is first used. The Shortcuts capture pilot
depends on uFlow's durable run contract and profile-scoped admission
(not yet wired — see Apple Intelligence bridge above).

To disable the extension, remove its discovery link
(`UDOS_HOME/extensions/ucore-mac/ucore-extension.json`) or its entry from
`UCORE_EXTENSION_MANIFEST_PATHS` and restart uCore. Then
`GET /api/health` and the built-in `GET /api/host/capabilities` still
respond, while `/api/mac/capabilities` returns 404. Re-linking the
manifest and restarting restores the Mac routes. The extension runs
inside the uCore service (no independent daemon); its only persistent
state is the optional file-monitor snapshot under the uCore data
directory (`mac-file-monitor/`, see below), which survives disablement
and is never deleted by the extension.

## API surface (`/api/mac/*`)

All 18 endpoints sit behind loopback middleware on Darwin only:
`request.remote` and `Host` must be loopback (`127.0.0.1`, `::1`,
`localhost`) and any `Origin` header must equal `scheme://host`. Absent
`Origin` (non-browser local clients) passes — so **any local process may
call these routes**; there is no per-profile check except on the monitor
route. On non-Darwin hosts the registrar registers nothing (no app is
invoked). Unavailable apps and macOS permission denials surface as
`{ok:false, error:<raw stderr>}` with these statuses: most handlers
`200`/`500`, Safari intake failure `400`, Safari active
not-running `200`, shortcuts list always `200` with an empty list on
failure. Validation failures (invalid JSON, missing required fields,
non-integer `limit`/`flag_index`) return JSON `400`.

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/mac/capabilities` | Non-invasive probe; never launches apps |
| GET | `/api/mac/safari/active` | Active tab; never launches Safari |
| POST | `/api/mac/safari/intake` | Research card + optional feed ingest |
| POST | `/api/mac/notes/export` | Markdown → Apple Notes |
| GET | `/api/mac/notes/intake` | Limit clamped to 50; body ≤1000 chars |
| POST | `/api/mac/reminders/export` | Auto-creates missing list |
| GET | `/api/mac/reminders/intake` | Limit clamped to 100 |
| POST | `/api/mac/reminders/sync-outbound` | `ok` if any task synced |
| POST | `/api/mac/mail/archive` | Inbox-only; marks read, moves to archive |
| POST | `/api/mac/mail/flag` | `flag_index` 0–6, `-1` clears |
| POST | `/api/mac/mail/intake` | Inbox messages |
| POST | `/api/mac/imessage/intake` | Last message per chat; no send path |
| GET | `/api/mac/shortcuts` | Always `200 {ok:true}` |
| POST | `/api/mac/shortcuts/run` | Runs a named shortcut |
| POST | `/api/mac/notify` | Native notification |
| POST | `/api/mac/say` | Speech synthesis |
| GET | `/api/mac/sync/status` | PIM/Drive/mesh status (Vault: `~/Documents/Vault`) |
| GET | `/api/mac/files/monitor` | Profile-gated (404 unless active profile owns it) |

## Platform Symmetry

| Platform | Addon Repository | Scope |
|----------|-----------------|-------|
| macOS | `uCoreMac` | Apple PIM, Shortcuts, Apple Intelligence |
| Linux | `uCoreLinux` | Zen/Firefox, notify-send, spd-say, desktop integration |

## iCloud Drive handoff

Set `UCORE_ICLOUD_HANDOFF_ROOT` in the uCore host service environment to
a dedicated, locally available folder inside Finder’s iCloud Drive. Restart
uCore and open Snackbar. Enter the relative file path to intake it to the
User Vault, or publish a versioned Markdown companion into the synced folder.
macOS handles iCloud sync. Install LibreOffice for iWork import, or export
Pages, Numbers, and Keynote files to text, CSV, and PowerPoint in iWork first.

## Working folder monitor

Set `UCORE_MAC_MONITOR_PROFILE` to the owning local profile ID and
`UCORE_MAC_MONITOR_ROOTS` to a JSON object of named absolute folder paths.
Choose only working folders the profile is allowed to observe. Avoid
overlapping roots, and use exported files for app-private notes.

The uCore service samples file metadata once a minute (a `cleanup_ctx`
task inside the uCore lifecycle, not a separate daemon).
`GET /api/mac/files/monitor` reports observations and allocated bytes to
the owner over the local connection; it returns 404 unless the active
profile matches `UCORE_MAC_MONITOR_PROFILE`. Clearing the environment
variables and restarting stops observation. Historical metadata stays in
the uCore data directory under `mac-file-monitor/` (bounded to 8 MiB per
profile) and is preserved across disablement.
## Apple Intelligence summary helper

uCoreMac owns the on-device Swift helper used by uFlow's
`summarise_excerpt` workflow step. Build it with a macOS SDK that includes
Foundation Models. Run the following from the uCoreMac checkout, with
`UDOS_HOME` set to the active uDOS runtime path.

```sh
: "${UDOS_HOME:?Set UDOS_HOME to the active runtime path}"
mkdir -p "$UDOS_HOME/tools"
xcrun swiftc -parse-as-library udos_mac/AppleSummary.swift \
  -o "$UDOS_HOME/tools/udos-apple-summary"
```

Set `UCORE_APPLE_SUMMARY_HELPER` to the resulting absolute executable path in
the uCore service environment. An active host owner can select
`provider: apple_on_device` in a uFlow summary step. The helper accepts a
bounded UTF-8 excerpt over standard input and returns the on-device draft on
standard output. Its only persistent cost is the compiled binary. Disable
affected schedules and withdraw the service setting before retiring it.
