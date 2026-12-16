# VGPP MVP – Docker Compose

VGPP web app with a Django API.

**Public address: https://your-server/vbgramg/vgpp/** (API: `https://your-server/vbgramg/vgpp/api/`,
docs: `…/api/docs`). TLS ends at the outer reverse proxy; the containers speak plain HTTP on the server:

| What | URL |
|---|---|
| Frontend (nginx, port 6036) | `http://<host>:6036/vbgramg/vgpp/` |
| API via frontend | `http://<host>:6036/vbgramg/vgpp/api/` |
| Backend directly (Django, port 6034) | `http://<host>:6034/vbgramg/vgpp/api/` |
| API docs (Swagger) | `http://<host>:6036/vbgramg/vgpp/api/docs` |

## What is implemented

| Specification | Where |
|---|---|
| **Phase 2 – Gram Sabha approval process** ("VGPP – Gram Sabha Approval Process Workflow" v0.1): View → Approve → Print → Upload → Submit, Delete before submission | `approval.html`, `backend/workflow/` |
| Resolution states Draft / Approved / Pending / Ready / Submitted, counters and filters (M-2), table (M-3), row controls (M-4 to M-7), status tooltips (6.8) | `approval.html` |
| Draft refreshed from the current Annual Action Plan; one resolution per Panchayat per FY; no duplicate on re-entry (4.1, 4.2) | `POST /resolutions/open` |
| Approval freezes a snapshot, SHA-256 resolution code from the six values in 8.1–8.3, QR code `{"v":1,"rc":…,"p":…,"n":…}` on every page (8.4), fixed pagination (8.5) | `workflow/documents.py` |
| Printing: A4 portrait, 12 mm margins, QR top right, Res ID / FY / "Page X of Y" on every page; Approved → Pending when the print dialogue closes | `approval.html`, `assets/js/resolution-doc.js`, `assets/css/resolution.css` |
| Upload verification on the server: PDF type, 20,000,000-byte limit, every page has its own readable QR code with the approved code, page count, each page once, printed order (8.6); all failure messages from M-6 and 8.6 | `workflow/verify.py` |
| Locks: after approval the Annual Action Plan and its works cannot be changed through Steps 2, 4 and 5 (server returns 409); Delete releases the lock; Submitted stays locked (4.4–4.6) | `PUT /plans/…`, Steps 2/4/5 |
| Delete: Res ID and code are never reused; documents with the old code are rejected (4.5, 8.7) | soft delete in `Resolution` |
| Saved progress across navigation, refresh, sign-out and sign-in (6.6) | server state + `approval.html` |
| **Phase 3 – Block level** (Phase 3 SRS v1.1): roles and server-side sessions with CSRF; Select Panchayat SP-01..SP-08 with server check; New Requirements B2-01..B2-12 (Panchayat / Block toggle, In progress / Final chip, locked Panchayat rows); Familiarisation Block column B3-03; VGPP Mapping plan tabs, green view-only Panchayat features with popup, legend, ~100 m proximity flags and layer B4-01..B4-11; Block Sabha Resolution tabs B5-01..B5-03; Block Sabha approval process (same process as Phase 2, Block template) | `block-select.html`, steps 2–5 in block mode, `approval.html?level=block` |
| Block and District review of a submitted Gram Sabha resolution: signed PDF, works from the approved resolution, accept / return with reason, saved on the server; the District sees the works the Block accepted (see CHANGES_2026-11-19_review_fixes.md) | `block-review.html`, `/reviews/...` API |

The Gram Sabha resolution follows MoRD's "v4 Final template of Gram Sabha" (see CHANGES_2026-11-19_v4_template_english.md).
Not yet done: the official Block Sabha resolution template (a provisional one in the same structure is used),
the official A0 map sheet layout (a provisional A0 sheet is provided, see CHANGES_2026-11-19.md), the Step 5 Certificate View drawer,
NRIS ID columns (B4-12) and the Block dashboard (TBD in the specification; its figures are sample data).

## Demo accounts

| Username | Role |
|---|---|
| `sureli_planner` | Panchayat Planner, Sureli GP |
| `kanker_block` | Block Approver, Kanker block |
| `kanker_district` | District Authority, Kanker |

The password is `VGPP_DEMO_PASSWORD` from `.env` (default `demo-password`). It is set when an account is first
created; start once with `VGPP_RESET_DEMO_PASSWORDS=1` to apply a changed password.

Demo walk-through: sign in as `sureli_planner` → Plan Preparation → Step 5 → **Approval Process** → View → Approve
→ Print (choose "Save as PDF" or a printer) → Upload the printed/scanned PDF → Submit. Then sign in as
`kanker_block` → Block Planning → Select Panchayat (Sureli) → add Block works in Step 2, plot them in Step 4 →
Step 5 → **Block Approval Process**.

## Hosting on https://your-server (outer reverse proxy, <server-ip>:5055)

Each location must appear only once in the main nginx.conf. Because the site is HTTPS and the app uses
session cookies, uploads and CSRF protection, the outer proxy must pass the original scheme and host:

