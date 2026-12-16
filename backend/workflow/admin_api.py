"""System Admin: logins and roles, with an audit record of every change (GIZ process flow 8.4-8.6),
and the read-only progress overview for State Admin, Ministry Official and MoRD users.

The first System Admin is made on the server with `python manage.py create_admin <username>` (or from
VGPP_ADMIN_USERNAME / VGPP_ADMIN_PASSWORD at start-up). After that, admins add every other login on the
User Management page. Passwords are never stored in the audit record or sent back, except a new temporary
password, shown once to the admin who set it.
"""
import re
import secrets
from typing import Optional

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from ninja import Schema
from ninja.errors import HttpError

from . import masters
from .api import check_fy, prof, require, router
from .models import AdminAudit, Plan, Profile, Resolution

User = get_user_model()
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.@-]{3,60}$")
ROLE_NAMES = dict(Profile.ROLES)
VIEW_ROLES = ("state", "ministry", "mord")
LEVELS = ("state", "district", "block", "gp")


def client_ip(request):
    return (request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR") or "")[:45]


def audit(request, action, target="", actor=None, **detail):
    AdminAudit.objects.create(actor=actor if actor is not None else getattr(request.user, "username", "") or "",
                              action=action, target=target, detail=detail, ip=client_ip(request))


def sysadmin(request):
    p = prof(request)
    require(p.role == "sysadmin", "Only a System Admin can manage logins.")
    return p


def temp_password():
    # 12 characters, no look-alike letters, so it can be read out over the phone
    abc = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(abc) for _ in range(10)) + secrets.choice("@#$%") + secrets.choice("23456789")


def check_password(pw):
    if len(pw) < 8 or not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        raise HttpError(400, "The password needs at least 8 characters, with letters and numbers.")


def area_of(role, code):
    """Codes of the area a role is tied to, from the one code the admin picked (state 2, district 4, block 7, Panchayat 10 digits)."""
    level = Profile.AREA.get(role, "missing")
    if level == "missing":
        raise HttpError(400, "Unknown role.")
    if level is None:
        return {"state_code": "", "district_code": "", "block_code": "", "gp_code": ""}
    code = (code or "").strip()
    place = masters.place(level, code)
    if not place:
        raise HttpError(400, f"Choose the {'Panchayat' if level == 'gp' else level} this {ROLE_NAMES[role]} works for.")
    return {"state_code": code[:2], "district_code": code[:4] if level != "state" else "",
            "block_code": code[:7] if level in ("block", "gp") else "", "gp_code": code if level == "gp" else ""}


def area_code(p):
    return p.gp_code or p.block_code or p.district_code or p.state_code or ""


def area_name(p):
    names = masters.crumbs(p)
    return " › ".join(names) if names else "All India" if p.role in ("mord", "ministry") else "—"


def user_row(u):
    p = getattr(u, "profile", None)
    return {"username": u.username, "name": p.display_name if p else "", "role": p.role if p else "",
            "role_name": ROLE_NAMES.get(p.role, "") if p else "No role", "area_code": area_code(p) if p else "",
            "area": area_name(p) if p else "", "active": u.is_active,
            "last_login": u.last_login.isoformat() if u.last_login else None, "created": u.date_joined.isoformat()}


# ---------------------------------------------------------------- user management (System Admin)

@router.get("/admin/roles", tags=["admin"])
def admin_roles(request):
    sysadmin(request)
    return {"items": [{"role": r, "name": n, "area": Profile.AREA.get(r)} for r, n in Profile.ROLES]}


@router.get("/admin/areas", tags=["admin"])
def admin_areas(request, level: str, parent: str = ""):
    """Places to pick an area from: states, the districts of a state, the blocks of a district, the Panchayats of a block."""
    p = prof(request)
    require(p.role in ("sysadmin",) + VIEW_ROLES, "Not available for this role.")
    if level not in LEVELS:
        raise HttpError(400, "Unknown level.")
    from integrations.models import LocationCode
    n = masters.LEVEL_LEN[level]
    qs = LocationCode.objects.filter(level=level, nrega_code__startswith=parent).order_by("name")
    return {"items": [{"code": r.nrega_code, "name": masters.nice(r.name)} for r in qs if len(r.nrega_code) == n]}


