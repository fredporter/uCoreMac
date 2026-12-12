# uCoreMac Apple parity evidence — card 1a60d

Generated evidence from the gated harness (`scripts/verify_apple_parity.py`)
plus the operator checklist. The harness overwrites this file on each live
run; the checklist section below is preserved by hand after each run.

## Run 1 — 2026-12-11 (host: 127.0.0.1:8484, pre-change uCore build)

Test prefix `[uCoreMac-parity-09832393]`. Evidence table:

| Step | HTTP | ok | Notes |
|------|------|----|-------|
| probe:initial / permission-surface / final | 200 | — | capabilities probe OK; `messages` capability absent in running pre-fix build (expected — CP2 fix not yet in the running host) |
| safari:active | 200 | true | Safari running, active tab returned |
| safari:intake | 200 | true | sha256 card id `card_safari_2bcd945a` matched expected |
| notes:export | 200 | true | test note created (manual cleanup needed) |
| notes:intake-search | 0 | false | transport timed out at 10s harness timeout; server-side JXA still running (Notes store scan is slow on this host) — **parity finding: needs longer allowance or a bounded scan** |
| reminders:export | 200 | true | test list `uCoreMac-parity` used |
| reminders:intake | 0 | false | transport timed out (same slow-JXA class as Notes intake) |
| reminders:sync-outbound(x3) | 200 | true | `synced_count: 3` |
| notify | 200 | true | delivered |
| say | 200 | true | spoken |
| shortcuts:list | 200 | true | 12 shortcuts |
| shortcuts:run | — | skipped | no `UDOS_MAC_SHORTCUT` benign echo shortcut supplied — operator to name one and re-run |
| bounds:say-oversize / notify-oversize | 200 | true | running host is pre-fix build (no bounds yet); unit tests pin rejection on the new code |
| bounds:notes/reminders-intake-limit-999 | 0 | false | transport timed out (slow intake, see above); clamp itself is unit-tested (50/100) |
| bounds:mail-intake-limit-999 | 500 | false | `Error: Can't get object.` from Mail JXA against the live host — recorded as-is; untyped on pre-fix build |
| bounds:imessage-intake-limit-999 | 200 | true | 100 items returned (clamp holds live) |
| mail:intake(unread_only=true/false) | 0 | false | transport timed out (slow Mail JXA scan) — read-only pass incomplete on time, no mutation made |
| messages:intake(last-per-chat) | 200 | true | 5 chats, last-message only, no send path |
| mail:destructive | skipped | — | archive/flag not run: requires explicit `UDOS_MAC_MAIL_APPROVE=1` + test `UDOS_MAC_MAIL_MESSAGE_ID` |
| disable-check:health | 200 | — | `"status": "ok"` |

Cleanup (manual): delete the `[uCoreMac-parity-09832393]` note and the
`uCoreMac-parity` reminder test items. Notes/Reminders expose no delete
API in this service.

## Run 2 — 2026-12-12, code-vs-live spot check (no new live mutations)

Automated suite: `137 passed` (`python3 -m pytest tests -q` and
`python3 -m unittest discover -s tests`). Gated harness without
`UDOS_MAC_LIVE=1`: `{"mode": "skipped", ...}`, exit 0 — zero Apple calls.

Read-only probes against the running host `127.0.0.1:8484`:

| Step | Result |
|---|---|
| `GET /api/health` | `200 {"status":"ok","service":"uCore","version":"4.13.1"}` |
| `GET /api/host/capabilities` | `200` (built-in host route) |
| `GET /api/mac/capabilities` | `200`, pre-fix build: no `messages` capability key (Run 1 finding 2 reconfirmed) |
| `GET /api/mac/shortcuts` | `200`, 12 shortcuts |
| `GET /api/mac/safari/active` | `200 {ok:true, running:true}` (no launch) |
| `POST /api/mac/say` (600 chars) | `200 {ok:true}` — **pre-fix build live**; oversize bounds exist only in this checkout until the service restarts on it |
| `POST /api/mac/notify` (title 5000 chars) | `200 {ok:true}` — same pre-fix note |
| `POST /api/mac/mail/intake {limit:"banana"}` | `400 {ok:false,error:"limit must be an integer"}` (no `error_code` on pre-fix build) |
| `GET /api/mac/notes/intake?limit=banana` | `200` + items on pre-fix build (silent fallback); strict `400 invalid_input` is pinned by unit tests on this checkout (`4a5578f`) |

Conclusion: the running host has **not** restarted onto this checkout.
Restart the uCore service (it discovers this checkout via the
`UDOS_HOME/extensions/ucore-mac/` symlink), then re-run
`UDOS_MAC_LIVE=1 python3 scripts/verify_apple_parity.py` for a true
Run 2. No Notes/Reminders/Mail/Safari mutations were made in this run;
Run 1's manual cleanup items still stand.

## Findings carried forward

1. Notes/Reminders/Mail intake JXA scans exceed a 10s client budget on
   this host (server runner timeout is also 10s). Re-run live after the
   CP2/CP3 build is installed in the host with a longer harness timeout,
   or bound the JXA scan server-side. Do not claim intake parity from
   this run.
2. Typed errors (`error_code`, 403/503/400 mapping) and the `messages`
   capability exist in this checkout but were not live in the running
   host for Run 1. Re-run after host update to verify live.
3. Mail intake returned an untyped JXA error live (`Can't get object.`);
   with CP2/CP3 it should surface as typed `error_code`.

## Disabled-extension + legacy-client checklist (gate — UNSIGNED)

- [ ] Operator removes manifest link / `UCORE_EXTENSION_MANIFEST_PATHS` entry, restarts uCore.
- [ ] `GET /api/health` still 200 and `GET /api/host/capabilities` still 200.
- [ ] `GET /api/mac/capabilities` returns **404** while disabled.
- [ ] Operator re-links manifest, restarts uCore, Mac routes restored (18 routes).
- [ ] Line-by-line comparison of all 18 routes against the legacy client in the primary checkout (paths, methods, auth, response shapes) — operator in the primary checkout, cannot be decided from this snapshot.
- [ ] Signed: ____________________  Date: ____________

**Retirement of duplicate macOS code is BLOCKED for card 39e02 until this
checklist is signed. Nothing is deleted by card 1a60d.**

## Operator decisions still open (plan §6)

Reconciled 2026-12-12 (see `docs/RELEASE_READINESS.md` for the full
record):

1. Test-data cleanup: manual deletion accepted (default in harness) vs throwaway profile — **pending**.
2. Mail archive/flag live test: not approved in Run 1 (read-only only) — **pending explicit approval**.
3. Benign echo Shortcut name for `shortcuts:run`: none supplied — **pending**.
4. TCC revocation procedure owner/host: not exercised in Run 1 or Run 2 (unit-faked `-1743` only) — **pending; do not revoke on the shared dev host without confirming impact**.
5. Typed status contract: implemented in this checkout as `error_code` + 403/503/400, incl. Safari intake `503`, validation `error_code`, and strict `limit` parsing (`4a5578f`) — **pending operator ratification; live verification pending host restart**.
6. Retirement scope list from primary checkout — **pending (outside snapshot)**.
7. Live host: Run 1 and Run 2 used the local dev host `127.0.0.1:8484`, still on the pre-fix build at Run 2.
8. Intelligence wiring: out of scope (confirmed by plan deferral); bridge now rejects empty `run_id`/`file_path`, matching remains with the future uCore/uFlow wiring.