```nginx
location /vbgramg/vgpp/ {
    proxy_pass http://<server-ip>:6036;
    proxy_set_header Host              $host;
    proxy_set_header X-Forwarded-Proto https;     # the browser is on https
    proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
    client_max_body_size 21m;                     # signed resolution PDFs up to 20 MB
    proxy_read_timeout 120s;                      # PDF verification can take a few seconds
}
location /vbgramg/vgpp/api/ {
    proxy_pass http://<server-ip>:6034;           # (or 6036; the frontend nginx forwards /api/ too)
    proxy_set_header Host              $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
    client_max_body_size 21m;
    proxy_read_timeout 120s;
}
```

Matching settings in `.env` (already set):

| Setting | Value | Why |
|---|---|---|
| `DJANGO_ALLOWED_HOSTS` | `your-server,<server-ip>,localhost,127.0.0.1` | Host names Django answers; localhost is used by the container health check. If the outer proxy sends a different `Host`, add it here (otherwise HTTP 400). |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://your-server` | Browser origin allowed to make changes. Without it sign-in works but every change is refused (HTTP 403). |
| `DJANGO_SECURE_COOKIES` | `1` | Session and CSRF cookies are sent only over HTTPS (path `/vbgramg/vgpp/`). |

With secure cookies, signing in directly on `http://<host>:6036` does not work. For testing over plain HTTP, set
`DJANGO_SECURE_COOKIES=0` and add `http://<host>:6036` to `DJANGO_CSRF_TRUSTED_ORIGINS`, then
`docker compose up -d`. The frontend nginx keeps redirects relative (`absolute_redirect off`) and passes on the
`X-Forwarded-Proto` it receives, so redirects and Django both see https. All page links and API calls are relative
and all external resources (fonts, Leaflet, map tiles, Bhuvan WMS) are https, so there is no mixed content.

## Run

```sh
cp .env.example .env        # set DJANGO_SECRET_KEY and VGPP_DEMO_PASSWORD (hosting values are preset)
docker compose up -d --build
docker compose ps           # backend should show "healthy"
```

On start the backend applies database migrations and creates the demo accounts. The SQLite database and the
uploaded signed resolutions are kept in the Docker volume `vgpp_var` (`/app/var` in the container), so they survive
rebuilds. `docker compose down -v` deletes them.

## Structure

```
vgpp_mvp_docker/
├── docker-compose.yml          # backend 6034→8000 (+ volume vgpp_var), frontend 6036→80
├── .env / .env.example         # secret key, CSRF origins, demo password, ports
├── backend/
│   ├── Dockerfile, entrypoint.sh  # migrate + seed demo accounts, then gunicorn
│   ├── requirements.txt        # Django, django-ninja, segno (QR), pypdfium2 + zxing-cpp (PDF/QR verification)
│   ├── data/                   # sample data: sureli.json, kanker.json
│   ├── vgpp_api/               # settings, urls, api.py (sample-data endpoints)
│   ├── workflow/               # models, api.py (auth, plans, resolutions), documents.py, verify.py, masters.py
│   └── tests/                  # python manage.py test tests
└── frontend/
    ├── nginx.conf              # :80  /vbgramg/vgpp/ → static, /vbgramg/vgpp/api/ → backend:8000
    └── html/                   # the app (approval.html = approval process)
```

After changing anything in `frontend/html`, rebuild: `docker compose up -d --build`.

## API endpoints (after `/vbgramg/vgpp/api`)

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/login`, `/auth/logout` · GET `/auth/me` | Session sign-in; role and area come from the account |
| GET | `/block/panchayats` · POST `/block/select-panchayat` | Select Panchayat (block approver; out-of-block is refused) |
| GET / PUT | `/plans/{gp\|block}/{unit}/{fy}` | Perspective works and Annual Action Plan; PUT is refused (409) while locked |
| POST | `/resolutions/open` | Create the Draft resolution or reuse the existing one |
| GET | `/resolutions?level=gp\|block` · `/resolutions/{id}` | List with counters · resolution with document and page QR codes |
| POST | `/resolutions/{id}/approve` · `/print-closed` · `/submit` | Approve (idempotent) · print dialogue closed · final submission |
| POST / GET / DELETE | `/resolutions/{id}/document` | Upload and verify the signed PDF · view it · remove it (before submission) |
| DELETE | `/resolutions/{id}` | Delete an approved, unsubmitted resolution |
| GET | `/health`, `/gp/…/boundary`, `/gp/…/assets`, `/catalogue`, `/districts/…/blocks`, `/blocks/…/panchayats`, `/layers` | Sample masters (unchanged) |

## Notes

- **Ports:** backend container port 8000 is published on the host as 6034, frontend port 80 as 6036 (change with VGPP_API_PORT / VGPP_WEB_PORT in `.env`).
- **Planning data:** Steps 1–5 still edit a copy in the browser; when signed in, every change is saved to the server, which holds the plan used for the resolution and enforces the locks. Without sign-in the planning steps work as a local prototype.
- **Resolution code input:** `["33","3310","3310014","3310014060","<UTC approval time>",<work count>]` (NREGA codes as strings). Block Sabha resolutions use `""` for the Panchayat code.
- **Verification scope:** the QR check proves that the uploaded pages carry the identifiers of the approved resolution; it does not check signatures or the rest of the page content (spec 8.8).
- **External services:** Bhuvan map layers and base-map tiles load directly from the browser, so the host needs internet access.
- **Changing the prefix:** edit the `location` blocks in `frontend/nginx.conf`, the `COPY` target in `frontend/Dockerfile`, the path in `backend/vgpp_api/urls.py` and `COOKIE_PATH` in `backend/vgpp_api/settings.py`.
