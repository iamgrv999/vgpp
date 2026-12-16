# VGPP MVP: government APIs connected (20 Nov 2026)

This builds on v4 (`CHANGES_2026-11-19_v4_template_english.md`).

## What it does

Four client APIs are connected. The server calls every API; the browser never calls one directly.

| API | Used for | Where it shows |
|---|---|---|
| DoRD Model Sharing (estimates) | Cost, labour/material and persondays of each work | Step 2 Configure work, Step 2 total, Step 4 list, resolution Summary and Annexure "Estimated Cost (₹)", Block review |
| e-Jal recommended works | Water Security works suggested for the GP | Step 2, "E-JAL recommendations" tab |
| eGramSwaraj geotagged assets | Works the Panchayat built from its own funds, with photo | Step 1 list and map, Step 3 map layer |
| Jal Shakti water sources | Drinking water sources | Step 1 and Step 3 map layers |

Screens read only the copy saved in the VGPP database. If an API is slow or down, the last saved data is shown with a "last updated" line.

## How it works

- **Saved copy, refreshed in the background.** When a screen needs data that is more than 24 hours old, the server starts a refresh and answers at once with what it has. No scheduler container is needed. On a server, the same refresh can also run from cron:
  - `python manage.py sync_external` refreshes everything;
  - `python manage.py sync_external estimates` refreshes one source.
- **Estimates.**
  - Each DoRD template is linked to one of the 375 works by its "S No." (for example "S No. 166"). All 4 Chhattisgarh templates link correctly.
  - Cost for a quantity: if the template has a unit size (for example 0.4 Hectare), cost × quantity ÷ unit size. If it has none, cost per work × quantity. *To confirm with DoRD.*
  - The estimate is worked out on the server when the plan is saved, and is stored with the work. The approved resolution keeps its frozen copy, so later rate changes never alter an approved plan.
  - Works with no DoRD template still show the catalogue rate, marked "indicative". These are not counted in the resolution.
- **e-Jal.**
  - The planner presses "Get recommendations". The first run takes minutes because their AI runs, so the screen shows their live progress steps. The result is saved and reused.
  - e-Jal names are matched to the 375 works. Community works are preferred, and the Individual version is listed as an alternative.
  - e-Jal gives a number of works (for example 3 check dams). Each one is added separately, with its own size.
- **eGramSwaraj.**
  - The real format is supported: one row per geotag point, grouped into one asset. `lat_lon` is read as `lat-lng`, or as `lat1,lat2-lng1,lng2` for roads. Roads are drawn as lines.
  - The Hindi asset name is not sent to the browser (English-only UI). The English category and activity are shown instead.
  - The photo is fetched once through our server, then served from our disk.
  - An asset within 30 m of an MGNREGA asset is marked "Possible duplicate".
  - The last 5 financial years are loaded.
- **Jal Shakti.** Ready, but the API needs a token that has not been issued yet. Set `JALSHAKTI_TOKEN`, and `JALSHAKTI_TOKEN_AS` for how it is sent, when it arrives.
- **NREGA and LGD codes.**
  - A new table holds both codes for every place. eGramSwaraj and Jal Shakti need LGD codes, and the MVP has only NREGA codes, so in live mode those two work only after the mapping is loaded. Chhattisgarh's state LGD code (22) is already set.
  - MoRD sent the mapping on 20 Nov: `VBGRAMG_MASTER_DATA_repaired_utf8.csv` (filed in `01_Client_Inputs/Location_Codes`). It has one row per village for all India and gives Sureli GP LGD 126272, Kanker block 3662 and Kanker district 381.
  - Load it with `python manage.py load_location_codes VBGRAMG_MASTER_DATA_repaired_utf8.csv`, or `python run_local.py manage load_location_codes <path to the file>` on the laptop. All India takes about 12 seconds (276,655 codes); add `--state 33` for Chhattisgarh only. A small CSV with the columns level, nrega_code, lgd_code, name also works.
- **Data sources page (District login).**
  - Shows each source, whether it is in live or sample mode, when it was last updated, the record count and any error, with a "Refresh now" button.
  - Lists the estimate templates with their linked work. The link can be changed by hand, and a manual link is kept at every refresh.
  - Shows the LGD code status and the recent refreshes.

## Sample mode and live mode

Every source runs in `sample` mode by default. It uses saved responses, so every screen can be demonstrated anywhere:

- estimates: the real Chhattisgarh response of 20 Nov;
- e-Jal: the document's example;
- eGramSwaraj and Jal Shakti: the real format, with made-up Sureli points, marked as sample.

Switch a source to live in `.env` (see `.env.example`):

```
VGPP_API_MODE_ESTIMATES=live
VGPP_API_MODE_EJAL=live
EJAL_API_KEY=<key from the e-Jal document>
VGPP_API_MODE_EGRAMSWARAJ=live      # after the LGD mapping is loaded
```

`run_local.py` now reads `.env` too (before, only Docker did). Values already set in the shell win.

