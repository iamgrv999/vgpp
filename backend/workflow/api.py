"""Planning, Gram Sabha / Block Panchayat resolution approval and block workflows.

Every route checks the session and the user's assigned area on the server. Rules follow
"VGPP - Gram Sabha Approval Process Workflow" v0.1 and "VGPP Phase 3 SRS" v1.1.
"""
import hashlib
import logging
import re
import time
import uuid
from pathlib import Path
from typing import List, Optional

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.db import transaction
from django.http import FileResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from ninja import File, Router, Schema
from ninja.errors import HttpError
from ninja.files import UploadedFile
from ninja.security import django_auth

from integrations import estimates

from . import documents, masters
from .models import LocalAsset, Plan, Resolution, ResolutionEvent, Review
from .verify import MSG, VerificationError, looks_like_pdf, verify

log = logging.getLogger(__name__)
router = Router(auth=django_auth)

FY_RE = re.compile(r"^\d{4}-\d{2}$")
MAX_WORKS = 500


# ---------------------------------------------------------------- helpers

def prof(request):
    p = getattr(request.user, "profile", None)
    if p is None:
        raise HttpError(403, "This account has no planning role.")
    return p


def check_fy(fy):
    if not FY_RE.match(fy) or int(fy[5:]) != (int(fy[:4]) + 1) % 100:
        raise HttpError(400, "Financial year must look like 2027-28.")


def fy_display(fy):
    return fy.replace("-", "–")  # YYYY–YY


def can_write(p, level, unit):
    return (level == "gp" and p.role == "gp" and p.gp_code == unit) or \
           (level == "block" and p.role == "block" and len(unit) == 10 and unit.startswith(p.block_code)) or \
           (level == "district" and p.role == "district" and len(unit) == 10 and unit.startswith(p.district_code))


def can_read(p, level, unit):
    if can_write(p, level, unit):
        return True
    if p.role in ("ministry", "mord"):  # view only, all India (GIZ process flow 8.5)
        return True
    if p.role == "state":  # view only, own state
        return bool(p.state_code) and unit.startswith(p.state_code)
    if level == "block" and p.role == "block":  # own block: all its Block plans (unit = block code lists them)
        return unit[:7] == p.block_code
    if level == "gp" and p.role == "block":
        gp = masters.panchayat(unit)
        return bool(gp) and unit.startswith(p.block_code)
    if level == "district":
        return p.role == "mord" or (p.role == "district" and unit[:4] == p.district_code)  # district code lists them all
    if p.role == "district":
        return unit.startswith(p.district_code)
    return p.role == "mord"


def require(ok, msg="You do not have access to this plan."):
    if not ok:
        raise HttpError(403, msg)


def unit_name(level, unit):
    loc = masters.location(level, unit)
    if not loc:
        return unit
    return loc["gp"]["name"] if loc.get("gp") else loc["district"]["name"] if level == "district" else loc["block"]["name"]


def active_resolution(plan):
    return plan.resolutions.filter(deleted_at__isnull=True).order_by("-id").first()


def lock_of(plan):
    res = active_resolution(plan) if plan else None
    if res and res.status != Resolution.DRAFT:
        verb = "submitted" if res.status == Resolution.SUBMITTED else "approved"
        tail = "" if res.status == Resolution.SUBMITTED else " Delete the resolution in the approval process (before submission) to make changes."
        return {"locked": True, "res_id": res.res_id, "status": res.status,
                "message": f"The Annual Action Plan is locked because resolution {res.res_id} is {verb}.{tail}"}
    return {"locked": False}


def event(res, action, user, **detail):
    ResolutionEvent.objects.create(resolution=res, action=action, user=user if user and user.is_authenticated else None, detail=detail)


def get_res(request, res_id, write=False, for_update=False):
    qs = Resolution.objects.select_related("plan")
    if for_update:
        qs = qs.select_for_update()
    res = qs.filter(pk=res_id, deleted_at__isnull=True).first()
    if not res:
        raise HttpError(404, "Resolution not found. It may have been deleted.")
    p = prof(request)
    require(can_write(p, res.level, res.unit_code) if write else can_read(p, res.level, res.unit_code),
            "You do not have access to this resolution.")
    return res


