"""Fetch from the APIs into our tables.

Refresh happens two ways, so the MVP needs no extra scheduler container:
  * automatically: when a screen asks for data that is older than its refresh interval, a background
    refresh starts and the screen gets the saved data straight away;
  * on a schedule (server): `python manage.py sync_external` from cron / Celery beat.
Both use the same functions below. Each run is recorded in SyncRun.
"""
import contextlib
import logging
import math
import os
import threading
from datetime import timedelta

from django.db import close_old_connections, transaction
from django.db.models import Q
from django.utils import timezone

from workflow import masters

from . import clients, codes, matching
from .models import EstimateTemplate, ExternalAsset, NrisWork, PermissibleWork, Recommendation, SyncRun, WaterSource

log = logging.getLogger("vgpp.integrations")

# Refresh policy (23 Nov 2026). Saved on our server and refreshed when older than these hours (daily), by the
# hourly background check below and whenever a screen opens. Override in .env, e.g. VGPP_REFRESH_HOURS_ESTIMATES=24
# Called in real time instead (never cached): NRIS duplicate check (Step 4), NRIS temporary / approved work IDs.
# e-Jal runs when a planner asks for recommendations; Bhuvan / India-WRIS map tiles are kept 90 days (maps.py).
REFRESH_HOURS = {"estimates": 24, "egramswaraj": 24, "jalshakti": 24, "nris": 24, "works": 24}
ASSET_YEARS = int(os.environ.get("VGPP_EGRAMSWARAJ_YEARS", "5") or 5)
DUPLICATE_METRES = 30
SAMPLE_GP = "3310014060"  # the saved sample responses (samples/*.json) belong to Sureli
_running = set()
_lock = threading.Lock()


def refresh_hours(source):
    try:
        return float(os.environ.get(f"VGPP_REFRESH_HOURS_{source.upper()}", REFRESH_HOURS[source]))
    except ValueError:
        return REFRESH_HOURS[source]


def _f(v):
    try:
        return float(str(v).replace(",", "")) if v not in (None, "") else None
    except ValueError:
        return None


class Run:
    """Context manager that records one SyncRun. An error ends the run as failed without raising."""
    def __init__(self, source, scope):
        self.run = SyncRun.objects.create(source=source, scope=scope, mode=clients.mode(source))

    def __enter__(self):
        return self.run

    def __exit__(self, et, ev, tb):
        r = self.run
        r.finished_at, r.ok = timezone.now(), et is None
        if ev is not None:
            r.message = str(ev)[:2000]
            log.warning("sync %s %s failed: %s", r.source, r.scope, ev)
        r.save()
        return True  # the error is recorded on the run (and shown on the Data sources page); the saved data is kept


def _load(source, run, fetch, have_saved):
    """Call the live API. If it fails and nothing was saved before, read the sample response instead,
    so a screen is never empty; the run is then marked as sample. If data was saved before, the error is
    raised: the run is recorded as failed and the screens keep showing the saved data."""
    # No sample data is ever shown instead of live data: a failed call is recorded and the screen shows what
    # was saved before (or nothing, with the error), so no Panchayat sees another Panchayat's demo data.
    return fetch()


def _note(run, msg):
    return (getattr(run, "fallback_note", "") + " " + msg).strip()


def last_ok(source, scope):
    return SyncRun.objects.filter(source=source, scope=scope, ok=True).order_by("-started_at").first()


def last_run(source, scope):
    return SyncRun.objects.filter(source=source, scope=scope).exclude(ok=None).order_by("-started_at").first()


def status(source, scope):
    ok, last = last_ok(source, scope), last_run(source, scope)
    fallback = bool(ok and ok.mode == "sample" and clients.mode(source) == "live")
    return {"source": source, "scope": scope, "mode": "sample" if fallback else clients.mode(source), "fallback": fallback,
            "updated_at": ok.finished_at.isoformat() if ok else None,
            "last_error": (last.message if last and not last.ok else ""),
            "refreshing": is_running(source, scope)}


