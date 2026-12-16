# VGPP MVP v3 – fixes from the usability review (19 Nov 2026)

These are the fixes for the issues in "VGPP MVP v2 – Usability and Accessibility Review".
Keyboard-only and screen-reader items were left out on purpose, because this portal does not target them for now (C2, C3, H4, H5, M7, M8, M9, L1, L2, L3, L5).

## Fixed

| # | Fix |
|---|---|
| C1 | Step 4 plotting: the instruction bar (with Finish / Cancel) now sits on top, and the map tools move down while plotting. Nothing covers the instruction or the buttons any more. |
| H1 | Hindi switch works. हि / हिन्दी changes the menus, steps, buttons, headings and statuses to Hindi (EN switches back), and the choice is remembered. Names of works and places, and the resolution document, stay as entered. Labels are in `assets/js/hindi.js`. |
| H2 | Text size: base text on work pages is 14 px (was 13). No label is smaller than 11 px (step names and chips are 11.2 px). A-/A/A+ are now 12.5 / 14 / 16.5 px on work pages. |
| H3, M6 | Contrast: step names, location chips, grey text, the orange buttons and the avatar now meet the 4.5:1 minimum. |
| M4 | Contrast button has a drawn icon (the ◐ character did not show in Arial). |
| H6 | Each page is only for the roles that use it. For example, a GP planner who opens the Block review is taken to their dashboard with a short message. |
| H7, H8 | Block and District review now use the real submitted resolution and save decisions on the server (new `Review` table and `/reviews/...` API). Decisions save automatically as a draft; "Finish review" locks them. The District sees only the works the Block accepted, after the Block finishes. |
| M1 | Block mode: Step 4's Next button says "Continue to Block Sabha Resolution". |
| M2 | District returns a work to the **Block** (not to the GP). |
| M3 | Select Panchayat explains "Not assigned" and shows how many Panchayats are ready for planning. |
| M12 | Step 2: a red warning appears when the indicative cost is above the work's limit. |
| L4 | Links inside text are underlined. |
| L6 | Block / District review has a stage tracker: Read the resolution → Decide on each work → Finish and send. |
| L7 | Short forms (GP, FY, WBM, SLWM, PMGSY …) show their full form as a tooltip on first use. |
| L8 | "Help" and "Reports" links that went nowhere are removed from the menus. |
| extra | Phone width: dashboards and Select Panchayat no longer scroll sideways at 390 px. |

## Not changed yet (needs a decision)

- **M10**: "Block Sabha" vs the official term (Janpad Panchayat in Chhattisgarh). Needs the Ministry's term.
- **M11**: Resolution wording and plan year (2026–27 vs 2027–28 in the v3 Gram Sabha template).

## Files

- Changed: `assets/js/shell.js`, `assets/css/theme.css`, `step2-requirements.html`, `step4-mapping.html`, `block-review.html`, `block-select.html`, small font-size changes in other pages, `backend/workflow/models.py`, `backend/workflow/api.py`, `backend/workflow/documents.py`, `backend/tests/test_approval.py`
- New: `assets/js/hindi.js`, `backend/workflow/migrations/0002_review.py`, this file
- Deploy: rebuild both containers (`docker compose up -d --build`). The database migration runs on start. For laptop testing, `python run_local.py` also runs it.

## Testing done

- Backend: 11 tests pass (10 earlier + 1 new test for the Block → District review on the server).
- Browser walk-through (1440 × 860) as all three users, on a fresh database:
  - GP: plotting (instruction and Cancel are not covered), Hindi on and off, cost warning, approve, print, upload the printed PDF (verified), submit.
  - Block: Select Panchayat, Block-mode Step 4, review with 3 accepted and 1 returned with a reason, reload (decisions still there), finish.
  - District: sees the 3 accepted works, "Return to Block", finish ("Approved by District").
  - Role check: GP opening Block review, and District opening Step 4, both go to their own dashboard.
- Automated check: text under 11 px went from 54–510 items per work page to 0–3. Contrast failures went from 18 on Step 5 to 0.
- Phone width 390 px: no sideways scrolling on the pages checked.
