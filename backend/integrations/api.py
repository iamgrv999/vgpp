"""Routes the screens use for external data. They read only our own tables; refreshes run in the background."""
import re
from datetime import timedelta
from typing import Optional

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from workflow import masters
from workflow.api import can_read, prof, require

from . import clients, codes, estimates, maps, sync
from .models import Boundary, EstimateTemplate, ExternalAsset, LocationCode, NrisWork, PermissibleWork, Recommendation, SyncRun, WaterSource

router = Router(auth=django_auth, tags=["external data"])
GP_RE = re.compile(r"^\d{10}$")
ADMIN_ROLES = ("district", "mord", "sysadmin")


def gp_access(request, gp):
    if not GP_RE.match(gp) or not masters.panchayat(gp):
        raise HttpError(404, "Unknown Gram Panchayat.")
    require(can_read(prof(request), "gp", gp))


@router.get("/estimates")
def estimate_list(request):
    """Per-unit estimates for every permissible work that has a DoRD template (state of the user)."""
    state = (prof(request).state_code or masters.STATE["code"])[:2]
    sync.ensure_fresh("estimates", state)
    # items[work] = the newest template (the default); "options" lists every template of that work, newest first,
    # so the planner can choose one when DoRD publishes more than one model estimate for the same work.
    items = {}
    for t in EstimateTemplate.objects.filter(state_code=state, active=True).exclude(catalogue_id=None).order_by("-template_id"):
        k = str(t.catalogue_id)
        if k not in items:
            items[k] = dict(estimates.per_unit(t), options=[])
        items[k]["options"].append(estimates.per_unit(t))
    return {"status": sync.status("estimates", state), "count": len(items), "items": items,
            "rule": "Template with a unit size: cost x quantity / unit size. Without a unit size: cost per work x quantity."}


@router.get("/recommendations/{gp}")
def recommendation_get(request, gp: str):
    gp_access(request, gp)
    rec = Recommendation.objects.filter(gp_code=gp).first()
    if not rec:
        return {"status": "none", "mode": clients.mode("ejal")}
    if rec.status in (Recommendation.QUEUED, Recommendation.RUNNING) and not sync.is_running("ejal", gp) \
            and rec.requested_at < timezone.now() - timedelta(minutes=2):
        # the run was interrupted (for example the server restarted): let the planner start it again
        rec.status, rec.error = Recommendation.FAILED, "The previous request was interrupted. Please try again."
        rec.save(update_fields=["status", "error"])
    cat = masters.catalogue_by_id()
    works = [dict(w, name=cat.get(w.get("catalogue_id"), {}).get("name")) for w in rec.works]
    return {"status": rec.status, "step": rec.step, "steps": rec.steps, "label": rec.label, "error": rec.error,
            "works": works, "mode": rec.mode, "finished_at": rec.finished_at.isoformat() if rec.finished_at else None}


@router.post("/recommendations/{gp}/run")
def recommendation_run(request, gp: str):
    gp_access(request, gp)
    rec = Recommendation.objects.filter(gp_code=gp).first()
    if sync.is_running("ejal", gp):
        return {"started": False, "status": rec.status if rec else "running"}
    Recommendation.objects.update_or_create(gp_code=gp, defaults={"status": Recommendation.QUEUED, "step": 0, "label": "Queued", "error": "", "requested_at": timezone.now()})
    sync.start("ejal", gp)
    return {"started": True}


def _nris_photo(a):
    raw = a.raw[0] if isinstance(a.raw, list) and a.raw else {}
    return clients.nris_photo_url(raw.get("photoURL"))


def _asset(a):
    return {"id": a.asset_cd, "category": a.category, "sub_category": a.sub_category, "activity": a.activity_name,
            "status": a.activity_status, "fin_yr": a.fin_yr, "cost": a.cost, "shape": a.shape, "coords": sync.clean_line(a.coords),
            "lat": a.lat, "lng": a.lng, "duplicate_of": a.duplicate_of, "photo": True}