def is_running(source, scope):
    """Running in this process, or (another server worker) a run started in the last 30 minutes that has not finished."""
    if f"{source}:{scope}" in _running:
        return True
    return SyncRun.objects.filter(source=source, scope=scope, ok=None,
                                  started_at__gt=timezone.now() - timedelta(minutes=30)).exists()


# ------------------------------------------------------------------ 1. estimates

def sync_estimates(state_code=None):
    state_code = state_code or masters.STATE["code"]
    with Run("estimates", state_code) as run:
        rows = _load("estimates", run, lambda: clients.fetch_estimates(state_code),
                     EstimateTemplate.objects.filter(state_code=state_code, active=True).exists())
        seen = set()
        with transaction.atomic():
            for t in rows:
                tid = int(t.get("id") or t.get("_id"))
                sno, cid, how = matching.match_template(t.get("template_name", ""))
                old = EstimateTemplate.objects.filter(state_code=state_code, template_id=tid).first()
                if old and old.match == "manual":  # an admin's manual match is kept
                    cid, how, sno = old.catalogue_id, "manual", old.sno
                EstimateTemplate.objects.update_or_create(state_code=state_code, template_id=tid, defaults=dict(
                    name=t.get("template_name", "")[:400], master_category=t.get("master_category", "")[:200],
                    sub_category=t.get("sub_category", "")[:400], work_type=t.get("work_type", "")[:120],
                    beneficiary_type=t.get("pro_beneficiary_type", "")[:40], work_cat_code=t.get("work_cat_code", "")[:10],
                    shape_type=t.get("shape_type", "")[:20], unit_value=_f(t.get("shape_type_value")) or None,
                    unit=t.get("shape_type_unit", "")[:30], unskilled=_f(t.get("unskilled_amount")) or 0,
                    skilled=_f(t.get("skilled_amount")) or 0, semi_skilled=_f(t.get("semi_skilled_amount")) or 0,
                    material=_f(t.get("material_amount")) or 0, total=_f(t.get("total_estimate_cost")) or 0,
                    labour_pct=_f(t.get("labour_cost_perc")), material_pct=_f(t.get("material_cost_perc")),
                    persondays=_f(t.get("expected_persondays")), sno=sno, catalogue_id=cid, match=how,
                    active=True, raw=t))
                seen.add(tid)
            EstimateTemplate.objects.filter(state_code=state_code).exclude(template_id__in=seen).update(active=False)
        run.records = len(rows)
        matched = EstimateTemplate.objects.filter(state_code=state_code, active=True).exclude(catalogue_id=None).count()
        run.message = _note(run, f"{len(rows)} templates, {matched} matched to the 375 works")
    return run


# ------------------------------------------------------------------ 1b. permissible works (NREGA)

def _s(v, n):
    return str(v or "").strip()[:n]


def sync_works(state_code=None):
    """The state's permissible works from the NREGA API, linked by name to our 375-work catalogue.
    The rows of the state are replaced only after a good reply; a failed call keeps the saved rows."""
    state_code = (state_code or masters.STATE["code"])[:2]
    with Run("works", state_code) as run:
        if clients.mode("works") == "sample" and not (clients.env("VGPP_API_MODE_WORKS") or clients.env("VGPP_API_MODE")):
            raise clients.ApiError("Set VGPP_WORKS_USERNAME and VGPP_WORKS_PASSWORD in .env")
        rows = clients.fetch_permissible_works(state_code)
        objs, unmatched = [], 0
        for r in rows:
            name = _s(r.get("vbgramgWorks") or r.get("permissibleWork"), 400)
            if not name:
                continue
            cid, _ = matching.match_work_name(name)
            if cid is None and r.get("permissibleWork"):
                cid, _ = matching.match_work_name(r["permissibleWork"])
            unmatched += cid is None
            objs.append(PermissibleWork(
                state_code=state_code, category_id=_s(r.get("categoryId"), 20), sub_category_id=_s(r.get("subCategoryId"), 20),
                name=name, master_category=_s(r.get("vbgMasterCategory"), 200), sub_category=_s(r.get("vbgSubCategory"), 400),
                work_type=_s(r.get("vbgWorkType") or r.get("workType"), 200), activity_type=_s(r.get("activityType"), 60),
                beneficiary_type=_s(r.get("beneficiaryType"), 40), shape_type=_s(r.get("shapeType"), 20),
                unit=_s(r.get("unitExtentLengthEach"), 40), unit_description=_s(r.get("unitDescription"), 120),
                min_unit=_f(r.get("minUnit")), max_unit=_f(r.get("maxUnit")), rate=_f(r.get("rateRs")),
                limit_lakh=_f(r.get("expenditureLimit")), catalogue_id=cid, raw=r))
        with transaction.atomic():
            PermissibleWork.objects.filter(state_code=state_code).delete()
            PermissibleWork.objects.bulk_create(objs, batch_size=500)
        run.records = len(objs)
        run.message = f"{len(objs)} works, {len(objs) - unmatched} matched to the 375 works" + (f", {unmatched} not matched" if unmatched else "")
    return run


