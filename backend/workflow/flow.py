"""Phase 3 (Nov 2026): review, return and correction of annual works after submission, per-work status,
dashboards with live data, and in-app notifications.

Flow of one annual work of a submitted Gram Sabha resolution:
    Pending at Block -> Block accepts (-> Pending at District -> District approves / returns)
                     -> Block returns  (-> GP corrects and resends, or proposes to drop it -> Pending at Block again)
Reviewers Accept or Return only (GIZ process flow, 26 Nov 2026). A work leaves the plan only through a drop proposal
of its planner that the reviewers accept. "rej" decisions saved before 27 Nov 2026 are still shown as rejected.
A District return goes back to the planner of the work (the GP for a GP work); after the correction it goes back
to the District. The frozen snapshot and the signed PDF never change: corrections are kept beside them
(Resolution.corrections) with a revision history (WorkRevision).
"""
import copy
from datetime import timedelta
from typing import List, Optional

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from ninja import Schema
from ninja.errors import HttpError

from . import documents, masters
from .api import (_nris_queue, active_resolution, can_read, can_write, check_fy, event, fy_display, geometry_error,
                  prof, require, res_summary, router, unit_name)
from .models import Notification, Plan, Resolution, Review, WorkRevision

LEVEL_NAME = {"gp": "Gram Panchayat", "block": "Block", "district": "District"}
NEAR_M = 100  # a comparable work within this distance is flagged for the reviewer (inspection, not rejection)


# ---------------------------------------------------------------- notifications

def users_for(level, unit):
    """Accounts that act for a planning unit: the GP planners of a Panchayat, the block approvers of its
    block, or the district authorities of its district."""
    User = get_user_model()
    qs = User.objects.filter(profile__role=level, is_active=True)
    if level == "gp":
        return qs.filter(profile__gp_code=unit)
    if level == "block":
        return qs.filter(profile__block_code=unit[:7])
    return qs.filter(profile__district_code=unit[:4])


def notify(level, unit, kind, title, message="", link="", res=None):
    for u in users_for(level, unit):
        Notification.objects.create(user=u, kind=kind, title=title[:200], message=message[:500], link=link[:200], resolution=res)


@router.get("/notifications", tags=["notifications"])
def notification_list(request, limit: int = 20):
    qs = Notification.objects.filter(user=request.user).order_by("-created_at")
    unread = qs.filter(read_at__isnull=True)
    by_kind = {}
    for k in unread.values_list("kind", flat=True):
        by_kind[k] = by_kind.get(k, 0) + 1
    return {"unread": unread.count(), "by_kind": by_kind,
            "items": [{"id": n.id, "kind": n.kind, "title": n.title, "message": n.message, "link": n.link,
                       "at": documents.ist_display(n.created_at), "read": n.read_at is not None} for n in qs[:max(1, min(limit, 100))]]}


@router.post("/notifications/{nid}/read", tags=["notifications"])
def notification_read(request, nid: int):
    Notification.objects.filter(user=request.user, id=nid, read_at__isnull=True).update(read_at=timezone.now())
    return {"ok": True}


class ReadKindIn(Schema):
    kinds: List[str] = []


@router.post("/notifications/read-all", tags=["notifications"])
def notification_read_all(request, body: ReadKindIn):
    qs = Notification.objects.filter(user=request.user, read_at__isnull=True)
    if body.kinds:
        qs = qs.filter(kind__in=body.kinds)
    return {"marked": qs.update(read_at=timezone.now())}


# ---------------------------------------------------------------- works of a resolution, with corrections

def annual_rows(res):
    """Annexure A of the frozen snapshot, numbered A1.., with any correction applied on top."""
    rows = []
    for i, r in enumerate((res.snapshot or {}).get("annex_a", []), 1):
        no = f"A{i}"
        row = dict(r, no=no)
        c = (res.corrections or {}).get(no)
        if c:
            row.update({k: c[k] for k in ("local", "qty", "qty_n", "geom") if k in c})
            row["revision"] = c.get("rev")
            row["corrected_at"] = c.get("at")
            if c.get("drop"):  # the Panchayat proposes to drop this work (GIZ flow 8.1, Phase IV case 3)
                row["drop"], row["drop_reason"] = True, c.get("drop_reason", "")
        rows.append(row)
    return rows


def _dec(rv, no):
    """A finished (sent) decision of a review for one work, or None."""
    d = (rv.decisions or {}).get(no) if rv else None
    return d if d and d.get("fin") else None


def work_status(res, row, blk, dst):
    """Where one annual work stands: label, the level it waits at, and the state key used by the screens.
    A work the Panchayat proposed to drop goes through the same reviews; once the District accepts, it is dropped."""
    c = (res.corrections or {}).get(row["no"]) or {}
    s = _work_status(res, row, blk, dst)
    if c.get("drop") and not c.get("draft"):
        if s["state"] == "approved":
            return {"state": "dropped", "label": "Dropped (District agreed)", "pending": None, "reason": c.get("drop_reason")}
        if s["state"] in ("pending_block", "pending_district"):
            return dict(s, label="Drop proposed, pending at " + ("Block" if s["state"] == "pending_block" else "District"))
    if c.get("drop") and s["state"] == "correcting":
        return dict(s, label="Drop proposed, not sent")
    return s


