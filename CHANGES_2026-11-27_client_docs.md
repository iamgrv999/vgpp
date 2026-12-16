# Changes, 27 November 2026: client documents (MGNREGA asset CSVs and GP boundary KMLs)

Source: `client_received_docs/` (2 CSV files, 3 KML files).

## Loaded
- `backend/data/asset_csv/CH_NREGA_CompleteAssets_Sureli_Comp.csv` and `RJ_NREGA_CompleteAssets_Palasarada_KhoriMahuri_Comp.csv`
  (the Rajasthan file name was made ASCII). Loaded on every start with the other CSV files.
- Result: Sureli 162 works, Palasarada 316, Khori Mahuri 23.
- `sureli-available-assets.csv` (26 Nov) was moved to `backend/data/asset_csv_superseded/`. The new Sureli file replaces it
  (12 old work codes are not in the new file).
- Priority: NRIS and eGramSwaraj assets (saved API data) are shown first. A CSV work is shown only when no API asset has
  the same work code. NRIS currently returns PMAY-G only, so the MGNREGA works come from the CSV.

## Loader (`load_asset_csv.py`)
- Reads "|" separated files as well as ",".
- A work with several geotags is one point work. Its position is the spot most geotags share (within 100 m). Every geotag
  is kept (`raw.geotags`) with the largest distance between them (`raw.spread_m`); the asset list gives `geotags` and `spread_m`.
  All 32 such works (Palasarada) are Cattle Shelters, so they are points, not lines. 4 have geotags more than 300 m apart.
- Rows that are not loaded are now reported by reason when loading: 113 Rajasthan rows with codes like `SR-25103` and
  1 Sureli row (`Jp Kanker - 1019`) have no NREGA Panchayat code.
- Tests: `tests/test_asset_csv.py` (3 new). 107 tests pass.

## Not loaded (decision: keep the previous boundaries for now)
- The three KML boundaries. See the note in CLAUDE.md "Open items".