def res_summary(res):
    return {
        "id": res.pk, "res_id": res.res_id, "level": res.level, "unit_code": res.unit_code,
        "unit_name": unit_name(res.level, res.unit_code), "fy": res.fy, "fy_display": fy_display(res.fy),
        "status": res.status, "code": res.code, "page_count": res.page_count,
        "approved_at": documents.ist_display(res.approved_at),
        "doc": {"name": res.doc_name, "size": res.doc_size, "pages": res.doc_pages,
                "uploaded_at": documents.ist_display(res.doc_uploaded_at)} if res.doc_path else None,
        "submitted_at": documents.ist_display(res.submitted_at),
        "submitted_by": (res.submitted_by.profile.display_name if res.submitted_by and hasattr(res.submitted_by, "profile") else None),
        "approved_by": (res.approved_by.profile.display_name if res.approved_by and hasattr(res.approved_by, "profile") else None),
        "reviews": _review_brief(res),
    }


def _review_brief(res):
    """Block and District review of a submitted resolution, in one line each (who, when, outcome, works waiting)."""
    if res.status != Resolution.SUBMITTED:
        return None
    from .flow import works_with_status
    out = {}
    for rv in res.reviews.all():
        who = rv.finished_by.profile.display_name if rv.finished_by and hasattr(rv.finished_by, "profile") else None
        out[rv.level] = {"final": rv.final, "finished_at": documents.ist_display(rv.finished_at), "by": who}
    counts = {}
    for w in works_with_status(res):
        counts[w["status"]["state"]] = counts.get(w["status"]["state"], 0) + 1
    out["counts"] = counts
    return out


def res_detail(res):
    out = res_summary(res)
    if res.status == Resolution.DRAFT:
        out["document"] = documents.build(res.plan, res)  # always the current Annual Action Plan
        out["qr"] = []
    else:
        out["document"] = res.snapshot  # the frozen approved snapshot
        out["qr"] = [documents.qr_svg_data_uri(pl) for pl in res.qr_payloads]
    return out


def delete_file(path):
    if path:
        try:
            (Path(settings.MEDIA_ROOT) / path).unlink(missing_ok=True)
        except OSError:
            log.exception("could not remove %s", path)


# ---------------------------------------------------------------- auth

class LoginIn(Schema):
    username: str
    password: str


def me_payload(request):
    p = prof(request)
    crumbs = masters.crumbs(p)
    if p.role in ("mord", "ministry", "sysadmin"):
        crumbs = ["All India"]
    sel = request.session.get("planning_gp")
    return {"username": request.user.username, "name": p.display_name, "role": p.role, "crumbs": crumbs,
            "state_code": p.state_code, "district_code": p.district_code, "block_code": p.block_code, "gp_code": p.gp_code,
            "planning_gp": {"code": sel, "name": unit_name("gp", sel)} if sel else None,
            "fy": "2027-28", "csrf": get_token(request)}


@router.post("/auth/login", auth=None, tags=["auth"])
def auth_login(request, body: LoginIn):
    from .admin_api import audit
    name = body.username.strip()
    user = authenticate(request, username=name, password=body.password)
    if not user or not hasattr(user, "profile"):
        audit(request, "login_failed", name[:150], actor="")
        raise HttpError(401, "Username or password is incorrect.")
    login(request, user)
    audit(request, "login", user.username, actor=user.username)
    return me_payload(request)


@router.post("/auth/logout", tags=["auth"])
def auth_logout(request):
    logout(request)
    return {"ok": True}


@router.get("/auth/me", tags=["auth"])
def auth_me(request):
    return me_payload(request)


# ---------------------------------------------------------------- block: select Panchayat (SP-01..SP-08)

class SelectIn(Schema):
    gp_code: str