def state_catalogue(state_code):
    """{catalogue id: values from the NREGA API} for one state; empty until a good sync."""
    out = {}
    for w in PermissibleWork.objects.filter(state_code=state_code[:2]).exclude(catalogue_id=None).order_by("id"):
        v = {"min": w.min_unit, "max": w.max_unit, "rate": w.rate, "limit": w.limit_lakh, "unit": w.unit,
             "udesc": w.unit_description, "shape": w.shape_type}
        out.setdefault(w.catalogue_id, {k: x for k, x in v.items() if x not in (None, "")})
    return out


# ------------------------------------------------------------------ 2. e-Jal

def run_recommendation(gp_code):
    rec, _ = Recommendation.objects.get_or_create(gp_code=gp_code)
    had = rec.status == Recommendation.DONE and bool(rec.works)
    rec.status, rec.step, rec.label, rec.error, rec.mode = Recommendation.RUNNING, 0, "Starting", "", clients.mode("ejal")
    rec.save()

    def progress(step, total, label):
        Recommendation.objects.filter(pk=rec.pk).update(step=step, steps=total or 5, label=str(label)[:120])

    try:
        with Run("ejal", gp_code) as run:
            payload = _load("ejal", run, lambda: clients.fetch_ejal(codes.nrega_chain(gp_code), progress),
                            had or gp_code != SAMPLE_GP)  # the sample recommendations are Sureli's
            works = []
            for w in payload.get("works") or []:
                cid, cands = matching.match_work_name(w.get("work_name", ""))
                works.append({"work_name": str(w.get("work_name", ""))[:200], "quantity": w.get("quantity"),
                              "catalogue_id": cid, "alternatives": cands})
            run.records = len(works)
            run.message = _note(run, f"{len(works)} works ({'cached by e-Jal' if payload.get('cached') else 'new run'})")
        if not run.ok:
            raise clients.ApiError(run.message)
        rec.refresh_from_db()
        rec.works, rec.location, rec.status, rec.step = works, payload.get("location") or {}, Recommendation.DONE, rec.steps
        rec.mode = run.mode
        rec.label = "Done"
    except Exception as e:  # noqa: BLE001 - the error is shown on screen and kept in the sync log
        rec.refresh_from_db()
        if had:  # keep the recommendations saved from the last good run
            rec.status, rec.error, rec.label = Recommendation.DONE, f"The latest run failed, so the saved result is shown: {e}"[:1000], "Done"
        else:
            rec.status, rec.error = Recommendation.FAILED, str(e)[:1000]
    rec.finished_at = timezone.now()
    rec.save()
    return rec


# ------------------------------------------------------------------ 3. eGramSwaraj assets

def parse_lat_lon(s):
    """eGramSwaraj 'lat_lon': '23.75-77.20' for a point, or 'lat1,lat2,...-lng1,lng2,...' for a line."""
    try:
        lats, lngs = str(s or "").split("-", 1)
        pts = [[float(a), float(b)] for a, b in zip(lats.split(","), lngs.split(",")) if a.strip() and b.strip()]
    except ValueError:
        return []
    return [p for p in pts if 6 <= p[0] <= 38 and 68 <= p[1] <= 98]  # inside India only