@router.get("/assets/{gp}")
def asset_list(request, gp: str):
    """eGramSwaraj assets of a GP. The Hindi asset name is not sent (English-only UI)."""
    gp_access(request, gp)
    sync.ensure_fresh("egramswaraj", gp)
    rows = ExternalAsset.objects.filter(gp_code=gp, source="egramswaraj").order_by("category", "asset_cd")
    return {"status": sync.status("egramswaraj", gp), "count": rows.count(), "items": [_asset(a) for a in rows]}


@router.get("/assets/{gp}/photo/{asset_cd}")
def asset_photo(request, gp: str, asset_cd: str):
    """The asset's geotagged photo, fetched once through our server and then served from our disk."""
    gp_access(request, gp)
    asset = ExternalAsset.objects.filter(gp_code=gp, asset_cd=asset_cd).first() if re.fullmatch(r"[A-Za-z0-9_-]{1,60}", asset_cd) else None
    nris = bool(asset) and asset.source == "nris"
    url = _nris_photo(asset) if nris else None
    if not asset or (nris and not url) or (not nris and not asset_cd.isdigit()):
        raise HttpError(404, "No photo for this asset.")
    folder = settings.MEDIA_ROOT / "asset_photos"
    path = folder / (f"nris_{asset_cd}.img" if nris else f"{asset_cd}.img")
    last = None if nris else sync.last_ok("egramswaraj", gp)
    if last and last.mode == "sample":  # these assets are the sample (live API was not reachable): sample photo
        with clients.use_sample("egramswaraj"):
            body, _ = clients.fetch_egramswaraj_photo(asset_cd)
        resp = HttpResponse(body, content_type="image/jpeg")
        resp["X-Content-Type-Options"] = "nosniff"
        return resp
    if not path.exists():
        try:
            body, ctype = clients.fetch_nris_photo(url) if nris else clients.fetch_egramswaraj_photo(asset_cd)
        except clients.ApiError as e:
            raise HttpError(404, str(e)) from None
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    body = path.read_bytes()
    ctype = "image/png" if body[:4] == b"\x89PNG" else "image/webp" if body[:4] == b"RIFF" else "image/jpeg"
    resp = HttpResponse(body, content_type=ctype)
    resp["Cache-Control"] = "private, max-age=86400"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@router.get("/water/{gp}")
def water_list(request, gp: str):
    gp_access(request, gp)
    sync.ensure_fresh("jalshakti", gp)
    rows = WaterSource.objects.filter(gp_code=gp).order_by("village", "source_id")
    return {"status": sync.status("jalshakti", gp), "count": rows.count(), "items": [
        {"id": w.source_id, "village": w.village, "category": w.category, "type": w.source_type, "location": w.location,
         "lat": w.lat, "lng": w.lng, "cgwb_reported": w.cgwb_reported} for w in rows]}


# ------------------------------------------------------------------ NRIS

def _ascii(v):
    v = str(v or "")
    return v if v.isascii() else ""  # English-only UI: a name in another script is not sent


@router.get("/nris-assets/{gp}")
def nris_asset_list(request, gp: str):
    """Existing rural assets of a GP registered in NRIS (all schemes in NRIS_ASSET_SCHEMES)."""
    gp_access(request, gp)
    sync.ensure_fresh("nris", gp)
    rows = ExternalAsset.objects.filter(gp_code=gp, source="nris").order_by("category", "asset_cd")
    return {"status": sync.status("nris", gp), "count": rows.count(), "items": [
        {"id": a.asset_cd, "scheme_asset_id": a.activity_cd, "scheme": a.activity_name, "name": _ascii(a.name),
         "category": a.category, "sub_category": a.sub_category, "status": a.activity_status, "updated": a.fin_yr,
         "shape": a.shape, "coords": a.coords, "lat": a.lat, "lng": a.lng} for a in rows]}


class PointIn(Schema):
    gp: str
    lat: float
    lng: float


@router.post("/nris/feasibility")
def nris_feasibility(request, body: PointIn):
    """NRIS duplicate check for a plotted point (Step 4). Never blocks planning: an error is returned as a note."""
    gp_access(request, body.gp)
    if not (6 <= body.lat <= 38 and 68 <= body.lng <= 98):
        raise HttpError(400, "The point is outside India.")
    try:
        r = sync.feasibility(body.gp, body.lat, body.lng)
    except (clients.ApiError, LookupError) as e:
        return {"feasible": None, "asset": None, "mode": clients.mode("nris"), "error": str(e)[:300]}
    return dict(r, mode=clients.mode("nris"), error="")