@router.get("/block/panchayats", tags=["block"])
def block_panchayats(request):
    p = prof(request)
    require(p.role in ("block", "district"), "Only a Block or District planner can select a Panchayat.")
    if p.role == "district":
        items = masters.district_panchayats(p.district_code)
        return {"block": unit_name("district", p.district_code), "district": True, "count": len(items),
                "blocks": [{"code": b["code"], "name": b["name"]} for b in masters.blocks(p.district_code) if b],
                "items": [dict(i, status="Active" if i["active"] else "Not assigned") for i in items]}
    items = masters.panchayats(p.block_code)
    return {"block": unit_name("block", p.block_code), "count": len(items),
            "items": [dict(i, status="Active" if i["active"] else "Not assigned") for i in items]}


@router.post("/block/select-panchayat", tags=["block"])
def block_select(request, body: SelectIn):
    p = prof(request)
    require(p.role in ("block", "district"), "Only a Block or District planner can select a Panchayat.")
    gp = masters.panchayat(body.gp_code)
    if not gp or not gp["code"].startswith(p.block_code if p.role == "block" else p.district_code):
        raise HttpError(403, "This Panchayat is not in your area.")
    if not gp["active"]:
        raise HttpError(409, f"{gp['name']} is not yet assigned for planning (no map data).")
    request.session["planning_gp"] = gp["code"]
    return {"gp_code": gp["code"], "name": gp["name"], "fy": "2027-28"}


# ---------------------------------------------------------------- plans

class PlanIn(Schema):
    works: List[dict]
    annual_order: List[str]
    # updated_at of the saved copy this browser started from ("" = it has never seen a saved copy).
    # The portal always sends it, so a browser holding an old or sample copy cannot overwrite a newer saved plan.
    base: Optional[str] = None


def plan_payload(plan, level, unit, fy):
    res = active_resolution(plan) if plan else None
    return {"level": level, "unit_code": unit, "unit_name": unit_name(level, unit), "fy": fy,
            "works": plan.works if plan else [], "annual_order": plan.annual_order if plan else [],
            "updated_at": plan.updated_at.isoformat() if plan else None, "exists": bool(plan),
            "lock": lock_of(plan), "resolution": res_summary(res) if res else None}


def _geom_of(w):
    """(kind, [(lng, lat), ...]) of a planned work's location, or (None, []) when it is not plotted."""
    def pts(seq):
        return [(float(p[1]), float(p[0])) for p in seq or [] if isinstance(p, (list, tuple)) and len(p) >= 2]
    if w.get("line"):
        return "line", pts(w["line"])
    if w.get("area"):
        return "area", pts(w["area"])
    if w.get("lat") is not None and w.get("lng") is not None:
        return "point", [(float(w["lng"]), float(w["lat"]))]
    return None, []


def _plotted(w):
    try:
        return bool(_geom_of(w)[0])
    except (TypeError, ValueError):
        return False


def unplotted_annual(plan):
    """Names of annual works that have no location on the map."""
    by_id = {w.get("id"): w for w in plan.works or []}
    return [by_id[i].get("local") or by_id[i].get("name") for i in plan.annual_order or [] if i in by_id and not _plotted(by_id[i])]


def geometry_error(w, gp_code, old=None):
    """Why a work's location cannot be saved, or None. Only a new or changed location is checked."""
    from integrations import boundaries
    try:
        kind, pts = _geom_of(w)
    except (TypeError, ValueError):
        return f"The location of \"{w.get('name')}\" is not valid."
    if not kind or (old is not None and _geom_of(old) == (kind, pts)):
        return None
    name = w.get("local") or w.get("name")
    if kind == "line" and len(set(pts)) < 2:
        return f"The line of \"{name}\" needs at least two different points."
    if kind == "area" and (len(set(pts)) < 3 or boundaries.area_m2(pts) < 1):
        return f"The area of \"{name}\" is empty. Draw it again with at least three corners."
    if boundaries.gp_shape_within(gp_code, pts) is False:
        return f"Part of \"{name}\" is outside the Gram Panchayat boundary. Plot it inside the boundary."
    return None


