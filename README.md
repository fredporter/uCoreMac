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
  lost on restart. Per the SnackMachine Apple Intelligence bridge
  contract (proposed), uCore derives the active profile/destination,
  generates the Vault file name server-side, and uFlow owns submission,
  execution and receipts; `submit_capture` therefore only records a
  caller-supplied `run_id`/`file_path` and **does not match them against
  the request** (empty values are rejected). Route wiring is deferred
  until that contract lands (39e02); until then treat capture as a
  library-level contract under test, not an exposed endpoint.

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
│   ├── test_routes.py              # Route status table + monitor profile routing
│   ├── test_disablement_revoke.py  # 39e02 disable/revoke/state matrix (offline)
│   └── test_parity_harness.py      # Gated harness skip/bounds + disable-check (no live calls)
├── scripts/
│   └── verify_apple_parity.py      # Gated live parity harness (UDOS_MAC_LIVE=1)
├── docs/
│   ├── PARITY_EVIDENCE.md          # Generated live-run evidence (see below)
│   └── RELEASE_READINESS.md        # 39e02 release record (remote confirmed, gate open)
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
and is never deleted by the extension. Note the three distinct
disabled outcomes — extension off (all 18 routes 404), wrong active
profile (monitor route only 404), and monitor env cleared (monitor
`200 {"configured": false}`) — classified grant-by-grant in
`docs/RELEASE_READINESS.md` § "Disable / revoke / state inventory".

## API surface (`/api/mac/*`)

All 18 endpoints sit behind loopback middleware on Darwin only:
`request.remote` and `Host` must be loopback (`127.0.0.1`, `::1`,
`localhost`) and any `Origin` header must equal `scheme://host`. Absent
`Origin` (non-browser local clients) passes — so **any local process may
call these routes**; there is no per-profile check except on the monitor
route. On non-Darwin hosts the registrar registers nothing (no app is
invoked). Failures surface as `{ok:false, error:<raw stderr>,
error_code}` with typed statuses: `permission_denied` → `403`,
`unavailable` → `503`, `invalid_input` → `400`, any other failure
→ `500`. Exceptions kept deliberately: Safari active not-running
→ `200` (idle state, never launches Safari) and shortcuts list
always `200 {ok:true}` with an empty list on failure. All validation
failures (invalid JSON, missing required fields, non-integer
`limit`/`flag_index` on any route) return JSON `400` with
`error_code: invalid_input`.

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

## Apple parity verification (card 1a60d)

`scripts/verify_apple_parity.py` is the gated live harness. Without
`UDOS_MAC_LIVE=1` it makes no calls and prints `{"mode": "skipped"}`.
Live runs use test data prefixed `[uCoreMac-parity-<uuid>]` only:

```sh
UDOS_MAC_LIVE=0 python3 scripts/verify_apple_parity.py   # skipped, no Apple calls
UDOS_MAC_LIVE=1 UDOS_MAC_BASE_URL=http://127.0.0.1:8484 \
  UDOS_MAC_SHORTCUT='<benign echo shortcut name>' \
  python3 scripts/verify_apple_parity.py                 # evidence -> docs/PARITY_EVIDENCE.md
UDOS_MAC_DISABLE_CHECK=1 UDOS_MAC_DISABLE_EXPECT=enabled \
  python3 scripts/verify_apple_parity.py                 # 39e02 read-only GET probe (0=pass, 1=mismatch, 2=refused)
UDOS_MAC_DISABLE_CHECK=1 UDOS_MAC_DISABLE_EXPECT=disabled \
  python3 scripts/verify_apple_parity.py                 # after unlinking manifest + restart (health/host 200, mac 404)
```