def _nris_row(n):
    return {"work_id": n.work_id, "work_name": n.work_name, "gp_code": n.gp_code, "level": n.level, "unit_code": n.unit_code,
            "fy": n.fy, "status": n.status, "temp_id": n.temp_id, "temp_at": n.temp_at.isoformat() if n.temp_at else None,
            "approved_id": n.approved_id, "approved_at": n.approved_at.isoformat() if n.approved_at else None,
            "district_approved": n.want_approved, "nearby_asset": n.nearby_asset, "mode": n.mode, "error": n.error}


@router.get("/nris/works/{level}/{unit}/{fy}")
def nris_works(request, level: str, unit: str, fy: str):
    require(level in ("gp", "block", "district") and can_read(prof(request), level, unit))
    return {"items": [_nris_row(n) for n in NrisWork.objects.filter(level=level, unit_code=unit, fy=fy).order_by("pk")]}


@router.post("/nris/retry")
def nris_retry(request):
    """Ask NRIS again for every work that has no ID yet (District / MoRD)."""
    admin(request)
    return {"started": sync.start("nris_ids", "all")}


# ------------------------------------------------------------------ Data sources (District / MoRD)

def admin(request):
    require(prof(request).role in ADMIN_ROLES, "Only District, MoRD or System Admin users can manage data sources.")


@router.get("/sources")
def sources(request):
    admin(request)
    state = masters.STATE["code"]
    gps = [p["code"] for p in masters.panchayats(masters.BLOCK["code"]) if p["active"]]
    runs = SyncRun.objects.order_by("-started_at")[:30]
    tpl = EstimateTemplate.objects.filter(state_code=state, active=True).order_by("template_id")
    cat = masters.catalogue_by_id()
    mine = [p["code"] for p in masters.panchayats(masters.BLOCK["code"])]  # the Panchayats this portal plans for
    codes_total = len(mine)
    codes_lgd = LocationCode.objects.filter(level="gp", nrega_code__in=mine).exclude(lgd_code="").count()
    codes_loaded = LocationCode.objects.filter(level="gp").exclude(lgd_code="").count()
    return {
        "sources": [
            dict(sync.status("estimates", state), title="Estimates (DoRD Model Sharing)", count=tpl.count(), needs="State NREGA code"),
            dict(sync.status("works", state), title="Permissible works (NREGA)", count=PermissibleWork.objects.filter(state_code=state).count(),
                 needs="State NREGA code, username and password"),
            *[dict(sync.status("ejal", g), title="e-Jal recommended works", count=len((Recommendation.objects.filter(gp_code=g).first() or Recommendation()).works), needs="NREGA codes, API key") for g in gps],
            *[dict(sync.status("egramswaraj", g), title="eGramSwaraj assets", count=ExternalAsset.objects.filter(gp_code=g, source="egramswaraj").count(), needs="LGD codes") for g in gps],
            *[dict(sync.status("nris", g), title="NRIS rural assets", count=ExternalAsset.objects.filter(gp_code=g, source="nris").count(), needs="LGD codes, NRIS login") for g in gps],
            *[dict(sync.status("jalshakti", g), title="Jal Shakti water sources", count=WaterSource.objects.filter(gp_code=g).count(), needs="LGD codes, token") for g in gps],
        ],
        "templates": [{"template_id": t.template_id, "name": t.name, "total": t.total, "persondays": t.persondays,
                       "unit_value": t.unit_value, "unit": t.unit, "sno": t.sno, "catalogue_id": t.catalogue_id,
                       "catalogue_name": cat.get(t.catalogue_id, {}).get("name", ""), "match": t.match} for t in tpl],
        "codes": {"gp_total": codes_total, "gp_with_lgd": codes_lgd, "gp_loaded": codes_loaded},
        "map_cache": maps.cache_stats(),
        "boundaries": {k: Boundary.objects.filter(kind=k).count() for k, _ in Boundary.KINDS},
        "nris_works": [_nris_row(n) for n in NrisWork.objects.order_by("-updated_at")[:200]],
        "nris_mode": clients.mode("nris"),
        "runs": [{"source": r.source, "scope": r.scope, "mode": r.mode, "started_at": r.started_at.isoformat(),
                  "ok": r.ok, "records": r.records, "message": r.message} for r in runs],
    }


