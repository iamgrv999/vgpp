# Handoff: VGPP MVP

Last updated: 08-12-2026. Covers the work of 27-11-2026; nothing in the project changed after that.
Read `CLAUDE.md` first (layout, commands, rules, logins). Full change history is in the `CHANGES_*.md` files.

## 1. Completed (27-11-2026)

### 1.1 Client MGNREGA asset lists loaded
| Item | Detail |
|---|---|
| Files | `backend/data/asset_csv/CH_NREGA_CompleteAssets_Sureli_Comp.csv`, `RJ_NREGA_CompleteAssets_Palasarada_KhoriMahuri_Comp.csv` (copies of `client_received_docs/`; Rajasthan file name made ASCII) |
| Loaded | Sureli 162 works, Palasarada 316, Khori Mahuri 23. Loaded on every start with the other CSV files |
| Superseded | `sureli-available-assets.csv` (26-11-2026) moved to `backend/data/asset_csv_superseded/`; 12 of its work codes are not in the new file |
| Priority | Saved API data (NRIS, eGramSwaraj) is shown first; a CSV work is shown only when no API asset has the same work code. NRIS returns only PMAY-G for these GPs, so all MGNREGA works come from the CSV |

### 1.2 Loader changes (`backend/integrations/management/commands/load_asset_csv.py`)
- Reads `|` separated files (new format) as well as `,`.
- A work with several geotags is one point: placed where most of its geotags lie (within 100 m); all geotags kept in
  `raw.geotags`, the largest gap in `raw.spread_m`. The asset list (`place_assets` in `integrations/api.py`) returns
  `geotags` and `spread_m`. All 32 such works are Cattle Shelters (points, not lines); 4 have geotags over 300 m apart.
- Rows not loaded are reported by reason on load: 113 Rajasthan `SR-xxxxx` rows and 1 Sureli row (`Jp Kanker - 1019`)
  have no GP code.
- Tests: 3 new in `backend/tests/test_asset_csv.py`. **107 tests pass.**
- Database backup before loading: `backend/local_var/db/vgpp.sqlite3.backup_2026-11-27_before_client_docs`.

### 1.3 Boundary check (decision: keep current boundaries)
- The three client KMLs were checked but **not loaded**. Current boundaries (Survey of India villages joined per GP) stay.
- Assets outside the boundary:

| GP | Outside client KML | Outside current boundary |
|---|---|---|
| Palasarada | 262 / 1,062 (25%) | 113 / 1,062 (11%) |
| Khori Mahuri | 226 / 282 (80%) | 24 / 282 (9%) |

- Khori Mahuri KML is labelled "PARSAD" and lies about 5 km west of the GP's works. Sureli KML matches the current one.
- Report for seniors (Claude Doc): (internal document, not in this repo)

### 1.4 Permissible Works API (NREGA "VGPP API") checked
- The login in `.env` matches the one supplied and is sent correctly (lower-case SHA-512 headers).
- The login is accepted (a wrong password returns ERR007), then NIC's server returns HTTP 500 "Some error Occurred"
  for every body tried (JSON and form, `state_code` and `State_Code`, states 33, 27, 05). Fault is on NIC's side.
- A curl to reproduce and a message for NIC were shared with the team on 27-11-2026.

### 1.5 Documentation
- `CHANGES_2026-11-27_client_docs.md` added; `CLAUDE.md` open items and API notes updated.

## 2. Pending

### 2.1 Waiting on the client / NIC
| # | Item | Blocks |
|---|---|---|
| 1 | Correct Khori Mahuri boundary file (received file is for Parsad) | Replacing the approximate boundary |
| 2 | Confirm whether the Palasarada KML ("GIRWA-PAL SARADA") is official | Replacing the boundary |
| 3 | Meaning of `SR-` work codes and their GP (113 rows: 84 inside Palasarada, 29 inside neither) | Loading these works |
| 4 | Fix of the Permissible Works API HTTP 500 | Step 2 New / Repair filter |
| 5 | Meaning of geotag stage 0 (329 Rajasthan rows); treated as existing assets for now | Confirming these are completed assets |
| 6 | Correction of far-off geotags in eGramSwaraj / NRIS (21 eGramSwaraj assets more than 500 m out, 4 PMAY-G houses 1-3 km out) | Data quality only |

### 2.2 Development work not started
| # | Item | Note |
|---|---|---|
| 1 | Block, District and State boundaries from Survey of India | No file yet; who supplies it is unconfirmed |
| 2 | Hide possible double entries | About 24 CSV works within 30 m of an eGramSwaraj asset; 77 CSV PMAY-G house rows probably repeat NRIS houses |
| 3 | Show "N geotags" and the spread in the asset popup | Data already returned by the API |
| 4 | Export of the 137 outside-boundary assets (codes, coordinates) for the client | On request |
| 5 | Browser check of the three pilot GPs after the CSV load | Checked through the code only, not in a browser |

### 2.3 Earlier open items (from `CLAUDE.md`)
- VBGRAMG soft handover after District approval (no API yet); Phase IV case registers / recheck-pending views.
- GIZ process-flow PDF pages 100-131 not yet received.
- Official District resolution template; Rajasthan estimate templates.

## 3. Files changed on 27-11-2026
- `backend/integrations/management/commands/load_asset_csv.py`
- `backend/integrations/api.py` (`place_assets`: `geotags`, `spread_m`)
- `backend/tests/test_asset_csv.py`
- `backend/data/asset_csv/` (2 files added), `backend/data/asset_csv_superseded/` (1 file moved)
- `CHANGES_2026-11-27_client_docs.md`, `CLAUDE.md`, `HANDOFF.md`

## 4. Open points for review
- Who supplies the Survey of India Block / District / State files: MoRD, or do we obtain them ourselves?

## 5. Working notes
- The client is MoRD / DoRD directly ("client" in these files means MoRD).
- Update this file at the end of every working session (decided 08-12-2026), alongside the `CHANGES_*.md` files.