@router.get("/plans/{level}/{unit}/{fy}", tags=["planning"])
def plan_get(request, level: str, unit: str, fy: str):
    check_fy(fy)
    require(level in ("gp", "block", "district") and can_read(prof(request), level, unit))
    plan = Plan.objects.filter(level=level, unit_code=unit, fy=fy).first()
    return plan_payload(plan, level, unit, fy)


@router.put("/plans/{level}/{unit}/{fy}", tags=["planning"])
def plan_put(request, level: str, unit: str, fy: str, body: PlanIn):
    check_fy(fy)
    p = prof(request)
    require(level in ("gp", "block", "district") and can_write(p, level, unit), "Only the owner of this plan can change it.")
    if len(body.works) > MAX_WORKS:
        raise HttpError(400, f"A plan can hold at most {MAX_WORKS} works.")
    ids = []
    for w in body.works:
        wid = w.get("id")
        if not isinstance(wid, str) or not (0 < len(wid) <= 40) or not isinstance(w.get("name"), str):
            raise HttpError(400, "Each work needs an id and a name.")
        if level in ("block", "district"):
            gp = masters.panchayat(str(w.get("gp") or ""))
            if not gp or not gp["code"].startswith(unit):
                raise HttpError(400, f"Each {level.title()} work must lie in a Panchayat of the {level}.")
            if w.get("tier") not in (None, "", "gp", "block", "district") or (level == "block" and w.get("tier") == "district"):
                raise HttpError(400, "A work's level must be the planner's own level or a level below it.")
        ids.append(wid)
    if len(set(ids)) != len(ids):
        raise HttpError(400, "Work ids must be unique.")
    if len(set(body.annual_order)) != len(body.annual_order) or not set(body.annual_order) <= set(ids):
        raise HttpError(400, "The Annual Action Plan may only list works of the perspective plan, once each.")
    with transaction.atomic():
        plan, created = Plan.objects.select_for_update().get_or_create(level=level, unit_code=unit, fy=fy)
        lock = lock_of(plan)
        if lock["locked"]:
            raise HttpError(409, lock["message"])
        if body.base is not None and not created and body.base != plan.updated_at.isoformat():
            raise HttpError(409, "This plan was changed in another browser or on another computer. "
                                 "The latest saved copy is being loaded. Please make your change again.")
        # Local name is mandatory. Works saved before this rule may still lack one: they are kept, but a new
        # work, or an edit that blanks an existing name, is refused. Approval checks every annual work.
        prev = {w.get("id"): w for w in (plan.works or [])}
        for w in body.works:  # a changed location must lie wholly inside its Panchayat (corners and edges)
            err = geometry_error(w, unit if level == "gp" else str(w.get("gp") or ""), prev.get(w.get("id")))
            if err:
                raise HttpError(400, err)
        # Only plotted works can be in the Annual Action Plan (Step 5), and a work in it cannot lose its location
        # (Step 4). Older plans may hold an unplotted annual work: it is kept until changed, and approval refuses it.
        prev_annual, by_id = set(plan.annual_order or []), {w.get("id"): w for w in body.works}
        for wid in body.annual_order:
            w, old = by_id[wid], prev.get(wid)
            if not _plotted(w) and (wid not in prev_annual or old is None or _plotted(old)):
                raise HttpError(400, f"Plot \"{w.get('local') or w.get('name')}\" on the map (Step 4) before it goes into the "
                                     "Annual Action Plan, or take it out of the annual plan first.")
        for w in body.works:
            if not str(w.get("local") or "").strip():
                old = prev.get(w.get("id"))
                if old is None or str(old.get("local") or "").strip():
                    raise HttpError(400, f"Enter the local name of \"{w.get('name')}\". It is required.")
        # Estimated cost and persondays from the DoRD model estimates, worked out on the server at every save.
        # The approved resolution keeps a frozen copy, so later rate changes never alter an approved plan.
        works = estimates.attach([dict(w) for w in body.works], unit[:2])
        plan.works, plan.annual_order, plan.updated_by = works, body.annual_order, request.user
        if not created:  # updated_at is the version the browser sends back as "base": it must change at every save
            while timezone.now() <= plan.updated_at:  # (Windows clocks can give two saves the same time)
                time.sleep(0.002)
        plan.save()
    return plan_payload(plan, level, unit, fy)