Check the APIs with `python run_local.py check` on the laptop, or `python manage.py check_apis` on a server. It shows one line per API and saves nothing. For e-Jal it sends an empty request: "HTTP 400" means the key was accepted, and "HTTP 403" means the key was rejected. No AI run is started.

## Database

SQLite is still the default, so nothing changes for laptop or Docker runs. The code also runs on PostgreSQL. Set `VGPP_DB_ENGINE=postgresql` and the `VGPP_DB_*` values, and add `psycopg[binary]` to `requirements.txt`. All tests pass on both.

## Deploy

- `docker compose up -d --build`. There are **no changes** to `docker-compose.yml`, the Dockerfiles, nginx or `requirements.txt`.
- One new database migration (`integrations 0001`). It is applied automatically at start. Existing plans and resolutions are kept.
- Existing saved plans get their estimates the next time they are saved.

## Files

- **New:**
  - `backend/integrations/` (models, API clients, refresh jobs, matching, estimates, routes, commands, sample responses)
  - `backend/data/catalogue_sno.json` (S No. of each of the 375 works, from "375 Limits to GIZ.xlsx")
  - `backend/tests/test_integrations.py`
  - `frontend/html/assets/js/extdata.js`
  - `frontend/html/data-sources.html`
- **Changed:**
  - `backend/vgpp_api/settings.py` (new app, optional PostgreSQL)
  - `backend/vgpp_api/api.py` (`/data/` routes, version 0.3.0)
  - `backend/workflow/api.py` (estimates on save)
  - `backend/workflow/documents.py` (cost columns, Summary expenditure and note)
  - `backend/workflow/management/commands/seed_demo.py` (fills the code table)
  - `frontend/html/step1-assets.html`, `step2-requirements.html`, `step3-familiarisation.html`, `step4-mapping.html`, `block-review.html`
  - `assets/js/resolution-doc.js`, `assets/js/shell.js` (District menu)
  - `.env.example`
  - `run_local.py` (reads `.env`; `check` and `manage` options)

## Testing done

- Backend: 27 tests pass (11 earlier, 16 new) on SQLite. The first 26 were also run on PostgreSQL 16. They include:
  - the real eGramSwaraj rows;
  - e-Jal streaming;
  - the Jal Shakti "InValid token" answer;
  - access rules;
  - a manual link surviving a refresh.
- Upgrade: a v4 database with a saved plan migrated cleanly.
- Browser walk-through in sample mode, on SQLite and on PostgreSQL:
  - Step 1 assets, photo and water layer;
  - Step 2 estimate box, e-Jal progress and list, and Add;
  - Step 3 layers; Step 4 cost line; resolution costs;
  - the Data sources page;
  - the full GP, Block and District approval flow;
  - no Hindi on any page.

## To confirm with DoRD / API owners

1. Cost scaling rule for templates with a unit size.
2. Only 4 Chhattisgarh templates exist so far; most works show the catalogue rate until more are added.
3. Jal Shakti token, and how to send it.
4. ~~NREGA to LGD mapping~~ received 20 Nov (master file).
5. eGramSwaraj status codes. The rows show 176; the document lists only 178 (Completed).
6. Whether the e-Jal key may be used from the dev server.

## Fixes after the QA check (20 Nov, evening)

1. **A saved plan could be lost (high, since v3).** A GP user who opened Step 2 or 4 in another browser saw the 5 sample works. Their first change then replaced the saved plan on the server.
   - Fix: the browser now remembers which saved copy it started from. The saved copy always wins unless this browser has unsaved changes on top of the latest saved copy.
   - The server refuses a save made from an older or sample copy and says so, and the page reloads the latest copy.
   - Tested with two browsers.
2. **"Database is locked" when refreshes ran together (SQLite).** SQLite now takes the write lock at the start of each transaction (`transaction_mode: IMMEDIATE`, 30 s wait). In a stress test of 10 rounds of 6 refreshes at once, there were 20 failures before the fix and 0 after.
3. **Sample points moved to another Panchayat.** In sample mode, the saved sample responses are used only for Sureli; other Panchayats show none.
4. **Step 2 total.** It now leads with the DoRD estimate, which is the amount in the resolution. Works without an estimate are shown separately, marked indicative and not counted.
5. **Template links.**
   - "Not linked" chosen by hand is now kept at refresh.
   - A work cannot be linked to 2 templates; the page names the template that already has it.
6. **Plans approved before this upgrade.** Steps 2 and 4 now show the estimate saved with the approved plan, not today's estimate.
7. **Maps.** The map library (Leaflet 1.9.4) is now served from our own server (`assets/vendor/leaflet/`), not unpkg.com.
8. **LGD loader.**
   - A wrong file path gives a clear message.
   - The Docker steps are on the Data sources page: `docker compose cp <file> backend:/app/var/`, then `docker compose exec backend python manage.py load_location_codes /app/var/<file>`.
9. **eGramSwaraj assets.** Assets that the API no longer returns, for the years loaded, are removed. Jal Shakti sources no longer listed are removed too.

Tests: 32 pass on SQLite (5 new). The GP, Block and District flow and the API screens walk-through pass in the browser, with no page errors.
