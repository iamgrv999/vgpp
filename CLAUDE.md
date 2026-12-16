# CLAUDE.md – VGPP MVP

Guidance for Claude Code working in this folder. Keep this file up to date whenever the structure, commands,
rules or open items change.

## What this is

VGPP (Viksit Gram Panchayat Plan) portal for MoRD / DoRD, under the VB-G RAM G Act 2025. Gram Panchayats plan
works on a map in 5 steps, approve them by Gram Sabha resolution, and Block and District review them.
This MVP will be upgraded and productionised as an end-to-end product: design every change for production.

- Deployed (dev): https://your-server/vbgramg/vgpp/ (API under `/vbgramg/vgpp/api/`, Swagger at `/api/docs`).
- Client process spec: GIZ "VGPP_Complete_Process_Flow_V1_26Nov2026.pdf". Older specs: Gram Sabha Approval Process
  Workflow v0.1, Phase 3 SRS v1.1. Resolution templates: "v4 Final template of Gram Sabha.docx", "block res temp-2.pdf".
- History of changes: the `CHANGES_*.md` files in this folder.

## Layout

| Path | What |
|---|---|
| `backend/` | Django 5.1 + django-ninja 1.3 API (`vgpp_api/`), SQLite in `backend/local_var/db/vgpp.sqlite3` locally |
| `backend/workflow/` | Plans, resolutions (approve, print, upload, submit), Block/District review, returns and drop proposals (`flow.py`), dashboards, System Admin and overview (`admin_api.py`), resolution document and QR (`documents.py`), signed-PDF checks (`verify.py`) |
| `backend/integrations/` | Government APIs (`clients.py`: live/sample per source), saved copies and refresh (`sync.py`), data routes `/api/data/...` (`api.py`), maps/WMS cache (`maps.py`, `maps_api.py`) |
| `backend/data/` | Masters shipped with the code: places, GP boundaries, `buffers.json` (duplicate buffer, 100 m), `asset_csv/` (MoRD completed-asset CSVs, loaded on start), demo users CSV |
| `backend/tests/` | Django tests (about 100) |
| `frontend/html/` | Static pages (no build step). `assets/js/shell.js` = header, roles, navigation, `VG.*` helpers (api, distances, duplicate check); `data.js` = national catalogue of 375 permissible works; `extdata.js` = `VGX.*` data helpers (estimates, assets, NRIS) |
| `run_local.py` | Runs everything on this laptop without Docker |
| `docker-compose.yml`, `backend/entrypoint.sh`, `frontend/nginx.conf` | Server deployment (both containers read `.env`) |

## Commands (Windows laptop, venv in `.venv`)

```
.venv\Scripts\python run_local.py                      # migrate, seed, load users, serve http://localhost:6036/vbgramg/vgpp/
.venv\Scripts\python run_local.py check                # test the government APIs with .env
.venv\Scripts\python run_local.py manage <command>     # any manage.py command on the laptop database
cd backend && set VGPP_API_MODE=sample && ..\.venv\Scripts\python manage.py test          # all tests
cd backend && ..\.venv\Scripts\python manage.py test tests.test_admin                     # one module
```

Useful manage commands: `migrate`, `seed_demo` (runs on every start), `create_admin <user>`, `load_users <csv>`,
`load_asset_csv [file]`, `sync_external <source>`, `check_apis`, `demo_reset_gp <gp code>` (demo only: keep the
plan, mark the Panchayat's resolutions deleted), `seed_demo_flow [--replace]` (demo only: 6 Kanker GPs at every
stage, see below). Back up `backend/local_var/db/vgpp.sqlite3` before changing data.

Known flaky test on Windows: `tests.test_maps...test_saved_tile_served_when_government_server_is_down` (timing);
rerun it alone before treating it as a failure.

## Rules (from Gourav)

- Edit the code in this folder directly. Do not make zip files; Gourav zips and deploys himself.
- English-only UI, no Hindi anywhere (including asset local names: hide non-ASCII names). Hindi comes later via Bhashini.
- Credentials and tokens only in `.env` (never in code, tests, docs or chat). `.env` is read by run_local.py and Docker.
- Government APIs are live by default with saved/sample fallback. Keep data on our server; call APIs only to refresh.
- Keep the line endings a file already has (several files are CRLF: seed_demo.py, workflow/api.py, step5-resolution.html, returned.html, test_integrations.py, estimates.py).
- Do not work on keyboard-only/assistive accessibility for map plotting. Phone/mobile layout fixes are on hold.
- Keep written messages short and plain. Department permissions and paid data can be obtained; access is not a blocker.
- Every schema change needs a migration; every behaviour change needs a test; run the tests before saying done.
- Update `HANDOFF.md` (completed, pending, files changed) at the end of every working session.
- The client is MoRD / DoRD directly (no intermediary firm).

