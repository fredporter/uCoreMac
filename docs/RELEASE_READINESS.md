# uCoreMac release readiness — card 39e02

Status: **recorded, not released.** Publication remote confirmed:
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