def _work_status(res, row, blk, dst):
    no, c = row["no"], (res.corrections or {}).get(row["no"]) or {}
    if res.level == "block":
        return _block_res_status(res, no, c, dst)
    if res.status != Resolution.SUBMITTED:
        return {"state": "gs", "label": f"Gram Sabha approval: {res.status}", "pending": "gp"}
    b = _dec(blk, no)
    if c.get("draft"):
        return {"state": "correcting", "label": "Returned, being corrected", "pending": "gp", "reason": c.get("reason"), "by": c.get("returned_by")}
    if not b:
        return {"state": "pending_block", "label": "Corrected, pending at Block" if c.get("rev") else "Pending at Block", "pending": "block"}
    if b["dec"] == "rej":
        return {"state": "rejected", "label": "Rejected by Block", "pending": None, "reason": b.get("why"), "by": "block"}
    if b["dec"] == "ret":
        return {"state": "returned", "label": "Returned by Block", "pending": "gp", "reason": b.get("why"), "by": "block"}
    d = _dec(dst, no)
    if not d:
        return {"state": "pending_district", "label": "Pending at District", "pending": "district"}
    if d["dec"] == "acc":
        return {"state": "approved", "label": "Approved by District", "pending": None}
    if d["dec"] == "rej":
        return {"state": "rejected", "label": "Rejected by District", "pending": None, "reason": d.get("why"), "by": "district"}
    return {"state": "returned", "label": "Returned by District", "pending": "gp", "reason": d.get("why"), "by": "district"}


def _block_res_status(res, no, c, dst):
    """A work of the Block's own resolution: only the District decides; a returned work goes back to the Block."""
    if res.status != Resolution.SUBMITTED:
        return {"state": "gs", "label": f"Block Panchayat approval: {res.status}", "pending": "block"}
    if c.get("draft"):
        return {"state": "correcting", "label": "Returned, being corrected", "pending": "block", "reason": c.get("reason"), "by": "district"}
    d = _dec(dst, no)
    if not d:
        return {"state": "pending_district", "label": "Corrected, pending at District" if c.get("rev") else "Pending at District", "pending": "district"}
    if d["dec"] == "acc":
        return {"state": "approved", "label": "Approved by District", "pending": None}
    if d["dec"] == "rej":
        return {"state": "rejected", "label": "Rejected by District", "pending": None, "reason": d.get("why"), "by": "district"}
    return {"state": "returned", "label": "Returned by District", "pending": "block", "reason": d.get("why"), "by": "district"}


def reviews_of(res):
    rv = {r.level: r for r in Review.objects.filter(resolution=res)}
    return rv.get("block"), rv.get("district")


def works_with_status(res):
    blk, dst = reviews_of(res)
    out = []
    for r in annual_rows(res):
        out.append(dict(r, status=work_status(res, r, blk, dst)))
    return out


# ---------------------------------------------------------------- overlap flags for reviewers

def _pts(geom):
    if not geom:
        return []
    c = geom.get("coords")
    if geom.get("type") == "point":
        return [c] if c else []
    return list(c or [])