@router.post("/sources/{source}/refresh")
def source_refresh(request, source: str, scope: Optional[str] = None):
    admin(request)
    if source not in sync.JOBS or source == "nris_ids":
        raise HttpError(404, "Unknown data source.")
    scope = scope or (masters.STATE["code"] if source in ("estimates", "works") else "")
    if source not in ("estimates", "works"):
        if not masters.panchayat(scope):
            raise HttpError(400, "Choose a Gram Panchayat.")
        if source == "ejal":
            Recommendation.objects.update_or_create(gp_code=scope, defaults={"status": Recommendation.QUEUED, "step": 0, "label": "Queued", "error": "", "requested_at": timezone.now()})
    return {"started": sync.start(source, scope)}


class MatchIn(Schema):
    catalogue_id: Optional[int] = None


@router.put("/estimates/{template_id}/match")
def estimate_match(request, template_id: int, body: MatchIn):
    """Fix the permissible work an estimate template belongs to. A manual match survives later refreshes."""
    admin(request)
    t = EstimateTemplate.objects.filter(state_code=masters.STATE["code"], template_id=template_id).first()
    if not t:
        raise HttpError(404, "Unknown template.")
    if body.catalogue_id is not None and body.catalogue_id not in masters.catalogue_by_id():
        raise HttpError(400, "Unknown permissible work.")
    if body.catalogue_id is not None:
        other = (EstimateTemplate.objects.filter(state_code=t.state_code, catalogue_id=body.catalogue_id, active=True)
                 .exclude(pk=t.pk).first())
        if other:
            raise HttpError(400, f"Template {other.template_id} is already linked to this work. Set it to Not linked first.")
    # "manual" also for Not linked, so the S No. link does not come back at the next refresh
    t.catalogue_id, t.match = body.catalogue_id, "manual"
    t.save(update_fields=["catalogue_id", "match"])
    return {"ok": True}