# ---------------------------------------------------------------- resolutions

class OpenIn(Schema):
    level: str
    unit: str
    fy: str


@router.post("/resolutions/open", tags=["approval"])
def resolution_open(request, body: OpenIn):
    """Entry from Step 5: create the Draft resolution, or reuse the existing one (no duplicates)."""
    check_fy(body.fy)
    require(body.level in ("gp", "block", "district") and can_write(prof(request), body.level, body.unit), "Only the owner of this plan can start its approval.")
    with transaction.atomic():
        plan = Plan.objects.select_for_update().filter(level=body.level, unit_code=body.unit, fy=body.fy).first()
        if not plan or not plan.annual_order:
            raise HttpError(400, "Add at least one work to the Annual Action Plan before starting the approval process.")
        res = active_resolution(plan)
        if res is None or res.status == Resolution.DRAFT:
            by_id = {w.get("id"): w for w in plan.works or []}
            missing = [by_id[i].get("name") for i in plan.annual_order if i in by_id and not str(by_id[i].get("local") or "").strip()]
            if missing:
                raise HttpError(400, f"Add a local name in Step 2 for: {', '.join(missing[:3])}"
                                     + (f" and {len(missing) - 3} more" if len(missing) > 3 else "") + ".")
            nomap = unplotted_annual(plan)
            if nomap:
                raise HttpError(400, f"Plot these annual works on the map in Step 4 first: {', '.join(nomap[:3])}"
                                     + (f" and {len(nomap) - 3} more" if len(nomap) > 3 else "") + ".")
        created = res is None
        if created:
            res = Resolution.objects.create(plan=plan, level=plan.level, unit_code=plan.unit_code, fy=plan.fy, created_by=request.user)
            event(res, "created", request.user)
    return {"created": created, "resolution": res_summary(res)}


@router.get("/resolutions", tags=["approval"])
def resolution_list(request, level: Optional[str] = None, unit: Optional[str] = None):
    p = prof(request)
    level = level or (p.role if p.role in ("block", "district") else "gp")
    unit = unit or (p.block_code if level == "block" else p.district_code if level == "district" else p.gp_code)
    require(can_read(p, level, unit))
    # Block and District resolutions are one per Panchayat: asking with the block or district code lists them all
    whole = level in ("block", "district") and len(unit) < 10
    which = {"unit_code__startswith": unit} if whole else {"unit_code": unit}
    rows = list(Resolution.objects.filter(level=level, deleted_at__isnull=True, **which))
    rows.sort(key=lambda r: (r.fy, r.pk), reverse=True)  # newest financial year first
    counts = {s: 0 for s, _ in Resolution.STATUSES}
    for r in rows:
        counts[r.status] += 1
    counts["All"] = len(rows)
    return {"level": level, "unit_code": unit, "unit_name": unit_name(level, unit),
            "can_write": (p.role == level and unit == (p.block_code if level == "block" else p.district_code)) if whole else can_write(p, level, unit),
            "counts": counts, "items": [res_summary(r) for r in rows]}


@router.get("/resolutions/{res_id}", tags=["approval"])
def resolution_get(request, res_id: int):
    return res_detail(get_res(request, res_id))


