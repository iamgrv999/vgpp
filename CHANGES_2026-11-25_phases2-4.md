# Changes, 25 Nov 2026: Phases 2–4 (map editing, review and return flow, dashboards, notifications, A0 PDF, District planning)

Builds on `CHANGES_2026-11-25_phase1.md`. Approved by Gourav on 25 Nov 2026 (decisions 1–6 of the improvement plan).
Point numbers refer to his list of 29.

## Phase 2: map plotting (points 7, 8, 20, 26, 27)

- Step 4 uses Leaflet-Geoman (MIT) and Turf.js (MIT), served from `assets/vendor/geoman` and `assets/vendor/turf` (no CDN).
- **Edit shape**: drag a corner, drag the middle handle of an edge to add a corner, right-click a corner to delete it, drag the whole shape. **Undo** steps back; **Save** / **Cancel** (Esc).
- **Draw again**: the shape type comes from the unit, and can be changed under "Plot as" (point / line / area).
- **Live measurement** while drawing and editing: length or area, compared with the planned quantity. A difference over 20% is shown in amber and never blocks saving.
- **Boundary**: the whole shape must lie inside the GP boundary, edges included. A point outside is taken back at once, and the server checks every new or changed location. Areas with no size are refused.
- A work in the annual plan cannot lose its location until it is taken out of the annual plan.
- **Go to** box: type latitude, longitude (or the other way round) to jump there.

## Phase 3: review, return and correction (points 1, 12, 14, 18) and notifications (point 15)

- Block and District review each work: **Accept**, **Return** (correctable, reason required) or **Reject** (final, reason required). For an accepted work they also set the tier (GP / BP / ZP) and convergence (with scheme name).
- **Possible overlap** flag: a work is flagged when the same permissible work is within 100 m in another plan of the block or in the same resolution. Use **View on map** to inspect it; the flag never blocks a decision.
- A decision, once sent, never changes. When a corrected work comes back, only that work opens again; it is marked **Revised**.
- New **Returned works** page for the GP (`returned.html`): the return reason, edit local name, quantity and location (same editor as Step 4), **Save correction**, then **Send corrections**. A Block return goes back to the Block, a District return to the District. The signed PDF and frozen snapshot never change. Corrections are kept beside them (`Resolution.corrections`) with a revision history (`WorkRevision`).
- **GP dashboard** (`dashboard.html`): Overview, **My Resolutions** (every annual work with its status and the level it waits at) and **Returned / rejected works**.
- **Block and District dashboards** now use live data: totals, the review queue (oldest first), queue age, and every Panchayat with its status. The old sample data is gone from these two pages.
- **Notifications** (in the app only): a bell with the unread count and a list, plus number badges on the dashboard tabs. They are created when a resolution is submitted, a work is returned, rejected or accepted, corrections are resent, or the District decides.
- API: `/reviews/...` (extended), `/returns/{res}`, `/returns/{res}/{no}`, `/returns-send/{res}`, `/my/resolutions`, `/dashboard/{block|district}`, `/notifications`, `/notifications/{id}/read`, `/notifications/read-all`. Code: `backend/workflow/flow.py`.

## Phase 4: A0 map PDF (point 22)

- The server makes the A0 landscape PDF (1189 × 841 mm). The sheet has:
  - a title block
  - Esri World Imagery, cached in `map_cache/esri`
  - the GP boundary
  - works in theme colours, or annual works numbered with the others in grey
  - labels, legend, works list, scale bar and north arrow
  - a footer, and a QR code with the resolution code on approved resolutions.
- If the imagery service does not answer, the sheet is still made, without imagery, and says so.
- "Print A0 map" on Step 1, Step 3 and Step 4, on Step 5's Map View (perspective or annual), on the approval page (A0 tab) and on the review Map tab.
- API: `/maps-a0/plan/{level}/{unit}/{fy}?view=assets|plan|annual[&gp=]` and `/maps-a0/resolution/{id}`. Code: `backend/workflow/a0map.py`. The layout is provisional until MoRD issues its format.

## Phase 4: District planning, level per work, plans side by side (points 6 and 17 of the decisions)

- District users now plan with the same five steps:
  - **District Planning** → Select Panchayat (any Panchayat of the district) → Steps 1–5 → **District Panchayat Approval**.
  - The District Panchayat resolution uses a provisional template with the Block template's structure.
- Each work a Block or District planner adds has a **Level**: a Block can plan Block or GP works, and a District can plan District, Block or GP works. The server enforces this.
  - The work stays in the planner's own plan and resolution. The GP's own plan is never edited by a higher level.
- **Reference plans** (green tab on the right of every planning step for Block and District users): the Panchayat's plan and, for a District, the Block's works in that Panchayat. Each is read only, with annual priority, plotting and resolution status, side by side with the planner's own work. On the Step 4 map the Panchayat's works stay visible in green.

## Other

- Static files are now sent with `Cache-Control: no-cache` by `run_local.py`. On the server, `nginx.conf` does the same for js/css, so users always get the newest scripts after an update. Images still cache for 7 days.
- `run_local.py`: `VGPP_LOCAL_VAR` (a separate data folder, e.g. a throw-away copy for testing) and `VGPP_API_PORT`.
- Database: migrations `0004_phase3_flow` (corrections, revisions, notifications). They are applied automatically on start.
- Tests: `python manage.py test` → 73 pass. New tests are in `tests/test_phase3.py`: return/correct/resend/approve, District return, rejection is final, dashboards, notifications, A0 sheets, District planning and level rules. Some older test fixtures were moved inside the Sureli boundary because the server now checks it.

## Not done / to confirm

- Review of Block and District resolutions by a higher level (e.g. District reviewing a Block resolution) is not built. Only Gram Sabha resolutions go through Block → District review.
- A work's level (GP / Block / District) is saved and shown in the lists, but it is not yet a column in the printed resolution.
- The overlap flag compares works of the same block (the MVP has one block loaded).