| Area | Live step | Unit evidence (fake runner) | Operator note / gap |
|------|-----------|-----------------------------|---------------------|
| Safari | active tab + intake, sha256 card id asserted | `-1743`, not-running, card shape | Open Safari on the test page first |
| Notes | export test note -> intake `?search=<token>` | escaping, folder, clamp 50 | **No delete API** — delete the prefixed test note manually |
| Reminders | export to `uCoreMac-parity` list -> intake; sync-outbound x3 | list-create, clamp 100, partial failure | Delete test items/list manually afterwards |
| Notify / Say | one short message/phrase each | success/unavailable | Bounded: see ceilings below |
| Shortcuts | list + run operator-named benign echo shortcut | missing CLI, `-1743` | Set `UDOS_MAC_SHORTCUT`; list-only if unset |
| Mail / Messages | **read-only intake first pass** (unread true/false; last message per chat) | archive/flag/intake, `-1743` shape | Archive/flag are destructive: only with `UDOS_MAC_MAIL_APPROVE=1` + explicit `UDOS_MAC_MAIL_MESSAGE_ID` test message, reverted after |

**Permission denial (TCC/Automation).** Revoke Automation permission for
Safari, Notes, Reminders, Mail, Messages under System Settings > Privacy
& Security > Automation, re-run the harness, then restore. Expected:
every affected call returns `ok:false` with a typed `error_code`
(`permission_denied` / `unavailable` / `invalid_input`); the probe never
launches an app and the service never crashes. Unit tests cover the fake
`-1743` shape for all surfaces including Messages.

**Bounded execution.** Say <=500 chars, Notify title <=200 / message
<=1000, Shortcut input <=4096 / output truncated to 8192, intake limits
clamped (Notes 50, Reminders/Mail/Messages 100), runner timeout 10s.
Oversize input is rejected with `ok:false` + `error_code: invalid_input`
(never an unbounded subprocess); see `docs/PARITY_EVIDENCE.md`.

**Disabled-extension + legacy-client parity (gate, no deletion here).**
Remove the manifest link (`UDOS_HOME/extensions/ucore-mac/…` or the
`UCORE_EXTENSION_MANIFEST_PATHS` entry), restart uCore, then:
`GET /api/health` and `GET /api/host/capabilities` still OK while
`GET /api/mac/capabilities` returns **404**. Re-link and restart to
restore. Then compare all 18 routes line-by-line against the legacy
client in the primary checkout (operator-signed checklist in
`docs/PARITY_EVIDENCE.md`). **Retirement of duplicate macOS code stays
blocked for card 39e02 until that checklist is signed — nothing is
deleted by this card.** 39e02 release verdict: **not ready / not
released** (offline matrix ready; live S4 run unsigned) — see
`docs/RELEASE_READINESS.md` § S5.

Three disabled outcomes (39e02 S1/S2, pinned offline):

| Action | `/api/health` + host caps | `/api/mac/*` (other 17) | `/api/mac/files/monitor` |
|---|---|---|---|
| Extension off (manifest removed + restart) | 200 | **404** (route gone) | **404** (route gone) |
| Wrong active profile (owner set) | 200 | 200 (loopback only) | **404** (profile-gated) |
| Monitor env cleared (+ restart) | 200 | 200 | **200 `{"configured": false}`** |

Use the read-only probe to observe each state:
`UDOS_MAC_DISABLE_CHECK=1 UDOS_MAC_DISABLE_EXPECT=enabled|disabled
python3 scripts/verify_apple_parity.py` (GET-only; exit 0 pass /
1 mismatch / 2 evidence-path refused).

Out of scope here (deferred): wiring `AppleIntelligenceBridge` to routes
(destination/`run_id` validation is a pre-wiring blocker), Swift helper
build, file-monitor/office changes, Linux fallback removal.

### Flagged Reminders

`GET /api/mac/reminders/intake?list=Tour&flagged_only=true` reads flagged,
incomplete reminders from the named list. The native query applies the flag
before the result limit. Omit `flagged_only` for both flagged and unflagged
items. Use `completed=true` to read completed items instead. Each result
includes its native `flagged` value. This endpoint performs a one-time read.
Configure persistent list selections and binder destinations in uCore Connections.