@router.get("/admin/users", tags=["admin"])
def admin_users(request, q: str = "", role: str = "", active: str = "", page: int = 1):
    sysadmin(request)
    qs = User.objects.select_related("profile").order_by("username")
    if q.strip():
        t = q.strip()
        qs = qs.filter(Q(username__icontains=t) | Q(profile__display_name__icontains=t) | Q(profile__gp_code__startswith=t)
                       | Q(profile__block_code__startswith=t) | Q(profile__district_code__startswith=t))
    if role:
        qs = qs.filter(profile__role=role)
    if active in ("1", "0"):
        qs = qs.filter(is_active=active == "1")
    total, size = qs.count(), 50
    page = max(1, page)
    return {"total": total, "page": page, "pages": max(1, -(-total // size)),
            "items": [user_row(u) for u in qs[(page - 1) * size: page * size]]}


class UserIn(Schema):
    username: str
    name: str
    role: str
    area_code: str = ""
    password: str = ""  # empty: a temporary password is made and shown once


class UserEdit(Schema):
    name: Optional[str] = None
    role: Optional[str] = None
    area_code: Optional[str] = None
    active: Optional[bool] = None


@router.post("/admin/users", tags=["admin"])
def admin_user_create(request, body: UserIn):
    sysadmin(request)
    username, name = body.username.strip(), body.name.strip()
    if not USERNAME_RE.match(username):
        raise HttpError(400, "The username needs 3 to 60 letters, numbers or . _ @ - (no spaces).")
    if not name:
        raise HttpError(400, "Enter the person's name or designation.")
    if User.objects.filter(username__iexact=username).exists():
        raise HttpError(409, "This username is already taken.")
    area = area_of(body.role, body.area_code)
    pw = body.password or temp_password()
    check_password(pw)
    with transaction.atomic():
        u = User.objects.create_user(username=username, password=pw)
        Profile.objects.create(user=u, role=body.role, display_name=name[:120], **area)
        audit(request, "user_created", username, role=body.role, name=name[:120], area=area_code(u.profile),
              password="set by admin" if body.password else "temporary")
    return {"user": user_row(u), "password": None if body.password else pw}


def _last_admin(u):
    return u.profile.role == "sysadmin" and not User.objects.filter(profile__role="sysadmin", is_active=True).exclude(pk=u.pk).exists()


@router.put("/admin/users/{username}", tags=["admin"])
def admin_user_update(request, username: str, body: UserEdit):
    me = sysadmin(request)
    u = User.objects.select_related("profile").filter(username=username).first()
    if not u or not hasattr(u, "profile"):
        raise HttpError(404, "No such login.")
    p, before = u.profile, user_row(u)
    if (body.active is False or (body.role and body.role != "sysadmin")) and u.pk == me.user_id:
        raise HttpError(400, "You cannot switch off or change the role of your own login.")
    if (body.active is False or (body.role and body.role != "sysadmin")) and _last_admin(u):
        raise HttpError(400, "This is the only active System Admin; add another one first.")
    with transaction.atomic():
        if body.name is not None:
            if not body.name.strip():
                raise HttpError(400, "Enter the person's name or designation.")
            p.display_name = body.name.strip()[:120]
        if body.role is not None or body.area_code is not None:
            role = body.role or p.role
            for k, v in area_of(role, body.area_code if body.area_code is not None else area_code(p)).items():
                setattr(p, k, v)
            p.role = role
        p.save()
        if body.active is not None and body.active != u.is_active:
            u.is_active = body.active
            u.save(update_fields=["is_active"])
        after = user_row(u)
        changed = {k: [before[k], after[k]] for k in ("name", "role", "area_code", "active") if before[k] != after[k]}
        if changed:
            audit(request, "user_updated", username, **changed)
    return {"user": after}


class ResetIn(Schema):
    password: str = ""


@router.post("/admin/users/{username}/reset-password", tags=["admin"])
def admin_user_reset(request, username: str, body: ResetIn):
    sysadmin(request)
    u = User.objects.filter(username=username).first()
    if not u:
        raise HttpError(404, "No such login.")
    pw = body.password or temp_password()
    check_password(pw)
    u.set_password(pw)
    u.save(update_fields=["password"])
    audit(request, "password_reset", username, password="set by admin" if body.password else "temporary")
    return {"ok": True, "password": None if body.password else pw}


@router.get("/admin/audit", tags=["admin"])
def admin_audit(request, target: str = "", action: str = "", page: int = 1):
    sysadmin(request)
    qs = AdminAudit.objects.all()
    if target:
        qs = qs.filter(Q(target__icontains=target) | Q(actor__icontains=target))
    if action:
        qs = qs.filter(action=action)
    total, size = qs.count(), 100
    page = max(1, page)
    return {"total": total, "page": page, "pages": max(1, -(-total // size)),
            "items": [{"at": a.at.isoformat(), "actor": a.actor, "action": a.action, "target": a.target, "detail": a.detail, "ip": a.ip}
                      for a in qs[(page - 1) * size: page * size]]}


# ---------------------------------------------------------------- read-only overview (State Admin, Ministry, MoRD)

@router.get("/overview", tags=["dashboard"])
def overview(request, scope: str = "", fy: str = "2027-28"):
    """Planning progress by state, district, block or Panchayat. scope "" = all India, else a state, district or block code.
    A State Admin sees only their state. Counts only; nothing can be changed here."""
    check_fy(fy)
    p = prof(request)
    require(p.role in VIEW_ROLES, "This overview is for State, Ministry and MoRD users.")
    if p.role == "state":
        scope = scope if scope.startswith(p.state_code) else p.state_code
    if scope and not scope.isdigit():
        raise HttpError(400, "Unknown area.")
    child = {0: "state", 2: "district", 4: "block", 7: "gp"}.get(len(scope))
    if not child or (scope and not masters.place({2: "state", 4: "district", 7: "block"}[len(scope)], scope)):
        raise HttpError(400, "Unknown area.")
    from integrations.models import LocationCode
    n = masters.LEVEL_LEN[child]
    kids = [{"code": r.nrega_code, "name": masters.nice(r.name)} for r in
            LocationCode.objects.filter(level=child, nrega_code__startswith=scope).order_by("name") if len(r.nrega_code) == n]
    gps = [c for c in LocationCode.objects.filter(level="gp", nrega_code__startswith=scope).values_list("nrega_code", flat=True) if len(c) == 10]
    planned = set(Plan.objects.filter(level="gp", fy=fy, unit_code__startswith=scope).exclude(works=[]).values_list("unit_code", flat=True))
    res = Resolution.objects.filter(level="gp", fy=fy, unit_code__startswith=scope, deleted_at__isnull=True)
    approved = set(res.exclude(status=Resolution.DRAFT).values_list("unit_code", flat=True))
    submitted = set(res.filter(status=Resolution.SUBMITTED).values_list("unit_code", flat=True))
    rows = {k["code"]: dict(k, panchayats=0, planning=0, approved=0, submitted=0) for k in kids}
    for g in gps:
        r = rows.get(g[:n])
        if r is None:
            continue
        r["panchayats"] += 1
        r["planning"] += g in planned
        r["approved"] += g in approved
        r["submitted"] += g in submitted
    items = [r for r in rows.values() if r["panchayats"]] if child != "gp" else list(rows.values())
    trail, s = [], scope
    for lv, ln in (("state", 2), ("district", 4), ("block", 7)):
        if len(s) >= ln:
            pl = masters.place(lv, s[:ln])
            if pl:
                trail.append({"code": s[:ln], "name": pl["name"], "level": lv})
    tot = {k: sum(r[k] for r in items) for k in ("panchayats", "planning", "approved", "submitted")}
    return {"scope": scope, "child_level": child, "trail": trail, "fy": fy, "items": items, "totals": tot,
            "can_go_up": p.role != "state" or len(scope) > 2}


@router.get("/overview/gp/{gp}", tags=["admin"])
def overview_gp(request, gp: str, fy: str = "2027-28"):
    """One Panchayat for State, Ministry and MoRD users (view only): its plan, its Gram Sabha resolution and where
    each annual work stands in the Block and District review."""
    from .api import active_resolution, can_read, res_summary
    from .flow import works_with_status
    check_fy(fy)
    p = prof(request)
    require(p.role in VIEW_ROLES and can_read(p, "gp", gp), "You cannot view this Panchayat.")
    place = masters.panchayat(gp)
    if not place:
        raise HttpError(404, "Unknown Panchayat.")
    plan = Plan.objects.filter(level="gp", unit_code=gp, fy=fy).first()
    res = active_resolution(plan) if plan else None
    works = [{"id": w.get("id"), "work": w.get("name"), "local": w.get("local") or "", "cat": w.get("cat") or "",
              "qty": w.get("qty"), "unit": w.get("unit") or "", "annual": w.get("id") in (plan.annual_order or []),
              "plotted": bool(w.get("line") or w.get("area") or w.get("lat") is not None)} for w in (plan.works if plan else [])]
    annual = []
    if res and res.status == Resolution.SUBMITTED:
        annual = [{"no": r["no"], "work": r.get("work"), "local": r.get("local"), "cost": r.get("cost"),
                   "status": r["status"]["label"], "state": r["status"]["state"]} for r in works_with_status(res)]
    return {"gp": place, "fy": fy, "works": works, "resolution": res_summary(res) if res else None,
            "signed_pdf": bool(res and res.doc_path), "annual": annual}