def metres(a, b):
    dy = (a[0] - b[0]) * 111_320
    dx = (a[1] - b[1]) * 111_320 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


FAR_GEOTAG_METRES = 3000


def clean_line(parts):
    """Keep only the main group of an asset's geotag points. Points are grouped when they are within 3 km of
    another point of the group, so a long road photographed along its length stays whole; a separate small group
    far away (e.g. photos taken at the block office) is dropped and no longer draws a long line across the map."""
    pts = [tuple(p) for part in parts or [] for p in part]
    uniq = list(dict.fromkeys(pts))
    if len(uniq) < 2:
        return parts
    group = list(range(len(uniq)))
    def root(k):
        while group[k] != k:
            group[k] = group[group[k]]
            k = group[k]
        return k
    for a in range(len(uniq)):
        for b in range(a + 1, len(uniq)):
            if metres(uniq[a], uniq[b]) <= FAR_GEOTAG_METRES:
                group[root(a)] = root(b)
    size = {}
    for p in pts:  # repeated photos at one spot count, so the group with most geotags wins
        r = root(uniq.index(p))
        size[r] = size.get(r, 0) + 1
    main = max(size, key=size.get)
    keep = {p for p in uniq if root(uniq.index(p)) == main}
    kept = [[p for p in part if tuple(p) in keep] for part in parts]
    return [k for k in kept if k] or parts


def sync_assets(gp_code, years=None):
    with Run("egramswaraj", gp_code) as run:
        this_fy = timezone.localdate().year - (1 if timezone.localdate().month < 4 else 0)
        years = years or list(range(this_fy - ASSET_YEARS + 1, this_fy + 1))

        def fetch():
            live = clients.mode("egramswaraj") == "live"
            if not live and gp_code != SAMPLE_GP:
                return []  # the sample rows are Sureli's; other Panchayats get none in sample mode
            st_lgd, gp_lgd = codes.lgd_for_gp(gp_code) if live else ("22", "0")
            out = []
            for y in years:
                out += clients.fetch_egramswaraj(st_lgd, gp_lgd, y)
            return out
        rows = _load("egramswaraj", run, fetch, gp_code != SAMPLE_GP  # only Sureli has a sample
                     or ExternalAsset.objects.filter(source="egramswaraj", gp_code=gp_code).exists())
        grouped = {}
        for r in rows:  # one row per geotag point -> one asset
            cd = str(r.get("asset_cd") or "")
            if cd:
                grouped.setdefault(cd, []).append(r)
        mgnrega = [[a["lat"], a["lng"], a["code"]] for a in _bhoogram_assets()]
        with transaction.atomic():
            for cd, rs in grouped.items():
                r0 = rs[0]
                # each geotag row is one part (a point, or a line segment); identical repeated points are dropped
                parts = []
                for r in rs:
                    part = []
                    for p in parse_lat_lon(r.get("lat_lon")):
                        if not part or p != part[-1]:
                            part.append(p)
                    if part and part not in parts:
                        parts.append(part)
                parts = clean_line(parts)
                pts = [p for part in parts for p in part]
                draw = str(r0.get("plygn_draw") or "P").upper()
                shape = ("line" if draw == "L" and any(len(x) > 1 for x in parts)
                         else "area" if draw in ("A", "G") and len(pts) > 2 else "point")
                rep = parts[0][0] if parts else [None, None]
                dup = ""
                if rep[0] is not None:
                    near = [m for m in mgnrega if metres(rep, m) <= DUPLICATE_METRES]
                    dup = near[0][2] if near else ""
                ExternalAsset.objects.update_or_create(source="egramswaraj", asset_cd=cd, defaults=dict(
                    gp_code=gp_code, fin_yr=str(r0.get("fin_yr", ""))[:10], activity_cd=str(r0.get("activity_cd", ""))[:20],
                    activity_name=str(r0.get("activity_name", ""))[:200], activity_status=str(r0.get("activity_stts", ""))[:10],
                    cost=_f(r0.get("activity_cost")), name=str(r0.get("ast_nm", ""))[:400],
                    category=str(r0.get("ast_cat_name", ""))[:200], sub_category=str(r0.get("ast_subcat_name", ""))[:200],
                    shape=shape, coords=parts[:500], lat=rep[0], lng=rep[1], duplicate_of=dup, raw=rs[:50]))
            # assets of the years just loaded that the API no longer returns are removed
            gone = ExternalAsset.objects.filter(source="egramswaraj", gp_code=gp_code).exclude(asset_cd__in=list(grouped))
            gone.filter(_fy_filter(years)).delete()
        run.records = len(grouped)
        run.message = _note(run, f"{len(grouped)} assets from {len(rows)} geotag rows, years {years[0]}-{years[-1]}")
    return run