## Process decisions (Gourav)

- Block and District reviewers only Accept or Return a work (no Reject, per the GIZ flow, 27 Nov 2026). A work
  leaves the plan only through the planner's drop proposal that the reviewers accept. Old "rej" decisions still show.
- State Admin (own state), Ministry and MoRD can read every plan and resolution (`can_read`), never write.
  `overview.html` drills down to a Panchayat (`/api/overview/gp/<code>`): works, resolution, signed PDF, A0 map.
- Existing assets added in Step 1: local name optional, coordinates to 7 decimals. Planned works: local name required.

## Roles and logins

Roles (`workflow.models.Profile.ROLES`): `gp` Panchayat Planner, `block` Block Approver, `district` District Authority,
`state` State Admin (view only, one state), `ministry` Ministry Official and `mord` (view only, all India),
`sysadmin` System Admin (User Management page `admin-users.html`, audit log, data sources; sees no plans).
The first System Admin comes from `VGPP_ADMIN_USERNAME` / `VGPP_ADMIN_PASSWORD` in `.env`; admins add everyone else.

Demo logins (passwords are set by `seed_demo`): `plannerdemomse_<GP code>`, `blockdemomse_<block code>`,
`districtdemomse_<district code>`, `statedemomse_33`, `statedemomse_27`, `ministrydemomse`.
Also `sureli_planner`, `kanker_block`, `kanker_district` (password `VGPP_DEMO_PASSWORD`, default demo-password).
Demo GPs from `seed_demo_flow` (Kanker block, FY 2027-28, NRIS IDs are T-SAMPLE/NRIS-SAMPLE only, signed copies are
generated demo pages): Kapsi 3310014026 works not plotted; Bhairadih 3310014013 approved, upload pending; Mode
3310014045 waiting for Block; Telawat 3310014062 one work returned by Block; Albeda 3310014002 waiting for District;
Mandari 3310014039 approved by District. Sureli is kept at "planned and plotted, resolution not approved" for demos.
Pilot areas: Sureli 3310014060 (Kanker block 3310014, district 3310, Chhattisgarh 33); Palasarada 2726009034 and
Khori Mahuri 2726009069 (Sarada block 2726009, Udaipur district 2726, Rajasthan 27). Codes are NREGA codes.

## Government APIs (`backend/integrations/clients.py`, settings in `.env`)

DoRD model estimates, e-Jal recommended works, eGramSwaraj assets, Jal Shakti water sources, NRIS assets and work
IDs, NREGA Permissible Works (SHA-512 username/password headers, lower-case hex; login confirmed correct on 27 Nov 2026:
a wrong password gives ERR007, ours passes, then NIC's server answers HTTP 500 "Some error Occurred" for every body format),
Bhuvan / India-WRIS WMS layers (cached on our server). The Data Sources page shows the state of each.

## Open items (27 Nov 2026)

- VBGRAMG soft handover after District approval (no API yet). Phase IV case registers / recheck-pending views.
- Step 2 New / Repair filter (needs the Permissible Works API).
- GIZ PDF pages 100-131 (rest of Block review 11.3, District review, annexures) not yet received or checked.
- Alignment report vs the GIZ PDF: (internal document, not in this repo)
- Block and District boundaries; official District resolution template; Rajasthan estimate templates not matched.
  Block, District and State boundaries are to come from Survey of India (Gourav, 27 Nov 2026); no file yet.
- Client KMLs of 27 Nov (`client_received_docs/`) are NOT loaded; the earlier GP boundaries stay. Khori Mahuri's KML is
  labelled PARSAD and covers another area; Palasarada's has 80 of 383 works outside it; Sureli's matches. Waiting for the client.
- 113 Rajasthan CSV rows with work codes `SR-xxxxx` (no Panchayat code) are not loaded; 84 lie inside Palasarada. Ask the client what SR means.
- Details: `CHANGES_2026-11-27_client_docs.md`.