@router.post("/resolutions/{res_id}/approve", tags=["approval"])
def resolution_approve(request, res_id: int):
    with transaction.atomic():
        res = get_res(request, res_id, write=True, for_update=True)
        if res.status != Resolution.DRAFT:  # duplicate protection: no second approval or code
            return dict(res_detail(res), already=True)
        plan = Plan.objects.select_for_update().get(pk=res.plan_id)
        if not plan.annual_order:
            raise HttpError(400, "The Annual Action Plan has no works. Add works before approval.")
        nomap = unplotted_annual(plan)
        if nomap:
            raise HttpError(400, f"Plot these annual works on the map in Step 4 first: {', '.join(nomap[:3])}"
                                 + (f" and {len(nomap) - 3} more" if len(nomap) > 3 else "") + ".")
        loc = masters.location(plan.level, plan.unit_code)
        now = timezone.now()
        stamp = documents.utc_stamp(now)
        doc = documents.build(plan, res, approved=True)
        code = documents.resolution_code(loc, stamp, doc["work_count"])
        if Resolution.objects.filter(code=code).exists():
            raise HttpError(409, "Resolution could not be approved. Please try again.")
        n = len(doc["pages"])
        doc.update(code=code, approved_at=documents.ist_display(now), approved_ts_utc=stamp)
        res.status, res.approved_at, res.approved_ts, res.approved_by = Resolution.APPROVED, now, stamp, request.user
        res.code, res.snapshot, res.page_count = code, doc, n
        res.qr_payloads = [documents.qr_payload(code, i, n) for i in range(1, n + 1)]
        res.save()
        event(res, "approved", request.user, code=code, pages=n, works=doc["work_count"], ts=stamp)
        transaction.on_commit(lambda: _nris_queue(res))  # NRIS duplicate check and temporary work IDs
    return res_detail(res)


@router.post("/resolutions/{res_id}/print-closed", tags=["approval"])
def resolution_print_closed(request, res_id: int):
    """The print dialogue was opened and closed (Print or Cancel). Not treated as proof of printing."""
    with transaction.atomic():
        res = get_res(request, res_id, write=True, for_update=True)
        if res.status == Resolution.DRAFT:
            raise HttpError(409, "Approve the resolution before printing.")
        if res.status == Resolution.APPROVED:
            res.status = Resolution.PENDING
            res.save(update_fields=["status"])
        event(res, "print_dialog_closed", request.user, status=res.status)
    return res_summary(res)


@router.post("/resolutions/{res_id}/document", tags=["approval"])
def resolution_upload(request, res_id: int, file: UploadedFile = File(...)):
    res = get_res(request, res_id, write=True)
    if res.status == Resolution.SUBMITTED:
        raise HttpError(409, "This resolution is submitted. Its document cannot be replaced.")
    if res.status not in (Resolution.PENDING, Resolution.READY):
        raise HttpError(409, "Print the approved resolution before uploading the signed copy.")
    if len(request.FILES.getlist("file")) != 1:
        raise HttpError(400, MSG["multiple"])
    if file.size > settings.VGPP_MAX_UPLOAD_BYTES:
        raise HttpError(413, MSG["size"])
    data = file.read()
    if len(data) > settings.VGPP_MAX_UPLOAD_BYTES:
        raise HttpError(413, MSG["size"])
    if not looks_like_pdf(data):
        event(res, "upload_rejected", request.user, reason="type", name=file.name)
        raise HttpError(415, MSG["type"])
    try:
        pages = verify(data, res.code, res.page_count)
    except VerificationError as e:
        event(res, "upload_rejected", request.user, reason=e.key, detail=e.detail, name=file.name)
        raise HttpError(422, str(e))
    except Exception:
        log.exception("verification failed for %s", res.res_id)
        raise HttpError(500, MSG["service"])

    rel = f"resolutions/{res.res_id}/{uuid.uuid4().hex}.pdf"
    target = Path(settings.MEDIA_ROOT) / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    with transaction.atomic():
        res = get_res(request, res_id, write=True, for_update=True)
        if res.status not in (Resolution.PENDING, Resolution.READY):  # changed while verifying
            delete_file(rel)
            raise HttpError(409, MSG["service"])
        old = res.doc_path
        res.doc_path, res.doc_name, res.doc_size, res.doc_pages = rel, Path(file.name or "resolution.pdf").name[:255], len(data), pages
        res.doc_sha256, res.doc_uploaded_at, res.status = hashlib.sha256(data).hexdigest(), timezone.now(), Resolution.READY
        res.save()
        event(res, "document_accepted", request.user, name=res.doc_name, size=len(data), pages=pages, sha256=res.doc_sha256, replaced=bool(old))
    if old:
        delete_file(old)
    return res_summary(res)


