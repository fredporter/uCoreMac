# uCoreMac release readiness — card 39e02

Status: **recorded, not released — verdict: not ready** (S5 below).
Publication remote confirmed:
`origin` = `https://github.com/fredporter/uCoreMac.git` (fetch + push,
`git remote -v`). That answers plan decision 1 (publication remote).
Nothing in this checkout is pushed by this card; push/PR remain operator
actions.

## Diff review against the pinned revision (subtask 1)

The round resumed at `7ff944c` ("docs(mac): parity evidence run 1 +
unsigned legacy checklist gate"). `git diff 25ae383..7ff944c --stat`
covers the whole 1a60d round: README matrix, gated harness, fake-runner
PIM/lifecycle/route tests, typed errors + bounds, stable Safari card
ids. Manifest diff vs `25ae383`: stale `entrypoint: udos_mac.setup`
removed, `route_registrar` corrected to
`udos_mac.src.routes.register_mac_routes`, dependency `ucore-flow` →
`uflow` (matches uCore's built-in `uflow` extension id). Discovery,
loopback middleware and the Darwin guard are covered by
`tests/test_extension_lifecycle.py` (real aiohttp test server, fake
service, no daemon, no subprocess).

`2175b` deployment evidence: no reference to `2175b` exists in this
checkout, in uCore `backend/app`, or in uCore `docs` — it is not
independently verifiable from here. The only deployment evidence is
`docs/PARITY_EVIDENCE.md` Run 1 (2026-12-11, pre-change host build).
Drift found and assigned:

| Drift | Disposition |
|---|---|
| README status table (`200`/`500`) vs routes typed `403/503/400` | **Fixed in this round** (`4a5578f`): typed contract adopted everywhere; Safari intake `unavailable` → `503`; all validation → `400` + `error_code: invalid_input`; README rewritten to match |
| `limit` silent fallback (GET intakes) vs README "`limit` → 400" | **Fixed in this round** (`4a5578f`): strict `400` on non-integer `limit`/`flag_index` on every route; valid limits still clamped by the service |
| Manifest `ucore-flow` → `uflow`, registrar/entrypoint fixes | Already correct at `7ff944c`; pinned by `ManifestTests` |
| Live host still running pre-fix build (oversize `say`/`notify` return `ok:true`; no `error_code`) | **Open, operator**: restart the uCore service on this checkout, then re-run the gated harness (Run 2) |

## Legacy-client parity (names from the primary checkout, read-only)

uCore still carries a duplicate host-PIM surface in
`backend/app/api/host_api.py` (17 handlers at `/api/host/*`, same
operations). Retirement of that duplicate stays **blocked** for 39e02
until the operator-signed checklist in `docs/PARITY_EVIDENCE.md` is
complete. Nothing is deleted by this card.

## Disable / revoke / state inventory (39e02 S1)

Every environment grant and every piece of state reachable from this
checkout, classified. "Revoke" differs per row — there is no single
switch. Three distinct disabled outcomes exist today:

1. **Extension off** (manifest unlinked / removed from
   `UCORE_EXTENSION_MANIFEST_PATHS`, then uCore restarted): all 18
   `/api/mac/*` routes return **404**; built-in `/api/health` and
   `/api/host/capabilities` survive.
2. **Wrong active profile** (extension on, monitor owner set): only
   `GET /api/mac/files/monitor` returns **404**; the other 17 routes
   are loopback-middleware only and still answer (decision D2(a) —
   accepted as a known limitation for this card, pending operator
   ratification; see §6 below).
3. **Monitor env cleared** (`UCORE_MAC_MONITOR_*` unset, restart):
   the monitor route stays registered and returns
   **`200 {"configured": false}`** for any profile — clearing the
   owner does *not* 404 the route. No scan task is started.

| Grant / state | Read where | Revoke / disable action | Effect of revocation | Survives disablement? |
|---|---|---|---|---|
| Extension discovery symlink `UDOS_HOME/extensions/ucore-mac/ucore-extension.json` | uCore host (not this repo) | Unlink symlink + restart uCore | All 18 `/api/mac/*` 404 | n/a (discovery only) |
| `UCORE_EXTENSION_MANIFEST_PATHS` entry | uCore host (not read by this repo) | Remove entry + restart uCore | Same as symlink removal | n/a |
| `UCORE_MAC_MONITOR_PROFILE` | `file_monitor_routes.py:19` (at registration) | Change/clear + restart | Owner set + wrong active profile → monitor 404; cleared → any profile gets `200 configured:false` | Snapshot file (below) untouched |
| `UCORE_MAC_MONITOR_ROOTS` | `file_monitor_routes.py:20` → `configured_roots()` | Clear/invalid + restart | Monitor unconfigured (`200 configured:false`); no `cleanup_ctx` task | Snapshot file untouched |
| Monitor snapshot `<settings.data_dir>/mac-file-monitor/<sha256(owner)[:24]>.json` (bounded 8 MiB, atomic replace) | `file_monitor_routes.py:30-31`, `file_monitor.py` | Nothing in this repo deletes it; owner change orphans the old hashed file (by design, undocumented until now — pinned in S2) | Registration/revoke cycles never modify it; only a running `FileMonitor.scan()` rewrites it | **Yes** — survives extension-off, env-clear and rollback |
| `UCORE_ICLOUD_HANDOFF_ROOT` | `office.py:13` (`cloud_handoff_root()`) | Clear/unset in host env (read per call, no restart strictly required here) | `cloud_handoff_root()` → `None`; `app["office_handoff"]` stays registered (pinned in S2) | n/a (no state) |
| `app["office_converter"]` / `app["office_handoff"]` | `routes.py:393-394` (set at registration) | Extension off (registrar never called) | Keys absent from host app | n/a |
| `UCORE_APPLE_SUMMARY_HELPER` + `$UDOS_HOME/tools/udos-apple-summary` binary | uFlow host step only (README § Apple Intelligence summary helper); no Python in this repo reads it | Remove binary and/or unset env in host; disable affected schedules first | uFlow `apple_on_device` summary step unavailable; Mac routes unaffected | Binary persists until operator removes it |
| In-memory capture bridge (`AppleIntelligenceBridge._pending`) | `intelligence.py:56`; not wired to any route | Process restart (state is in-memory only) | Pending/proposed captures lost; **no durable receipt exists here** | No — lost on restart (characterized) |
| User Vault files | Only reference: `get_sync_status` existence-checks `Path.home()/Documents/Vault` (`service.py:919`); bridge carries caller-supplied `vault://…` strings | Extension off does not touch the filesystem | **This extension writes no Vault files**; existing files remain whatever the host/`UDOS_HOME` resolution provides (operator sentinel check is S4) | Filesystem property — operator-verified in S4 |
| uFlow receipts | Manifest depends on `uflow`; code here never calls uFlow (bridge only records caller `run_id`/`file_path`) | n/a in this repo | Receipts from the Shortcuts capture pilot are uFlow-owned; survival is checked via the uFlow surface (S4), not claimed here | uFlow-side (S4) |
| macOS TCC / Automation grants (Safari, Notes, Reminders, Mail, Messages) | macOS grants them to the uCore host process | System Settings → Privacy & Security → Automation (operator step, D5 deferred) | Calls fail `-1743` → `permission_denied` → typed **403** (unit-pinned; live revocation not performed) | OS-side |
| Harness toggles `UDOS_MAC_LIVE`, `UDOS_MAC_BASE_URL`, `UDOS_MAC_SHORTCUT`, `UDOS_MAC_MAIL_MESSAGE_ID`, `UDOS_MAC_MAIL_APPROVE`, `UDOS_MAC_EVIDENCE`, `UDOS_MAC_TIMEOUT`, `UDOS_MAC_DISABLE_CHECK` | `scripts/verify_apple_parity.py` only | Unset / `=0` | Harness skips; no service grant involved | n/a |

Operator decisions D1–D8 (plan §6): this round implements the
recommended defaults — D2(a) accept current profile semantics as a
documented limitation, D5 defer live TCC revocation, D6 keep mail
archive/flag and shortcut naming out, D7 keep bridge wiring deferred
and check receipt survival uFlow-side only. Board placement (D1),
restart owner/window (D3), evidence sentinels (D4) and checklist
signer (D8) remain open operator actions; no production behaviour
change is made on the basis of assumed decisions.

## Disablement / rollback verification (subtask 4)

- Manifest removal is reversible: discovery is symlink/env-driven
  (`UDOS_HOME/extensions/ucore-mac/ucore-extension.json` →
  `/Users/fredbook/Code/uCoreMac/ucore-extension.json` on this host)
  plus `UCORE_EXTENSION_MANIFEST_PATHS`; removing either and restarting
  uCore drops all 18 `/api/mac/*` routes (404) while built-in
  `/api/health` and `/api/host/capabilities` survive. Pinned by
  `DisablementTests` (registrar-never-called) and the live probe below.
- Rollback preserves data: the only persistent state is the bounded
  file-monitor snapshot under `mac-file-monitor/`; registration never
  touches it (`test_rollback_preserves_monitor_state_file`). The
  extension has no independent daemon and deletes nothing.
- Unsupported hosts: `register_mac_routes` returns before registering
  anything, and every service entry point fails closed without invoking
  its runner (`test_non_darwin_registers_nothing`,
  `test_all_entry_points_fail_closed`).

## Capture wiring (subtask 4, plan decision 8)

Still **not wired** — deliberately. The SnackMachine contract
(`docs/APPLE_INTELLIGENCE_BRIDGE.md`, status: proposed) makes uCore
derive profile/destination/file name server-side and uFlow own
submission + receipts; `AppleIntelligenceBridge.submit_capture` only
records a caller `run_id`/`file_path` and does not match them against
the request (`tests/test_mac_bridge.py`, characterized). This round
adds the server-side guard that rejects empty `run_id`/`file_path`.
Route wiring waits on that contract landing in uCore/uFlow.

## Open operator decisions (plan §5, reconciled)

1. Publication remote — **confirmed**: `origin` =
   `https://github.com/fredporter/uCoreMac.git`. Push/PR still operator
   actions; this round does not push.
2. uFlow durable receipt contract + SnackMachine bridge — **open**:
   contract is proposed (see above); capture wiring deferred, bridge
   characterized in tests only.
3. Legacy-checklist signer + `docs/PARITY_EVIDENCE.md` — **open**:
   checklist remains unsigned; retirement blocked on it.
4. Mail destructive-test approval — **open**: Run 1 was read-only;
   archive/flag stay gated behind `UDOS_MAC_MAIL_APPROVE=1` + explicit
   test `message_id`.
5. TCC revoke/restore owner — **open**: only fake `-1743` shapes are
   covered (unit tests); no live revocation was performed.
6. Status-table truth — **settled in code this round** (`4a5578f`):
   typed `403/503/400` everywhere incl. Safari intake `503` and
   validation `error_code`; README updated. Operator ratification of
   the contract itself remains a board decision.
7. `limit` parsing — **settled in code this round** (`4a5578f`): strict
   `400 invalid_input` on non-integer `limit`/`flag_index`.
8. `destination`/`run_id` validation — **partially settled**: which side
   owns matching is defined by the SnackMachine contract (server/uFlow);
   the bridge now rejects empty `run_id`/`file_path`. Full matching
   belongs to the future wiring, not this in-memory bridge.

## Release verdict (39e02 S5)

**Not ready.** Nothing is released by this round: no version bump, tag,
push, or PR. Per-row verdict:

| Row | Verdict | Evidence |
|---|---|---|
| Extension removal → all 18 `/api/mac/*` 404, built-ins survive | **ready (offline)**; live S4 pending | S2 `ExtensionOffTests` (registrar-never-called on one app with built-ins); S3 probe `UDOS_MAC_DISABLE_EXPECT=disabled`. Live disable/restore unsigned (S4). |
| Profile grant revocation | **ready as documented limitation (D2(a))** | S2 matrix: wrong profile → monitor-only 404; owner-cleared → `200 configured:false`; owner-set + `profile() is None` → 404. Other 17 routes remain loopback-only by design. |
| Existing Vault files remain accessible | **not proven live** | This extension writes no Vault files (S1); sentinel hash check is operator S4 step 4 — unsigned. |
| uFlow receipts remain accessible | **not proven live; not issued here** | Bridge is in-memory, unwired; receipts are uFlow-owned (D7). Fetch check is S4 step 4 via the uFlow surface — unsigned. |
| Persistent state survives rollback | **ready (offline)** | S2 rollback cycles: snapshot bytes identical; owner change orphans, never deletes. Live hash check is S4 step 4. |
| Typed contract (`error_code`, 403/503/400) | **ready (offline + S0 gate)** | 137→155 tests green (fresh run `python3 -m unittest discover -s tests`, 2026-12-13; includes the two disable-check evidence-path tests); live host on `:8484` now serves the `messages` capability (S0 met 2026-12-12). |
| Legacy duplicate retirement (`backend/app/api/host_api.py`) | **BLOCKED** | Checklist line 5 unsigned; S4 signing lines 1–4 would not sign line 5. Nothing deleted. |
| Capture route wiring | **deferred** | SnackMachine contract still proposed; bridge characterized only. |

Blockers remaining after this round (explicit): S4 operator run +
signatures (lines 1–4 and line 5 separately), capture contract
landing in uCore/uFlow, live TCC revocation (D5) and mail
archive/flag approval (D6) still open. Retirement of the legacy
duplicate stays **BLOCKED** for 39e02+.