def _fy_filter(years):
    """Assets whose financial year is one of these start years ("2024", "2024-25", "2024-2025" all match 2024)."""
    q = Q(pk__in=[])
    for y in years:
        q |= Q(fin_yr__startswith=str(y))
    return q


def _bhoogram_assets():
    import json
    from django.conf import settings
    return []  # the old sample list (from the first demo) is no longer used: no sample data


# ------------------------------------------------------------------ 4. Jal Shakti water sources

def sync_water(gp_code):
    with Run("jalshakti", gp_code) as run:
        def fetch():
            live = clients.mode("jalshakti") == "live"
            if not live and gp_code != SAMPLE_GP:
                return []  # the sample sources are Sureli's; other Panchayats get none in sample mode
            st_lgd, gp_lgd = codes.lgd_for_gp(gp_code) if live else ("22", "0")
            return clients.fetch_jalshakti(st_lgd, gp_lgd)
        rows = _load("jalshakti", run, fetch, gp_code != SAMPLE_GP or WaterSource.objects.filter(gp_code=gp_code).exists())
        n, seen = 0, []
        with transaction.atomic():
            for r in rows:
                lat, lng = _f(r.get("Latitude")), _f(r.get("Longitude"))
                if lat is None or lng is None or not r.get("SourceId"):
                    continue
                WaterSource.objects.update_or_create(source_id=str(r["SourceId"]), defaults=dict(
                    gp_code=gp_code, village=str(r.get("VillageName", ""))[:120], village_lgd=str(r.get("LGD_VillageId", ""))[:12],
                    category=str(r.get("SourceTypeCategory", ""))[:60], source_type=str(r.get("SourceType", ""))[:120],
                    location=str(r.get("Location", ""))[:300], lat=lat, lng=lng,
                    cgwb_reported=str(r.get("Is_CGWB_Quantity_Reported", ""))[:10], raw=r))
                n += 1
                seen.append(str(r["SourceId"]))
            WaterSource.objects.filter(gp_code=gp_code).exclude(source_id__in=seen).delete()  # sources no longer listed
        run.records = n
        run.message = _note(run, f"{n} water sources")
    return run


# ------------------------------------------------------------------ 5. NRIS rural assets