@router.get("/resolutions/{res_id}/document", tags=["approval"])
def resolution_document(request, res_id: int):
    res = get_res(request, res_id)
    if not res.doc_path:
        raise HttpError(404, "No signed document has been accepted for this resolution.")
    path = Path(settings.MEDIA_ROOT) / res.doc_path
    if not path.exists():
        raise HttpError(404, "The signed document file is missing.")
    resp = FileResponse(path.open("rb"), content_type="application/pdf", filename=res.doc_name or f"{res.res_id}.pdf")
    resp["Content-Disposition"] = f'inline; filename="{res.res_id}-signed.pdf"'
    resp["Cache-Control"] = "private, no-store"
    return resp


@router.delete("/resolutions/{res_id}/document", tags=["approval"])
def resolution_remove_document(request, res_id: int):
    with transaction.atomic():
        res = get_res(request, res_id, write=True, for_update=True)
        if res.status == Resolution.SUBMITTED:
            raise HttpError(409, "This resolution is submitted. Its document cannot be removed.")
        if res.status != Resolution.READY or not res.doc_path:
            raise HttpError(409, "There is no accepted document to remove.")
        old = res.doc_path
        res.doc_path = res.doc_name = res.doc_sha256 = ""
        res.doc_size = res.doc_pages = res.doc_uploaded_at = None
        res.status = Resolution.PENDING
        res.save()
        event(res, "document_removed", request.user)
    delete_file(old)
    return res_summary(res)


@router.post("/resolutions/{res_id}/submit", tags=["approval"])
def resolution_submit(request, res_id: int):
    with transaction.atomic():
        res = get_res(request, res_id, write=True, for_update=True)
        if res.status == Resolution.SUBMITTED:
            return dict(res_summary(res), already=True)
        if res.status != Resolution.READY or not res.doc_path:
            raise HttpError(409, "Upload and verify the signed resolution before submission.")
        res.status, res.submitted_at, res.submitted_by = Resolution.SUBMITTED, timezone.now(), request.user
        res.save()
        event(res, "submitted", request.user, sha256=res.doc_sha256)
        if res.level == "gp":
            from .flow import notify
            notify("block", res.unit_code, "review_waiting", f"{unit_name('gp', res.unit_code)} submitted its Gram Sabha resolution",
                   f"Resolution {res.res_id}, FY {fy_display(res.fy)}: {len((res.snapshot or {}).get('annex_a', []))} annual works to review.",
                   f"block-review.html?gp={res.unit_code}", res)
        elif res.level == "block":
            from .flow import notify
            gp_name = unit_name("block", res.unit_code)
            notify("district", res.unit_code, "review_waiting", f"Block submitted its resolution for {gp_name}",
                   f"Resolution {res.res_id}, FY {fy_display(res.fy)}: {len((res.snapshot or {}).get('annex_a', []))} annual works to review.",
                   f"block-review.html?level=district&gp={res.unit_code}&src=block", res)
    return res_summary(res)


@router.delete("/resolutions/{res_id}", tags=["approval"])
def resolution_delete(request, res_id: int):
    with transaction.atomic():
        res = get_res(request, res_id, write=True, for_update=True)
        if res.status == Resolution.SUBMITTED:
            raise HttpError(409, "A submitted resolution cannot be deleted.")
        if res.status == Resolution.DRAFT:
            raise HttpError(409, "A draft resolution has not been approved; there is nothing to delete.")
        old = res.doc_path
        # The code stays on the deleted row, so it is never reused and documents carrying it are rejected.
        res.deleted_at, res.deleted_by = timezone.now(), request.user
        res.doc_path = ""
        res.save()
        event(res, "deleted", request.user, code=res.code)
    delete_file(old)
    return {"deleted": True, "res_id": res.res_id, "level": res.level, "unit_code": res.unit_code, "fy": res.fy}


