# VGPP MVP v4: locked fields, English only, MoRD v4 resolution template (19 Nov 2026)

This builds on v3 (`CHANGES_2026-11-19_review_fixes.md`).

## 1. Fields that cannot be changed now look locked (New Requirements)

- The "Configure work" panel now shows two locked fields: **Permissible work** and **Unit**. Each has a grey background, a dashed border, a lock icon and a "Fixed" tag. The cursor is not-allowed. A short note under each says why it is fixed.
- For works measured in cubic metres, **Quantity** is worked out from length × breadth × depth. It is locked the same way, with a "Worked out" tag and a note.
- Fields people can type in (local name, dimensions, quantity) stay white with a solid border.
- The locked style is set once in `theme.css`, so every read-only field in the portal looks the same. For example, the reason box in a finished Block review is locked too.

## 2. English only

- Removed the Hindi switch (हि / हिन्दी) and the Hindi interface labels (`assets/js/hindi.js` removed).
- Removed Hindi text shown next to English: step names, page titles, the header lines (भारत सरकार, ग्रामीण विकास विभाग, विकसित ग्राम पंचायत योजना), Panchayat names in lists, and the Hindi title on the printed resolution.
- Hindi will come later through Bhashini.
- Step 1 (Available Assets): local names that are written in Hindi in the Bhoogram asset data are no longer shown in the list or the map popup. Local names in English still show. The data itself is unchanged.

## 3. Printed Gram Sabha resolution follows MoRD's "v4 Final template of Gram Sabha"

- **Header:** Gram Panchayat, Block and District lines, then "GRAM SABHA RESOLUTION", "Approval of Viksit Gram Panchayat Plan (VGPP)" and "Under Viksit Bharat – Guarantee for Rozgar and Ajeevika Mission, Gramin (VB–G RAM G) Act, 2025".
- **A. Resolution:** the four paragraphs of the template, word for word, with the Panchayat name and year filled in. This includes the Yuktdhara Planning Portal paragraph.
- **B. Summary of VGPP:** the template's four domains and five columns: works and expenditure for the perspective plan, and works and expenditure for the annual plan (FY 2027-28). All four domains are listed even when a domain has no works.
- **C. Certification:** the template wording. Signatures are Panchayat Secretary (Recording Officer) and Sarpanch / President.
- **D. Attendance:** six rows, as in the template.
- **Annexure-A** ("List of Approved Annual Plan Works for FY (2027-28)") and **Annexure-B** ("List of Approved Perspective Plan Works [VGPP]") use the template's seven columns. These are Sl. No., Thematic Domain, Name of Proposed Work, Unit, Category (New/R&M), Estimated Cost and Priority Ranking.
  - Priority is the order of the annual plan.
  - Estimated cost stays blank until estimates are confirmed.
- **Plan year changed from 2026-27 to 2027-28** everywhere in the portal, as in the template. The perspective plan is shown as 2027–28 to 2031–32.
- Page fit was checked: page 1 holds the whole resolution with all six attendance rows. A 40-work plan pages correctly over 5 pages, with no row cut off. Table headers now keep their colour when printed.
- Older approved resolutions keep their original layout. Resolution codes, QR codes and upload checks are unchanged.
- The Block Sabha resolution uses the same structure. It is marked provisional, because no Block template has been supplied.

## Points to confirm with MoRD (from the v4 template)

1. The template numbers the resolution paragraphs 1, 2, 4, 5 (there is no 3). The MVP numbers them 1 to 4.
2. The template uses different domain names in the Summary and in the Annexures. For example, "Rural Livelihoods" in the Summary and "Livelihood-Related Infrastructure" in the Annexures. The MVP uses each name where the template does.
3. The template does not say how to decide "Category (New/R&M)". The MVP marks a work as R&M when its name starts with Repair, Renovation, Rejuvenation, Restoration, Desilting, Maintenance, Strengthening or Reclamation. All other works are New.
4. The template does not give the perspective plan period. The MVP assumes five years (2027–28 to 2031–32).
5. "Block Sabha" or "Janpad Panchayat": the term is still to be confirmed.

## Files

- Changed: `backend/workflow/documents.py`, `frontend/html/assets/js/resolution-doc.js`, `assets/css/resolution.css`, `assets/js/resolution-map.js`, `assets/js/shell.js`, `assets/css/theme.css`, `step2-requirements.html`, the other pages for the English-only change and the 2027-28 year, `backend/workflow/api.py` (year), `backend/tests/test_approval.py` (year).
- Removed: `frontend/html/assets/js/hindi.js` (added in v3).
- Deploy: `docker compose up -d --build`. There is no new database migration.
  - Plans saved under 2026-27 on an existing server will not show under 2027-28. Start with a fresh database, or plan again.

## Testing done

- Backend: 11 tests pass.
- Browser walk-through on a fresh database, as GP, Block and District:
  - plan, approve, print, upload the printed PDF (verified), submit;
  - Block review and District review;
  - role checks;
  - no Hindi switch, and no Hindi text on any page except the Step 1 asset data.