def _dist(a, b):
    import math
    r = math.pi / 180
    dla, dlo = (b[0] - a[0]) * r, (b[1] - a[1]) * r
    h = math.sin(dla / 2) ** 2 + math.cos(a[0] * r) * math.cos(b[0] * r) * math.sin(dlo / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def overlap_flags(res, rows):
    """For each annual work: comparable works (same permissible work) of other plans in the block, or other
    works of the same plan, within NEAR_M metres. Line works may join each other and are not flagged."""
    others = []
    for p in Plan.objects.filter(fy=res.fy).exclude(pk=res.plan_id):
        if not p.unit_code.startswith(res.unit_code[:7] if p.level in ("gp", "block") else res.unit_code[:4]):
            continue
        origin = "Block plan" if p.level == "block" else f"{unit_name('gp', p.unit_code)} GP plan"
        for w in p.works or []:
            g = documents._geom(w)
            if g and g.get("type") != "line":
                others.append((w.get("cid"), w.get("local") or w.get("name"), origin, _pts(g)))
    for r in rows:
        if r.get("geom") and r["geom"].get("type") != "line":
            others.append((r.get("cid"), r.get("local") or r.get("work"), f"this resolution ({r['no']})", _pts(r["geom"]), r["no"]))
    flags = {}
    for r in rows:
        g = r.get("geom")
        if not g or g.get("type") == "line":
            continue
        mine = _pts(g)
        for o in others:
            if len(o) == 5 and o[4] == r["no"]:
                continue
            if o[0] != r.get("cid"):
                continue
            d = min((_dist(a, b) for a in mine for b in o[3]), default=None)
            if d is not None and d <= NEAR_M:
                flags.setdefault(r["no"], []).append({"name": o[1], "origin": o[2], "distance_m": round(d, 1)})
    return flags


# ---------------------------------------------------------------- Block and District review

class ReviewIn(Schema):
    decisions: dict


def review_ctx(request, level, gp, fy):
    """The submitted Gram Sabha resolution of a Panchayat, for the Block or District reviewer of that area."""
    check_fy(fy)
    if level not in ("block", "district"):
        raise HttpError(404, "Unknown review level.")
    p = prof(request)
    src = request.GET.get("src") or "gp"
    if src not in ("gp", "block") or (src == "block" and level != "district"):
        raise HttpError(404, "Only the District reviews a Block resolution.")
    require(p.role == level and can_read(p, "gp", gp), "You cannot review this Panchayat's plan.")
    plan = Plan.objects.filter(level=src, unit_code=gp, fy=fy).first()
    res = active_resolution(plan) if plan else None
    return p, res


def review_works(res, level):
    """Annual works the reviewer decides on. The District sees only the works the Block accepted."""
    blk, _ = reviews_of(res)
    rows = annual_rows(res)
    if level == "district" and res.level == "gp":
        rows = [r for r in rows if (_dec(blk, r["no"]) or {}).get("dec") == "acc"]
    return rows


def ack_no(res, rv):
    """Acknowledgement number of a finished review (the same every time it is read)."""
    return f"ACK-{'BL' if rv.level == 'block' else 'DT'}-{res.unit_code}-{res.res_id}-{rv.pk}"


def review_payload(res, level, rv):
    blk, dst = reviews_of(res)
    ready, why = True, ""
    works = review_works(res, level)
    if level == "district" and res.level == "gp" and not works:
        ready, why = False, ("The Block has not forwarded any work of this plan yet." if not (blk and blk.final)
                             else "The Block did not forward any work of this plan.")
    if level == "district" and res.level == "gp" and works and not (blk and blk.final) and not any(_dec(blk, w["no"]) for w in works):
        ready, why = False, "The Block has not finished its review of this plan yet."
    all_rows = works_with_status(res)
    revs = {}
    for w in WorkRevision.objects.filter(resolution=res).order_by("rev"):
        revs.setdefault(w.no, []).append({"rev": w.rev, "returned_by": w.returned_by, "reason": w.reason, "before": w.before,
                                          "after": w.after, "at": documents.ist_display(w.at), "sent_at": documents.ist_display(w.sent_at)})
    return {"ready": ready, "message": why, "resolution": res_summary(res), "works": works if ready else [],
            "annual_all": all_rows, "perspective": (res.snapshot or {}).get("annex_b", []),
            "decisions": rv.decisions if rv else {}, "final": rv.final if rv else "",
            "finished_at": documents.ist_display(rv.finished_at) if rv else None,
            "ack": ack_no(res, rv) if rv and rv.final else None,
            # implementing agency and convergence the Block chose, shown to the District
            "block_choice": {no: {k: d.get(k, "") for k in ("tier", "conv", "scheme", "agency_why")}
                             for no, d in ((blk.decisions or {}) if blk else {}).items() if d.get("fin")},
            "flags": overlap_flags(res, works) if ready else {}, "revisions": revs, "near_m": NEAR_M,
            "block": {"final": blk.final, "finished_at": documents.ist_display(blk.finished_at)} if blk and blk.final else None}


@router.get("/reviews/{level}/{gp}/{fy}", tags=["review"])
def review_get(request, level: str, gp: str, fy: str):
    p, res = review_ctx(request, level, gp, fy)
    if not res or res.status != Resolution.SUBMITTED:
        return {"ready": False, "resolution": res_summary(res) if res else None, "works": [], "decisions": {}, "final": "",
                "message": (f"The Block has not submitted its signed resolution for {unit_name('gp', gp)} yet" if request.GET.get("src") == "block"
                            else f"{unit_name('gp', gp)} has not submitted its signed Gram Sabha resolution yet")
                           + (f" (resolution {res.res_id} is {res.status})" if res else "") + ". The review starts after submission."}
    return review_payload(res, level, Review.objects.filter(resolution=res, level=level).first())


TIERS, CONV = ("gp", "bp", "zp"), ("convergence", "non_convergence")


def clean_decisions(raw, nos, keep):
    """Decisions sent by the browser, for the works still open; finished decisions (keep) are never changed."""
    out = dict(keep)
    for k, v in (raw or {}).items():
        if k not in nos or k in keep or not isinstance(v, dict):
            continue
        dec = v.get("dec")
        if dec not in ("acc", "ret"):  # no Reject: see the module note
            continue
        out[k] = {"dec": dec, "why": str(v.get("why") or "")[:500],
                  "tier": v.get("tier") if v.get("tier") in TIERS else "gp",
                  "conv": v.get("conv") if v.get("conv") in CONV else "",
                  "scheme": str(v.get("scheme") or "")[:120] if v.get("conv") == "convergence" else "",
                  "agency_why": str(v.get("agency_why") or "")[:300]}
    return out


@router.put("/reviews/{level}/{gp}/{fy}", tags=["review"])
def review_save(request, level: str, gp: str, fy: str, body: ReviewIn):
    p, res = review_ctx(request, level, gp, fy)
    if not res or res.status != Resolution.SUBMITTED:
        raise HttpError(409, "There is no submitted resolution to review.")
    pl = review_payload(res, level, None)
    if not pl["ready"]:
        raise HttpError(409, pl["message"])
    with transaction.atomic():
        rv, _ = Review.objects.select_for_update().get_or_create(resolution=res, level=level)
        if rv.final:
            raise HttpError(409, "This review is finished and can no longer be changed.")
        keep = {k: v for k, v in (rv.decisions or {}).items() if v.get("fin")}
        rv.decisions = clean_decisions(body.decisions, {w["no"] for w in pl["works"]}, keep)
        rv.updated_by = request.user
        rv.save()
    return review_payload(res, level, rv)


@router.post("/reviews/{level}/{gp}/{fy}/finish", tags=["review"])
def review_finish(request, level: str, gp: str, fy: str):
    p, res = review_ctx(request, level, gp, fy)
    if not res or res.status != Resolution.SUBMITTED:
        raise HttpError(409, "There is no submitted resolution to review.")
    with transaction.atomic():
        rv, _ = Review.objects.select_for_update().get_or_create(resolution=res, level=level)
        if rv.final:
            return dict(review_payload(res, level, rv), already=True)
        works = review_works(res, level)
        if level == "district" and not works:
            raise HttpError(409, "The Block has not forwarded any work of this plan yet.")
        d = rv.decisions or {}
        if any(w["no"] not in d for w in works):
            raise HttpError(409, "Record a decision for every work before finishing.")
        if any(d[w["no"]]["dec"] in ("ret", "rej") and not d[w["no"]]["why"].strip() for w in works):
            raise HttpError(409, "Give a reason for each returned or rejected work.")
        new = [w["no"] for w in works if not d[w["no"]].get("fin")]
        for no in new:
            d[no]["fin"] = True
            d[no]["at"] = timezone.now().isoformat()
        decs = [d[w["no"]]["dec"] for w in works]
        acc, ret, rej = decs.count("acc"), decs.count("ret"), decs.count("rej")
        if level == "block":
            rv.final = ("Forwarded to District" if acc and not (ret or rej) else
                        "Partly accepted (part " + ("returned or rejected" if ret and rej else "returned" if ret else "rejected") + ")" if acc else
                        "Returned to GP" if ret else "Rejected")
        else:
            rv.final = ("Approved by District" if acc == len(works) else "Partly approved by District" if acc else
                        "Returned to GP" if ret else "Rejected by District")
            if res.level == "block":
                rv.final = rv.final.replace("Returned to GP", "Returned to Block")
        rv.decisions = d
        rv.finished_at, rv.finished_by = timezone.now(), request.user
        rv.save()
        event(res, f"{level}_review_finished", request.user, final=rv.final, decided=new,
              accepted=[n for n in new if d[n]["dec"] == "acc"], returned={n: d[n]["why"] for n in new if d[n]["dec"] == "ret"},
              rejected={n: d[n]["why"] for n in new if d[n]["dec"] == "rej"})
        # tell the Panchayat what happened, and the next level when works are forwarded to it
        n_ret, n_rej = sum(d[n]["dec"] == "ret" for n in new), sum(d[n]["dec"] == "rej" for n in new)
        gp_name = unit_name("gp", res.unit_code)
        own = res.level  # "gp" for a Gram Sabha resolution, "block" for the Block's own
        back = "dashboard.html" if own == "gp" else "block-dashboard.html"
        if n_ret or n_rej:
            parts = ([f"{n_ret} returned for correction"] if n_ret else []) + ([f"{n_rej} rejected"] if n_rej else [])
            notify(own, res.unit_code, "returned", f"{LEVEL_NAME[level]} review{'' if own == 'gp' else ' of ' + gp_name}: {', '.join(parts)}",
                   f"Resolution {res.res_id}, FY {fy_display(res.fy)}.", f"{back}#returned", res)
        n_acc = sum(d[n]["dec"] == "acc" for n in new)
        if n_acc:
            notify(own, res.unit_code, "accepted", f"{LEVEL_NAME[level]} {'approved' if level == 'district' else 'accepted'} {n_acc} work{'s' if n_acc > 1 else ''}",
                   f"Resolution {res.res_id}, FY {fy_display(res.fy)}.", f"{back}#resolutions", res)
            if level == "block":
                notify("district", res.unit_code, "review_waiting", f"{gp_name}: {n_acc} work{'s' if n_acc > 1 else ''} forwarded by the Block",
                       f"Resolution {res.res_id}, FY {fy_display(res.fy)}.", f"block-review.html?level=district&gp={res.unit_code}", res)
        if level == "district":
            notify("block", res.unit_code, "district_decided", f"District review of {gp_name} finished: {rv.final}",
                   f"Resolution {res.res_id}.", f"block-review.html?gp={res.unit_code}" if own == "gp" else "block-dashboard.html#returned", res)
            nos = {n for n in new if d[n]["dec"] == "acc" and not ((res.corrections or {}).get(n) or {}).get("drop")}  # no NRIS ID for a dropped work
            transaction.on_commit(lambda: _nris_queue(res, nos))
    return review_payload(res, level, rv)


# ---------------------------------------------------------------- correction of returned works (GP)

def gp_resolution(request, res_id, write=False):
    res = Resolution.objects.filter(pk=res_id, deleted_at__isnull=True).first()
    if not res:
        raise HttpError(404, "Resolution not found.")
    p = prof(request)
    require((can_write if write else can_read)(p, res.level, res.unit_code), "This resolution is not yours to correct.")
    return res


class CorrectionIn(Schema):
    local: str
    qty: Optional[float] = None
    line: Optional[list] = None
    area: Optional[list] = None
    lat: Optional[float] = None
    lng: Optional[float] = None


@router.get("/returns/{res_id}", tags=["review"])
def returns_get(request, res_id: int):
    res = gp_resolution(request, res_id)
    rows = [r for r in works_with_status(res) if r["status"]["state"] in ("returned", "correcting", "rejected")]
    revs = {}
    for w in WorkRevision.objects.filter(resolution=res).order_by("rev"):
        revs.setdefault(w.no, []).append({"rev": w.rev, "returned_by": w.returned_by, "reason": w.reason,
                                          "at": documents.ist_display(w.at), "sent_at": documents.ist_display(w.sent_at)})
    return {"resolution": res_summary(res), "works": rows, "others": [r for r in annual_rows(res) if r["no"] not in {x["no"] for x in rows}],
            "revisions": revs, "can_write": can_write(prof(request), res.level, res.unit_code)}


def _geom_from(body):
    if body.line:
        return {"type": "line", "coords": [[float(p[0]), float(p[1])] for p in body.line]}
    if body.area:
        return {"type": "area", "coords": [[float(p[0]), float(p[1])] for p in body.area]}
    if body.lat is not None and body.lng is not None:
        return {"type": "point", "coords": [float(body.lat), float(body.lng)]}
    return None


@router.put("/returns/{res_id}/{no}", tags=["review"])
def returns_correct(request, res_id: int, no: str, body: CorrectionIn):
    """Save a correction of one returned work (details and/or location). It is sent with 'Send corrections'."""
    with transaction.atomic():
        res = Resolution.objects.select_for_update().get(pk=gp_resolution(request, res_id, write=True).pk)
        row = next((r for r in works_with_status(res) if r["no"] == no), None)
        if not row or row["status"]["state"] not in ("returned", "correcting"):
            raise HttpError(409, "Only a returned work can be corrected.")
        local = body.local.strip()[:120]
        if not local:
            raise HttpError(400, "Enter the local name. It is required.")
        geom = _geom_from(body) or row.get("geom")
        w = {"name": row.get("work"), "local": local}
        if geom and geom["type"] == "point":
            w.update(lat=geom["coords"][0], lng=geom["coords"][1])
        elif geom:
            w[geom["type"]] = geom["coords"]
        err = geometry_error(w, res.unit_code)
        if err:
            raise HttpError(400, err)
        cat = dict(masters.catalogue_by_id().get(row.get("cid"), {}))
        from integrations.sync import state_catalogue  # the state's own range (NREGA API), when loaded
        cat.update({k: v for k, v in state_catalogue(res.unit_code).get(row.get("cid"), {}).items() if k in ("min", "max")})
        qty_n = body.qty if body.qty is not None else row.get("qty_n")
        if qty_n is not None and cat and not (float(cat.get("min") or 0) <= float(qty_n) <= float(cat.get("max") or 1e12)):
            raise HttpError(400, f"Quantity must be between {cat.get('min')} and {cat.get('max')}.")
        unit_label = row["qty"].split(" ", 1)[1] if " " in str(row.get("qty")) else ""
        corr = dict(res.corrections or {})
        prev = corr.get(no) or {}
        st = row["status"]
        corr[no] = {"local": local, "qty_n": qty_n, "qty": f"{documents.fmt_qty(qty_n)} {unit_label}".strip(), "geom": geom,
                    "rev": prev.get("rev", 0) + (0 if prev.get("draft") else 1), "draft": True,
                    "returned_by": st.get("by") or prev.get("returned_by"), "reason": st.get("reason") or prev.get("reason"),
                    "at": documents.ist_display(timezone.now())}
        before = {k: row.get(k) for k in ("local", "qty", "geom")}
        res.corrections = corr
        res.save(update_fields=["corrections"])
        rev, _ = WorkRevision.objects.update_or_create(resolution=res, no=no, rev=corr[no]["rev"], defaults=dict(
            returned_by=corr[no]["returned_by"] or "", reason=corr[no]["reason"] or "", before=before,
            after={k: corr[no][k] for k in ("local", "qty", "geom")}, by=request.user))
        event(res, "work_corrected", request.user, no=no, rev=corr[no]["rev"])
    return returns_get(request, res_id)


class DropIn(Schema):
    reason: str


@router.put("/returns/{res_id}/{no}/drop", tags=["review"])
def returns_drop(request, res_id: int, no: str, body: DropIn):
    """Propose to drop a returned work instead of correcting it, with a reason. It is sent with 'Send corrections'
    and the reviewer who returned it decides; saving a correction afterwards withdraws the proposal."""
    reason = body.reason.strip()[:500]
    if len(reason) < 5:
        raise HttpError(400, "Give the reason for dropping this work.")
    with transaction.atomic():
        res = Resolution.objects.select_for_update().get(pk=gp_resolution(request, res_id, write=True).pk)
        row = next((r for r in works_with_status(res) if r["no"] == no), None)
        if not row or row["status"]["state"] not in ("returned", "correcting"):
            raise HttpError(409, "Only a returned work can be proposed for dropping.")
        corr = dict(res.corrections or {})
        prev, st = corr.get(no) or {}, row["status"]
        corr[no] = {k: prev[k] for k in ("local", "qty", "qty_n", "geom") if k in prev}
        corr[no].update({"drop": True, "drop_reason": reason, "rev": prev.get("rev", 0) + (0 if prev.get("draft") else 1), "draft": True,
                         "returned_by": st.get("by") or prev.get("returned_by"), "reason": st.get("reason") or prev.get("reason"),
                         "at": documents.ist_display(timezone.now())})
        res.corrections = corr
        res.save(update_fields=["corrections"])
        WorkRevision.objects.update_or_create(resolution=res, no=no, rev=corr[no]["rev"], defaults=dict(
            returned_by=corr[no]["returned_by"] or "", reason=corr[no]["reason"] or "", before={k: row.get(k) for k in ("local", "qty", "geom")},
            after={"drop": True, "drop_reason": reason}, by=request.user))
        event(res, "work_drop_proposed", request.user, no=no, rev=corr[no]["rev"], reason=reason)
    return returns_get(request, res_id)


@router.post("/returns-send/{res_id}", tags=["review"])
def returns_send(request, res_id: int):
    """Send every corrected work back to the level that returned it; that review reopens for those works only."""
    with transaction.atomic():
        res = Resolution.objects.select_for_update().get(pk=gp_resolution(request, res_id, write=True).pk)
        corr = copy.deepcopy(res.corrections or {})
        ready = [no for no, c in corr.items() if c.get("draft")]
        if not ready:
            raise HttpError(409, "Correct at least one returned work before sending.")
        still = [r["no"] for r in works_with_status(res) if r["status"]["state"] == "returned" and r["no"] not in ready]
        by_level = {}
        for no in ready:
            lvl = corr[no].get("returned_by") or "block"
            by_level.setdefault(lvl, []).append(no)
            corr[no]["draft"] = False
            corr[no]["sent_at"] = documents.ist_display(timezone.now())
        res.corrections = corr
        res.save(update_fields=["corrections"])
        WorkRevision.objects.filter(resolution=res, no__in=ready, sent_at__isnull=True).update(sent_at=timezone.now())
        for lvl, nos in by_level.items():
            rv = Review.objects.select_for_update().filter(resolution=res, level=lvl).first()
            if rv:
                rv.decisions = {k: v for k, v in (rv.decisions or {}).items() if k not in nos}
                rv.final, rv.finished_at = "", None
                rv.save()
            if lvl == "district":  # the Block's acceptance of these works stands; only the District decides again
                pass
            notify(lvl, res.unit_code, "resent", f"{unit_name('gp', res.unit_code)}: {len(nos)} corrected work{'s' if len(nos) > 1 else ''} sent back",
                   f"Resolution {res.res_id}, FY {fy_display(res.fy)}. Revised works are marked.",
                   f"block-review.html?{'level=district&' if lvl == 'district' else ''}gp={res.unit_code}{'&src=block' if res.level == 'block' else ''}", res)
        event(res, "corrections_sent", request.user, works=ready, to=by_level)
    out = returns_get(request, res_id)
    out["sent"], out["still_returned"] = ready, still
    return out


# ---------------------------------------------------------------- dashboards

@router.get("/my/resolutions", tags=["dashboard"])
def my_resolutions(request):
    """GP dashboard: the Panchayat's resolutions with the status of every annual work, and its returned or rejected works."""
    p = prof(request)
    require(p.role == "gp", "Only a Gram Panchayat planner has a Panchayat dashboard.")
    items, returned = [], []
    for res in Resolution.objects.filter(level="gp", unit_code=p.gp_code, deleted_at__isnull=True).order_by("-fy", "-pk"):
        works = works_with_status(res) if res.snapshot else []
        counts = {}
        for w in works:
            counts[w["status"]["state"]] = counts.get(w["status"]["state"], 0) + 1
        items.append(dict(res_summary(res), works=[{k: w.get(k) for k in ("no", "work", "local", "qty", "theme", "status", "revision")} for w in works],
                          counts=counts, perspective_count=len((res.snapshot or {}).get("annex_b", []))))
        for w in works:
            if w["status"]["state"] in ("returned", "correcting", "rejected"):
                returned.append({"res_id": res.res_id, "resolution": res.pk, "fy": res.fy, "no": w["no"], "work": w.get("work"),
                                 "local": w.get("local"), "status": w["status"], "revision": w.get("revision")})
    plan = Plan.objects.filter(level="gp", unit_code=p.gp_code).order_by("-fy").first()
    return {"unit_name": unit_name("gp", p.gp_code), "items": items, "returned": returned,
            "plan": {"fy": plan.fy, "works": len(plan.works or []), "plotted": sum(1 for w in plan.works or [] if documents._geom(w)),
                     "annual": len(plan.annual_order or [])} if plan else None}


def _block_res_rows(scope, fy):
    """Submitted Block resolutions (one per Panchayat) of the District's area, with their works counted."""
    out = []
    for res in Resolution.objects.filter(level="block", unit_code__startswith=scope, fy=fy, status=Resolution.SUBMITTED,
                                         deleted_at__isnull=True).order_by("-submitted_at"):
        if len(res.unit_code) != 10:
            continue
        cnt = {}
        for w in works_with_status(res):
            cnt[w["status"]["state"]] = cnt.get(w["status"]["state"], 0) + 1
        waiting = cnt.get("pending_district", 0)
        state = "waiting" if waiting else "with_gp" if cnt.get("returned") or cnt.get("correcting") else "done"
        out.append({"code": res.unit_code, "name": unit_name("gp", res.unit_code), "src": "block", "res_id": res.res_id, "counts": cnt,
                    "waiting": waiting, "state": state, "annual": sum(cnt.values()),
                    "label": f"{waiting} work{'s' if waiting > 1 else ''} waiting for you" if waiting else
                    "Returned works with the Block" if state == "with_gp" else "Reviewed",
                    "age_days": (timezone.now() - res.submitted_at).days if res.submitted_at else 0,
                    "submitted_on": documents.ist_display(res.submitted_at), "resolution": res_summary(res)})
    return out


def _age_bucket(days):
    return 0 if days <= 15 else 1 if days <= 30 else 2 if days <= 60 else 3


def _gp_row(gp, fy, level):
    plan = Plan.objects.filter(level="gp", unit_code=gp["code"], fy=fy).first()
    res = active_resolution(plan) if plan else None
    row = {"code": gp["code"], "name": gp["name"], "active": gp["active"], "works": len(plan.works or []) if plan else 0,
           "annual": len(plan.annual_order or []) if plan else 0, "resolution": res_summary(res) if res else None}
    if not plan:
        row["state"], row["label"] = "not_started", "Not started"
    elif not res or res.status != Resolution.SUBMITTED:
        row["state"], row["label"] = "planning", f"Planning ({res.status})" if res else "Planning"
    else:
        ws = works_with_status(res)
        cnt = {}
        for w in ws:
            cnt[w["status"]["state"]] = cnt.get(w["status"]["state"], 0) + 1
        row["counts"] = cnt
        # GIZ Block dashboard cards: annual works submitted and their estimated cost (DoRD model estimates;
        # a work without an estimate adds nothing, so the total is a lower bound)
        ids = {r.get("id") for r in (res.snapshot or {}).get("annex_a") or []}
        costs = [documents._cost(w) for w in plan.works if w.get("id") in ids]
        row["annual_works"] = len(ws)
        row["est_cost"] = sum(c for c in costs if c is not None)
        row["est_missing"] = sum(c is None for c in costs)
        waiting = cnt.get("pending_block", 0) if level == "block" else cnt.get("pending_district", 0)
        row["waiting"] = waiting
        row["state"] = "waiting" if waiting else "with_gp" if cnt.get("returned") or cnt.get("correcting") else "done"
        row["label"] = (f"{waiting} work{'s' if waiting > 1 else ''} waiting for you" if waiting else
                        "Returned works with the GP" if row["state"] == "with_gp" else "Reviewed")
        days = (timezone.now() - res.submitted_at).days if res.submitted_at else 0
        row["age_days"], row["submitted_on"] = days, documents.ist_display(res.submitted_at)
    return row


@router.get("/dashboard/{level}", tags=["dashboard"])
def dashboard(request, level: str, fy: str = "2027-28"):
    """Live Block or District dashboard: Panchayat-wise progress, the review queue with its age, and totals."""
    check_fy(fy)
    p = prof(request)
    require(level in ("block", "district") and p.role == level, "This dashboard is for another role.")
    blocks = [masters.place("block", p.block_code)] if level == "block" else masters.blocks(p.district_code)
    blocks = [b for b in blocks if b]
    out_blocks = []
    for b in blocks:
        rows = [_gp_row(gp, fy, level) for gp in masters.panchayats(b["code"])]
        out_blocks.append({"code": b["code"], "name": b["name"], "panchayats": rows})
    allrows = [r for b in out_blocks for r in b["panchayats"]]
    block_res = _block_res_rows(p.district_code, fy) if level == "district" else []
    queue = sorted([r for r in allrows + block_res if r.get("waiting")], key=lambda r: -r.get("age_days", 0))
    ages = [0, 0, 0, 0]
    for r in queue:
        ages[_age_bucket(r.get("age_days", 0))] += 1
    totals = {"panchayats": len(allrows), "started": sum(r["state"] != "not_started" for r in allrows),
              "submitted": sum("counts" in r for r in allrows), "waiting": len(queue),
              "works_waiting": sum(r.get("waiting", 0) for r in allrows + block_res),
              "approved": sum((r.get("counts") or {}).get("approved", 0) for r in allrows),
              "forwarded": sum((r.get("counts") or {}).get("pending_district", 0) + (r.get("counts") or {}).get("approved", 0) for r in allrows),
              "returned": sum((r.get("counts") or {}).get("returned", 0) + (r.get("counts") or {}).get("correcting", 0) for r in allrows),
              "rejected": sum((r.get("counts") or {}).get("rejected", 0) for r in allrows),
              "annual_works": sum(r.get("annual_works", 0) for r in allrows),
              "est_cost": sum(r.get("est_cost", 0) for r in allrows),
              "est_missing": sum(r.get("est_missing", 0) for r in allrows)}
    me = masters.place(level, p.block_code if level == "block" else p.district_code) or {"name": ""}
    # works this level returned or rejected on Gram Sabha resolutions, and where they stand now
    scope = p.block_code if level == "block" else p.district_code
    decided = []
    for res in Resolution.objects.filter(level="gp", unit_code__startswith=scope, fy=fy, status=Resolution.SUBMITTED, deleted_at__isnull=True).order_by("-submitted_at"):
        for w in works_with_status(res):
            st = w["status"]
            if st["state"] in ("returned", "correcting", "rejected") and st.get("by") == level:
                decided.append({"resolution": res.pk, "res_id": res.res_id, "gp": unit_name("gp", res.unit_code), "gp_code": res.unit_code, "no": w["no"],
                                "work": w.get("work"), "local": w.get("local"), "status": st, "revision": w.get("revision")})
    mine = []
    # one resolution per Panchayat
    for r in Resolution.objects.filter(level=level, deleted_at__isnull=True, unit_code__startswith=scope).order_by("-fy", "-pk"):
        mine.append(res_summary(r))
    from_district = []  # the Block's own works the District returned or rejected
    if level == "district":
        for row in block_res:
            for w in works_with_status(Resolution.objects.get(pk=row["resolution"]["id"])):
                st = w["status"]
                if st["state"] in ("returned", "correcting", "rejected"):
                    decided.append({"resolution": row["resolution"]["id"], "res_id": row["res_id"], "gp": row["name"], "gp_code": row["code"],
                                    "src": "block", "no": w["no"], "work": w.get("work"), "local": w.get("local"), "status": st,
                                    "revision": w.get("revision")})
    else:
        for res in Resolution.objects.filter(level="block", unit_code__startswith=scope, fy=fy, status=Resolution.SUBMITTED,
                                             deleted_at__isnull=True).order_by("-submitted_at"):
            for w in works_with_status(res):
                if w["status"]["state"] in ("returned", "correcting", "rejected"):
                    from_district.append({"resolution": res.pk, "res_id": res.res_id, "gp": unit_name("gp", res.unit_code),
                                          "gp_code": res.unit_code, "no": w["no"], "work": w.get("work"), "local": w.get("local"),
                                          "status": w["status"], "revision": w.get("revision")})
    return {"block_resolutions": block_res, "from_district": from_district, "decided": decided, "my_resolutions": mine, "level": level, "unit_name": me["name"], "fy": fy,
            "fy_display": fy_display(fy), "blocks": out_blocks, "queue": queue, "age_buckets": ages, "totals": totals}
