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

As a uCore extension, uCoreMac is loaded dynamically through uCore's extension
registry. It is optional — uCore operates fully without it.

```bash
# From the uCore host, extensions are discovered via the extension registry.
# uCoreMac registers /api/mac/* routes when loaded.
```

## Platform Symmetry

| Platform | Addon Repository | Scope |
|----------|-----------------|-------|
| macOS | `uCoreMac` | Apple PIM, Shortcuts, Apple Intelligence |
| Linux | `uCoreLin` | Zen/Firefox, notify-send, spd-say, desktop integration |