def sync_nris_assets(gp_code):
    """Existing rural assets of a GP from NRIS, one call per scheme (NRIS_ASSET_SCHEMES)."""
    with Run("nris", gp_code) as run:
        schemes = clients.config()["nris_asset_schemes"]

        def fetch():
            live = clients.mode("nris") == "live"
            if not live and gp_code != SAMPLE_GP:
                return []  # the sample assets are Sureli's
            # panchayatCode is taken to be the LGD code (to be confirmed by DoRD)
            gp_lgd = codes.lgd_for_gp(gp_code)[1] if live else "0"
            out = []
            for sc in schemes:
                out += clients.fetch_nris_assets(gp_lgd, sc)
            return out
        rows = _load("nris", run, fetch, gp_code != SAMPLE_GP or ExternalAsset.objects.filter(source="nris", gp_code=gp_code).exists())
        seen = []
        with transaction.atomic():
            for r in rows:
                aid = str(r.get("PublicAssetId") or "").strip()[:60]
                pts = clients.parse_geojson_points(r.get("GeoJson"))
                if not aid or aid in seen:
                    continue
                geo = str(r.get("Geotype") or "Point").lower()
                shape = "line" if "line" in geo and len(pts) > 1 else "area" if "polygon" in geo and len(pts) > 2 else "point"
                rep = pts[0] if pts else [None, None]
                name = str(r.get("AssetsName") or "")
                ExternalAsset.objects.update_or_create(source="nris", asset_cd=aid, defaults=dict(
                    gp_code=gp_code, fin_yr=str(r.get("UpdatedOn") or "")[:10], activity_cd=str(r.get("SchemeAssetId") or "")[:20],
                    activity_name=str(r.get("schemeName") or "")[:200], activity_status=str(r.get("CurrentStatus") or "")[:10],
                    name=name[:400], category=str(r.get("Category") or "")[:200], sub_category=str(r.get("SubCategory") or "")[:200],
                    shape=shape, coords=[pts[:2000]] if pts else [], lat=rep[0], lng=rep[1], raw=[r]))
                seen.append(aid)
            ExternalAsset.objects.filter(source="nris", gp_code=gp_code).exclude(asset_cd__in=seen).delete()
        run.records = len(seen)
        run.message = _note(run, f"{len(seen)} assets ({', '.join(schemes)})")
    return run


# ------------------------------------------------------------------ 6. NRIS work IDs

def _nris_geometry(w):
    """Our plotted shape as NRIS geographic_coordinates ([lng, lat] pairs). The document shows only "Line"
    with one point; Point and Polygon are our reading (to be confirmed by DoRD)."""
    if w.get("lat") is not None and w.get("lng") is not None:
        return {"type": "Point", "coordinates": [[float(w["lng"]), float(w["lat"])]]}
    for key, typ in (("line", "Line"), ("area", "Polygon")):
        if w.get(key):
            return {"type": typ, "coordinates": [[float(b), float(a)] for a, b in w[key]][:2000]}
    return None


def _first_point(w):
    if w.get("lat") is not None and w.get("lng") is not None:
        return float(w["lat"]), float(w["lng"])
    for key in ("line", "area"):
        if w.get(key):
            return float(w[key][0][0]), float(w[key][0][1])
    return None


def feasibility(gp_code, lat, lng):
    """Duplicate check for one point (Step 4). Uses LGD codes in live mode."""
    gp_lgd = codes.lgd_for_gp(gp_code)[1] if clients.mode("nris") == "live" else "0"
    return clients.nris_feasibility(gp_lgd, lat, lng)


def queue_work_ids(res, approved_nos=None):
    """Make NrisWork rows for the annual works of an approved resolution and mark the works the District
    approved (approved_nos: annexure numbers such as "A1"). The IDs are then asked for in the background."""
    from workflow.models import Plan
    plan = Plan.objects.get(pk=res.plan_id)
    by_id = {w.get("id"): w for w in plan.works}
    annex = (res.snapshot or {}).get("annex_a") or []
    ids = [r.get("id") for r in annex] if annex and all(r.get("id") for r in annex) else list(plan.annual_order)
    cat = masters.catalogue_by_id()
    for i, wid in enumerate(ids, 1):
        w = by_id.get(wid)
        if not w:
            continue
        gp = str(w.get("gp") or plan.unit_code) if plan.level == "block" else plan.unit_code
        row, _ = NrisWork.objects.get_or_create(level=plan.level, unit_code=plan.unit_code, fy=plan.fy, work_id=wid, defaults=dict(
            gp_code=gp, resolution_id=res.pk, work_name=str(cat.get(w.get("cid"), {}).get("name") or w.get("name") or "")[:300],
            scheme_work_id=f"VGPP-{plan.level.upper()}-{plan.unit_code}-{plan.fy}-{wid}"[:80]))
        if row.resolution_id != res.pk:  # an ID asked for in Step 4 now belongs to this resolution
            row.resolution_id = res.pk
            row.save(update_fields=["resolution_id", "updated_at"])
        if approved_nos is not None and f"A{i}" in approved_nos and not row.want_approved:
            row.want_approved = True
            row.save(update_fields=["want_approved", "updated_at"])
    return start("nris_ids", f"res:{res.pk}")


