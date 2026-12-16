# Changes, 25 Nov 2026: Phase 1 simple fixes

This builds on `CHANGES_2026-11-23_nris_maps.md`. The numbers are Gourav's improvement points of 25 Nov 2026.
The larger items (map editing, approval/return flow, dashboards, notifications, A0 print, side-by-side views)
wait for approval of the plan.

| # | Where | Change |
|---|---|---|
| 2 | Step 2 | A work whose minimum and maximum quantity are both 1 gets quantity 1, filled in and locked ("Fixed", "Always 1 for this work"). |
| 3 | Step 2, server | All DoRD model estimates of a work are offered. More than one: a "Model estimate" dropdown; the choice is saved with the work (`tid`) and used for the cost everywhere. One: its name is shown with the cost. None: "Estimate not available". `GET /api/data/estimates` now adds `options` per work. |
| 4 | Steps 1, 3, 4 | A spinner and "Loading…" beside a map layer while it loads; "Some tiles missing" or "Not responding" if it fails. Step 4 shows it beside the reference-layer menu. |
| 5 | Steps 4, 5, server | Buffer per kind of work for the nearby-asset check, from `backend/data/buffers.json` (default 10 m; add `"<catalogue id>": metres` under `by_work`). Lines and areas are now checked too (every point), not only points. `GET /api/data/buffers`. |
| 6 | Step 4 | Each work shows its work ID and NRIS ID (temporary or approved), or "NRIS ID: assigned at approval" before approval. |
| 9 | Step 5 | The perspective list shows plotted works only; a warning says how many are not plotted yet, with a link to Step 4. |
| 10 | Step 5 | Drag a row of the annual plan to change its priority (handle ⋮⋮). The ▲▼ buttons still work. |
| 11 | Step 5, server | "Certificate View" tab on the right edge: the draft resolution (no QR) from the current annual plan, with Print. `GET /api/plans/{level}/{unit}/{fy}/certificate`. |
| 16 | All planning pages | Intro text under each page title cut to one line. |
| 19 | Step 4 | Existing-assets dropdown: all, related to the selected work, water, infrastructure, livelihood, disaster, hide. |
| 20 | Step 1, server | Add asset now saves the asset (new `LocalAsset` table, `/api/assets-local/{gp}`), refuses a pin or typed coordinates outside the GP boundary (in the browser and on the server), and Cancel / × / Esc close the form and remove the pin. Added assets appear in the list and on the map. |
| 21 | Step 1 | Export list downloads the assets shown (after filters) as a CSV that opens in Excel. |
| 23 | Step 1 | Assets are grouped by scheme in collapsible groups with counts; a search opens all groups. |
| 24 | Step 2 | The same permissible work can be added more than once; each is its own row with its own local name and size. The catalogue shows "2 added". |
| 25 | Step 2, server | Local name is mandatory. The server refuses a new work without one, or an edit that blanks one, and the approval process will not start while an annual work has none. Older rows without a name are marked "Local name missing". |
| 28 | Steps 4, 5 | "Labels" switch shows the name of each work on the map. |
| 29 | Step 5 Map View | Perspective: works in theme colours. Annual: annual works in orange with their priority number (#1, #2…), other works greyed; the legend changes with the view. |
| 13 | Server | Checked: re-uploading a signed copy always re-verifies every page's QR. A copy of another resolution is refused and the accepted copy stays. A test now covers this case. |

Database: one new migration (`workflow/0003_local_asset`); `run_local.py` and the Docker entrypoint apply it automatically.
`run_local.py` also accepts `VGPP_API_PORT` (default 8000) so a second copy can run beside the first.

Tests: `python manage.py test` → 61 tests pass (5 new in `tests/test_phase1.py`).
