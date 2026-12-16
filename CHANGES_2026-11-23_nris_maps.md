# Changes, 23 Nov 2026: live APIs, NRIS, map cache and boundaries

## 1. Live APIs by default, with a backup
- DoRD estimates, e-Jal and eGramSwaraj use the live APIs unless `.env` says `VGPP_API_MODE=sample` (or `VGPP_API_MODE_<SOURCE>=sample`).
- Jal Shakti is live once `JALSHAKTI_TOKEN` is set (`JALSHAKTI_TOKEN_AS`, default `header:Token`). NRIS is live once `NRIS_USERNAME` and `NRIS_PASSWORD` (or `NRIS_TOKEN`) are set.
- If a live call fails, the saved copy stays on screen. If nothing is saved yet, the sample data is shown (Sureli only) and it retries after 15 minutes.

## 2. NRIS (maps.dord.gov.in/assets-api)
- **Existing rural assets:** Step 1 shows NRIS assets (blue round markers, "NRIS · scheme" tag, filter "Registered in NRIS"). They are saved in our database and refreshed every 24 hours. Schemes: `NRIS_ASSET_SCHEMES` (default MGNREGA,PMAYG).
- **Duplicate check:** Step 4 asks NRIS about each plotted work. If a registered asset is within 20 m (`NRIS_DISTANCE_METRES`), the work is flagged "Possible duplicate" with the NRIS asset ID. It never blocks saving.
- **Temporary work ID:** when the Gram Sabha resolution is approved, each annual work is checked again and gets a temporary NRIS ID. Works near a registered asset get no ID and are listed as "Possible duplicate".
- **Approved work ID:** when the District approves a work, it gets its approved NRIS ID.
- Both IDs are requested in the background, so an NRIS problem never blocks an approval. The Data sources page lists every work's IDs, with a button to "Ask NRIS again for missing IDs" (or `python manage.py sync_external nris_ids`).
- Until the login is set, sample IDs are used (`T-SAMPLE-…`, `NRIS-SAMPLE-…`) and the page says "sample mode".
- **Still open with DoRD:** the login and how it is sent (`NRIS_LOGIN_FIELDS`), `work_type` values (`NRIS_WORK_TYPE`, default 1), the scheme name (`NRIS_SCHEME`, default VBGRAMG), the geometry format (we send Point / Line / Polygon), village LGD code (sent empty), and whether `panchayatCode` is the LGD code (we send LGD).

## 3. Map layers from our server
- All Bhuvan and India-WRIS layers (Step 3 and the Step 4 reference layer) now load from our server: `/api/maps/tiles/<layer>/<z>/<x>/<y>.png`. Each tile is fetched from the government server once and saved under `var/map_cache/`, valid for 90 days (`VGPP_MAP_CACHE_DAYS`). When the government server is down, the saved tile is served, however old.
- Clicking the map ("what is here") and the legends also go through our server and are saved.
- Only the listed layers can be requested, and only by signed-in users.
- Download an area in advance: `python manage.py seed_map_tiles` (Sureli, zoom 10 to 16), or `--bbox west,south,east,north --max-zoom 14` for the block.
- Base maps (Esri satellite, OpenStreetMap) still load directly in the browser.
- Docker: gunicorn now runs 8 threads per worker, so slow map tiles do not hold up other pages.

## 4. Boundaries in the database (GeoJSON)
- New table of boundaries (state, district, block, GP, village, watershed) with their GeoJSON shape and extent. API: `/api/maps/boundaries?kind=village&parent=<GP code>` or `&bbox=west,south,east,north`.
- Sureli's GP boundary is loaded automatically.
- Load any GeoJSON file: `python manage.py load_boundaries villages.geojson --kind village --code-field LGD_CODE --name-field NAME --parent-field GP_CODE`.
- India-WRIS watersheds: `python manage.py load_boundaries --wris-watersheds` (Sureli area; `--bbox` for a larger area).
- Bhuvan has switched off its WFS service, so village and block shapes cannot be downloaded from Bhuvan. They need a file from NRSC, the state or Survey of India.

## 5. New India-WRIS and boundary layers
- India-WRIS stream order (Strahler), water bodies, river area, watersheds; Bhuvan district boundary. The Step 4 check-dam hint uses stream order.

Database: run `python run_local.py` (or `manage.py migrate`); migrations 0002_nris and 0003_boundaries are applied automatically. 52 tests pass.