def nris_work_ids(scope):
    """Ask NRIS for the missing IDs of one resolution's works (scope "res:<id>"), or of all works ("all").
    Safe to run again: a work that already has its ID is skipped."""
    from workflow.models import Plan, Resolution
    with Run("nris_ids", scope) as run:
        rows = NrisWork.objects.all() if scope == "all" else NrisWork.objects.filter(resolution_id=int(scope.split(":")[1]))
        rows = rows.exclude(status=NrisWork.APPROVED).exclude(status=NrisWork.DUPLICATE)
        rows = rows.exclude(resolution_id=None, temp_id="")  # a Step 4 "Get ID" that failed is retried by the planner, not here
        done = failed = 0
        for row in rows:
            res = Resolution.objects.filter(pk=row.resolution_id).first()
            plan = Plan.objects.filter(pk=res.plan_id).first() if res else None
            w = next((x for x in (plan.works if plan else []) if x.get("id") == row.work_id), None)
            if not w:
                row.status, row.error = NrisWork.FAILED, "The work is no longer in the plan."
                row.save()
                failed += 1
                continue
            # a sample ID (demo data, tests) is never sent to the live NRIS: its approved ID is a sample one too
            with (clients.use_sample("nris") if row.temp_id.startswith("T-SAMPLE-") else contextlib.nullcontext()):
                try:
                    row.mode = clients.mode("nris")
                    if not row.temp_id:
                        pt = _first_point(w)
                        if pt is None:
                            raise clients.ApiError("The work is not plotted on the map, so NRIS cannot check it.")
                        chain = codes.nrega_chain(row.gp_code)
                        lgd = {lv: codes.lgd(lv, chain[k]) for lv, k in (("state", "state"), ("district", "district"), ("block", "block"), ("gp", "gp"))}
                        if row.mode == "live" and not all(lgd.values()):
                            raise clients.ApiError(f"LGD codes are not loaded for {row.gp_code}.")
                        f = clients.nris_feasibility(lgd["gp"] or "0", pt[0], pt[1])
                        row.feasible, row.nearby_asset = f["feasible"], f["asset"] or {}
                        if not f["feasible"]:
                            a = f["asset"] or {}
                            row.status = NrisWork.DUPLICATE
                            row.error = (f"NRIS found a registered asset {a.get('public_asset_id', '')} ({a.get('asset_type', '')}, "
                                         f"{a.get('scheme', '')}) {a.get('distance_meters', '')} m away. No ID was created.")
                            row.save()
                            failed += 1
                            continue
                        est = w.get("est") if isinstance(w.get("est"), dict) else {}
                        row.temp_id = clients.nris_temp_id({
                            "state_lgd_code": lgd["state"], "district_lgd_code": lgd["district"], "block_lgd_code": lgd["block"],
                            "gp_lgd_code": lgd["gp"], # NRIS refuses an empty string here: a number, or null when the village was not chosen
                            "village_lgd_code": int(w["village_lgd"]) if str(w.get("village_lgd") or "").isdigit() else None,
                            "work_id": str(row.pk), "work_name": row.work_name, "scheme_name": clients.config()["nris_scheme"],
                            "scheme_work_id": row.scheme_work_id, "work_type": clients.config()["nris_work_type"], "asset_id": None,
                            "estimate_cost": est.get("total")})
                        row.temp_at, row.status = timezone.now(), NrisWork.TEMP
                    if row.want_approved and not row.approved_id:
                        geom = _nris_geometry(w)
                        if not geom:
                            raise clients.ApiError("The work is not plotted on the map.")
                        row.approved_id = clients.nris_approved_id(row.temp_id, geom)
                        row.approved_at, row.status = timezone.now(), NrisWork.APPROVED
                    row.error = ""
                    done += 1
                except Exception as e:  # noqa: BLE001 - kept on the row and shown on the Data sources page
                    row.status = row.status if row.temp_id else NrisWork.FAILED
                    row.error = str(e)[:1000]
                    failed += 1
            row.save()
        run.records = done
        run.message = f"{done} works updated, {failed} need attention"
    return run