# ---------------------------------------------------------------- block and district review: see flow.py

def _nris_queue(res, approved_nos=None):
    """Start the NRIS ID requests. A failure here never blocks the approval; it is shown on the Data sources page."""
    from integrations import sync
    try:
        sync.queue_work_ids(res, approved_nos)
    except Exception:  # noqa: BLE001
        log.exception("NRIS work IDs could not be queued for resolution %s", res.pk)


# ---------------------------------------------------------------- assets added by hand (Step 1)

class LocalAssetIn(Schema):
    cid: Optional[int] = None
    work: str
    local_name: str = ""  # optional for an existing asset (GIZ process flow); required for planned works
    scheme: str
    functional: bool = True
    lat: float
    lng: float


def local_asset_out(a):
    return {"id": a.id, "cid": a.cid, "work": a.work, "local_name": a.local_name, "scheme": a.scheme,
            "functional": a.functional, "lat": a.lat, "lng": a.lng, "created_at": a.created_at.isoformat()}


@router.get("/assets-local/{gp}", tags=["planning"])
def local_asset_list(request, gp: str):
    require(can_read(prof(request), "gp", gp))
    return {"items": [local_asset_out(a) for a in LocalAsset.objects.filter(gp_code=gp).order_by("id")]}


@router.post("/assets-local/{gp}", tags=["planning"])
def local_asset_add(request, gp: str, body: LocalAssetIn):
    from integrations import boundaries
    require(can_write(prof(request), "gp", gp), "Only the Panchayat planner can add assets of this Panchayat.")
    work, local, scheme = body.work.strip()[:400], body.local_name.strip()[:255], body.scheme.strip()[:80]
    if not work or not scheme:
        raise HttpError(400, "Work and scheme are required.")
    if not (-90 <= body.lat <= 90 and -180 <= body.lng <= 180):
        raise HttpError(400, "Enter a valid latitude and longitude.")
    if boundaries.gp_contains(gp, body.lng, body.lat) is False:
        raise HttpError(400, "The location is outside the Gram Panchayat boundary.")
    a = LocalAsset.objects.create(gp_code=gp, cid=body.cid, work=work, local_name=local, scheme=scheme,
                                  functional=body.functional, lat=body.lat, lng=body.lng, created_by=request.user)
    return local_asset_out(a)


@router.delete("/assets-local/{gp}/{asset_id}", tags=["planning"])
def local_asset_delete(request, gp: str, asset_id: int):
    require(can_write(prof(request), "gp", gp), "Only the Panchayat planner can remove assets of this Panchayat.")
    LocalAsset.objects.filter(gp_code=gp, id=asset_id).delete()
    return {"ok": True}


@router.get("/plans/{level}/{unit}/{fy}/certificate", tags=["planning"])
def plan_certificate(request, level: str, unit: str, fy: str):
    """Step 5 Certificate View: the draft resolution built from the current Annual Action Plan (no QR code)."""
    from types import SimpleNamespace
    check_fy(fy)
    require(level in ("gp", "block", "district") and can_read(prof(request), level, unit))
    plan = Plan.objects.filter(level=level, unit_code=unit, fy=fy).first()
    if not plan or not plan.annual_order:
        raise HttpError(404, "Add works to the Annual Action Plan to see the certificate.")
    res = active_resolution(plan)
    if res and res.status != Resolution.DRAFT and res.snapshot:
        return {"document": res.snapshot, "draft": False}
    return {"document": documents.build(plan, res or SimpleNamespace(res_id="Draft")), "draft": True}


from . import flow  # noqa: E402,F401  (registers the review, correction, dashboard and notification routes)
from . import admin_api  # noqa: E402,F401  (registers the System Admin and overview routes)
from . import a0map  # noqa: E402,F401  (A0 map sheets)