@router.get("/buffers")
def buffer_list(request):
    """Buffer distance (m) per permissible work for the duplicate check; default 100 m, GIZ flow 9.4.3 (data/buffers.json)."""
    import json
    try:
        cfg = json.loads((settings.DATA_DIR / "buffers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    try:
        default = float(cfg.get("default_m") or 100)
    except (TypeError, ValueError):
        default = 100.0
    by_work = {}
    for k, v in (cfg.get("by_work") or {}).items():
        try:
            by_work[str(int(k))] = float(v)
        except (TypeError, ValueError):
            continue
    return {"default_m": default, "by_work": by_work}


THEME_WORDS = [("water", ("water", "pond", "well", "tank", "check dam", "canal", "irrigat", "drain", "recharge", "trench", "bund", "talab", "dabri")),
               ("live", ("livelihood", "shed", "goat", "cattle", "poultry", "fish", "horticult", "plantation", "nursery", "compost", "vermi", "house", "pmay", "awas")),
               ("dis", ("cyclone", "flood", "shelter", "disaster", "embank"))]


def asset_theme(category, *text):
    """Theme of an existing asset: from the category the API gives when it names one, else from the words."""
    c = str(category or "").lower()
    for k, words in (("water", ("water",)), ("live", ("livelihood",)), ("dis", ("disaster", "weather", "cyclone", "flood")),
                     ("infra", ("infrastructure", "road", "building", "sanitation", "waste", "bridge"))):
        if any(w in c for w in words):
            return k
    t = " ".join(str(x or "") for x in (category,) + text).lower()
    return next((k for k, words in THEME_WORDS if any(w in t for w in words)), "infra")


def _scheme_code(a):
    """NREGA work code of an NRIS asset (SchemeAssetId), used to merge it with the MoRD CSV row of the same work."""
    raw = a.raw[0] if isinstance(a.raw, list) and a.raw else a.raw if isinstance(a.raw, dict) else {}
    return str(raw.get("SchemeAssetId") or a.activity_cd or "")


def place_assets(gp):
    """Existing assets of a GP as the screens use them: NRIS (all schemes, MGNREGA included), eGramSwaraj,
    completed MGNREGA assets MoRD sent as CSV, and assets the Panchayat added by hand. Only saved data, never sample data.
    A CSV row and an NRIS asset with the same NREGA work code are one asset: the NRIS entry is kept (it has the photo)
    and takes the permissible work name and geotag stage from the CSV, which the duplicate check matches on."""
    from workflow.models import LocalAsset
    out = []
    csv_rows = {a.asset_cd: a for a in ExternalAsset.objects.filter(gp_code=gp, source="mord_csv").exclude(lat=None)}
    used = set()
    for a in ExternalAsset.objects.filter(gp_code=gp, source__in=("nris", "egramswaraj")).exclude(lat=None):
        nris = a.source == "nris"
        c = csv_rows.get(_scheme_code(a)) if nris else None
        if c:
            used.add(c.asset_cd)
        out.append({"src": a.source, "code": ("NRIS " if nris else "eGramSwaraj ") + a.asset_cd, "id": a.asset_cd,
                    "scheme": a.activity_name if nris else "Panchayat works (eGramSwaraj)",
                    "category": a.category, "type": c.sub_category if c else a.sub_category,
                    "work": c.sub_category if c else (a.sub_category or a.category), "photo": bool(_nris_photo(a)) if nris else True,
                    "local": _ascii(a.name) if nris else _ascii(a.activity_name), "theme": asset_theme(a.category, a.sub_category, a.name, a.activity_name),
                    "lat": a.lat, "lng": a.lng, "shape": a.shape, "coords": sync.clean_line(a.coords) if a.shape == "line" else None, "dup": a.duplicate_of,
                    **({"work_code": c.asset_cd, "stage": c.activity_status} if c else {})})
    for code, a in csv_rows.items():
        if code in used:
            continue
        r = a.raw if isinstance(a.raw, dict) else {}
        out.append({"src": "mord_csv", "code": code, "id": code, "work_code": code, "scheme": a.activity_name or "MGNREGA",
                    "category": a.category, "type": r.get("Sub Theme") or a.sub_category, "work": a.sub_category, "photo": False,
                    "local": _ascii(a.name) or _ascii(r.get("Work Name")), "theme": asset_theme(a.category, a.sub_category),
                    "stage": a.activity_status, "lat": a.lat, "lng": a.lng, "shape": "point", "coords": None, "dup": "",
                    "geotags": len(r.get("geotags") or []) or 1, "spread_m": r.get("spread_m") or 0})
    for a in LocalAsset.objects.filter(gp_code=gp):
        out.append({"src": "local", "code": f"Local {a.id}", "id": str(a.id), "scheme": a.scheme, "category": "Added by Panchayat", "type": a.work,
                    "work": a.work, "local": a.local_name, "theme": asset_theme(a.work), "lat": a.lat, "lng": a.lng, "functional": a.functional})
    return out


@router.get("/works/{state}")
def works(request, state: str):
    """The state's values for the permissible works (range, rate, limit, unit, shape) by catalogue id, from the
    NREGA Permissible Works API. Empty until the API has answered; the screens then use the national list."""
    if not re.fullmatch(r"\d{2}", state):
        raise HttpError(404, "Unknown state.")
    if clients.mode("works") == "live":
        sync.ensure_fresh("works", state)
    return {"state": state, "works": sync.state_catalogue(state), "status": sync.status("works", state)}


@router.get("/place/{gp}")
def place_info(request, gp: str):
    """Everything a planning page needs about one Panchayat: names, boundary (if loaded) and existing assets."""
    gp_access(request, gp)
    for s in ("egramswaraj", "nris", "jalshakti"):
        sync.ensure_fresh(s, gp)
    b = Boundary.objects.filter(kind="gp", code=gp).first()
    ring = []
    if b:
        polys = [b.geometry["coordinates"]] if b.geometry.get("type") == "Polygon" else b.geometry.get("coordinates") or []
        ring = [[p[1], p[0]] for p in (polys[0][0] if polys else [])]
    loc = masters.location("gp", gp) or {}
    return {"code": gp, "name": (loc.get("gp") or {}).get("name", gp), "block": loc.get("block", {}).get("name", ""),
            "district": loc.get("district", {}).get("name", ""), "state": loc.get("state", {}).get("name", ""),
            "boundary": ring, "assets": place_assets(gp),
            "status": {s: sync.status(s, gp) for s in ("egramswaraj", "nris", "jalshakti")}}


class TempIdIn(Schema):
    level: str
    unit: str
    fy: str
    work_id: str
    village_lgd: Optional[str] = None


@router.get("/villages/{gp}")
def village_list(request, gp: str):
    """Villages of a Gram Panchayat (NRIS needs the village of a work for its temporary ID)."""
    gp_access(request, gp)
    rows = LocationCode.objects.filter(level="village", nrega_code__startswith=gp).order_by("name")
    return {"items": [{"code": r.nrega_code, "lgd": r.lgd_code, "name": masters.nice(r.name)} for r in rows if r.lgd_code]}


@router.post("/nris/temp-id")
def nris_temp_id(request, body: TempIdIn):
    """Step 4 "Get ID" (as in the client's wireframe): check the plotted work with NRIS and, when no registered
    asset is too close, ask NRIS for its temporary work ID. The answer is saved on the work's NrisWork row."""
    from workflow.api import can_write
    from workflow.models import Plan
    require(body.level in ("gp", "block", "district") and can_write(prof(request), body.level, body.unit), "Only the planner of this plan can ask for an ID.")
    plan = Plan.objects.filter(level=body.level, unit_code=body.unit, fy=body.fy).first()
    w = next((x for x in (plan.works if plan else []) if x.get("id") == body.work_id), None)
    if not w:
        raise HttpError(404, "Save the plan with this work first.")
    pt = sync._first_point(w)
    if pt is None:
        raise HttpError(409, "Plot the work on the map first.")
    gp = str(w.get("gp") or body.unit) if body.level != "gp" else body.unit
    cat = masters.catalogue_by_id()
    row, _ = NrisWork.objects.get_or_create(level=body.level, unit_code=body.unit, fy=body.fy, work_id=body.work_id, defaults=dict(
        gp_code=gp, work_name=str(cat.get(w.get("cid"), {}).get("name") or w.get("name") or "")[:300],
        scheme_work_id=f"VGPP-{body.level.upper()}-{body.unit}-{body.fy}-{body.work_id}"[:80]))
    if row.temp_id:
        return _nris_row(row)
    chain = codes.nrega_chain(gp)
    lgd = {lv: codes.lgd(lv, chain[lv]) for lv in ("state", "district", "block", "gp")}
    row.mode = clients.mode("nris")
    try:
        if row.mode == "live" and not all(lgd.values()):
            raise clients.ApiError(f"LGD codes are not loaded for {gp}.")
        f = clients.nris_feasibility(lgd["gp"] or "0", pt[0], pt[1])
        row.feasible, row.nearby_asset = f["feasible"], f["asset"] or {}
        if not f["feasible"]:
            a = f["asset"] or {}
            row.status = NrisWork.DUPLICATE
            row.error = f"NRIS found a registered asset {a.get('public_asset_id', '')} ({a.get('asset_type', '')}) {a.get('distance_meters', '')} m away. No ID was created."
        else:
            est = w.get("est") if isinstance(w.get("est"), dict) else {}
            row.temp_id = clients.nris_temp_id({
                "state_lgd_code": lgd["state"], "district_lgd_code": lgd["district"], "block_lgd_code": lgd["block"], "gp_lgd_code": lgd["gp"],
                "village_lgd_code": int(body.village_lgd) if (body.village_lgd or "").isdigit() else None, "work_id": str(row.pk), "work_name": row.work_name, "scheme_name": clients.config()["nris_scheme"],
                "scheme_work_id": row.scheme_work_id, "work_type": clients.config()["nris_work_type"], "asset_id": None, "estimate_cost": est.get("total")})
            row.temp_at, row.status, row.error = timezone.now(), NrisWork.TEMP, ""
    except clients.ApiError as e:
        row.status, row.error = NrisWork.FAILED, str(e)[:1000]
    row.save()
    return _nris_row(row)
