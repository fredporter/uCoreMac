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
- **Apple Intelligence bridge:** Scoped capture from Shortcuts/Apple Intelligence
  into uCore via uFlow receipts (see SnackMachine Apple Intelligence bridge plan)

## Repository Structure

```text
/
├── ucore-extension.json   # uCore extension manifest (optional plugin)
├── pyproject.toml         # Python packaging
├── README.md
├── udos_mac/
│   └── src/
│       ├── __init__.py
│       ├── service.py     # HostPIMService (macOS Apple Events via osascript)
│       ├── routes.py      # /api/mac/* route handlers
│       └── intelligence.py # Apple Intelligence capture bridge
├── tests/
│   └── test_mac_bridge.py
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
depends on uFlow's durable run contract and profile-scoped admission.

To disable the extension, remove its discovery link or environment entry and
restart uCore. The existing uCore host API continues to use its built-in
service. The extension creates no independent service or data store.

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

The uCore service samples file metadata once a minute.
`GET /api/mac/files/monitor` reports observations and allocated bytes to
the owner over the local connection. Clearing the environment variables and
restarting stops observation. Historical metadata stays in the uCore data
directory under `mac-file-monitor`.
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