# ------------------------------------------------------------------ background refresh

JOBS = {"estimates": sync_estimates, "egramswaraj": sync_assets, "jalshakti": sync_water, "ejal": run_recommendation,
        "nris": sync_nris_assets, "nris_ids": nris_work_ids, "works": sync_works}


def start(source, scope):
    """Run a job in a background thread (once at a time per source and scope). Returns False if already running."""
    key = f"{source}:{scope}"
    if is_running(source, scope):
        return False
    with _lock:
        if key in _running:
            return False
        _running.add(key)

    inline = os.environ.get("VGPP_SYNC_INLINE") == "1"  # tests: run in the request, on the request's connection

    def work():
        try:
            if not inline:
                close_old_connections()
            JOBS[source](scope)
        except Exception:  # noqa: BLE001 - already recorded in SyncRun
            log.exception("background %s failed", key)
        finally:
            if not inline:
                close_old_connections()  # a background thread must not leave its database connection open
            with _lock:
                _running.discard(key)

    if inline:
        work()
    else:
        threading.Thread(target=work, name=f"sync-{key}", daemon=True).start()
    return True


def ensure_fresh(source, scope):
    """Start a background refresh when the saved data is older than its interval. Does not wait."""
    ok = last_ok(source, scope)
    last = last_run(source, scope)
    hours = 0.25 if ok and ok.mode == "sample" and clients.mode(source) == "live" else refresh_hours(source)
    if ok and ok.finished_at > timezone.now() - timedelta(hours=hours):
        return False
    # after a failure, wait 15 minutes before trying again
    if last and not last.ok and last.finished_at and last.finished_at > timezone.now() - timedelta(minutes=15):
        return False
    return start(source, scope)


# ------------------------------------------------------------------ daily refresh without a cron job

_daily = {"on": False}


def refresh_stale():
    """Start a refresh of everything older than its interval (estimates, and each map-ready GP), and ask NRIS
    again for missing work IDs. Each job runs in the background, once at a time."""
    from workflow.models import Plan, Profile
    states = {c[:2] for c in Plan.objects.values_list("unit_code", flat=True)} or {masters.STATE["code"]}
    started = [s for st in states for s in ["estimates", "works"]
               if (s != "works" or clients.mode("works") == "live") and ensure_fresh(s, st[:2])]
    # only Panchayats that have a plan (there are logins for every Panchayat of a state; a Panchayat's data is
    # also refreshed when someone opens it). This keeps the daily refresh small for the government APIs.
    gps = {u for u in Plan.objects.filter(level__in=("gp", "block", "district")).values_list("unit_code", flat=True) if len(u) == 10}
    for code in gps:
        started += [s for s in ("egramswaraj", "jalshakti", "nris") if ensure_fresh(s, code)]
    if NrisWork.objects.filter(status__in=[NrisWork.PENDING, NrisWork.FAILED]).exists() and start("nris_ids", "all"):
        started.append("nris_ids")
    return started


def start_daily_refresh():
    """Hourly check in the web server (VGPP_BACKGROUND_REFRESH=0 turns it off): keeps saved data at most a day old."""
    if _daily["on"] or os.environ.get("VGPP_BACKGROUND_REFRESH", "1") == "0":
        return
    _daily["on"] = True

    def loop():
        import time
        time.sleep(60)  # let the server start first
        while True:
            try:
                close_old_connections()
                refresh_stale()
            except Exception:  # noqa: BLE001
                log.exception("hourly refresh check failed")
            finally:
                close_old_connections()
            time.sleep(3600)
    threading.Thread(target=loop, name="vgpp-daily-refresh", daemon=True).start()
