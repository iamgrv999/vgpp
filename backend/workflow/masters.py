"""Location masters (NREGA codes, kept as strings so leading zeros survive).

Every State, District, Block and Gram Panchayat comes from the LocationCode table (all India, loaded from the
MoRD master file with load_location_codes; English names with load_place_names). NREGA codes nest:
33 > 3310 > 3310014 > 3310014060. Nothing here is sample data.
"""
import json
from functools import lru_cache

from django.conf import settings

LEVEL_LEN = {"state": 2, "district": 4, "block": 7, "gp": 10}

# Kept for old imports: the demo area of the first MVP (Kanker). New code derives places from codes.
STATE = {"code": "33", "name": "Chhattisgarh"}
DISTRICT = {"code": "3310", "name": "Kanker"}
BLOCK = {"code": "3310014", "name": "Kanker"}


@lru_cache
def catalogue_by_id():
    data = json.loads((settings.DATA_DIR / "sureli.json").read_text(encoding="utf-8"))
    return {c["id"]: c for c in data["catalogue"]}


def nice(name):
    """English names in title case ("KANKER" -> "Kanker"); names in Hindi stay as they are."""
    n = str(name or "").strip()
    return n.title() if n.isupper() or n.islower() else n


def _row(level, code):
    from integrations.models import LocationCode
    if not code or len(code) != LEVEL_LEN[level]:
        return None
    return LocationCode.objects.filter(level=level, nrega_code=code).first()


def place(level, code):
    r = _row(level, code)
    return {"code": r.nrega_code, "name": nice(r.name), "lgd": r.lgd_code} if r else None


def _children(level, parent):
    from integrations.models import LocationCode
    return [{"code": r.nrega_code, "name": nice(r.name)} for r in
            LocationCode.objects.filter(level=level, nrega_code__startswith=parent).order_by("name")
            if len(r.nrega_code) == LEVEL_LEN[level]]


def panchayats(block_code):
    return [dict(p, name_hi="", active=True) for p in _children("gp", block_code)]


def panchayat(gp_code):
    p = place("gp", gp_code)
    return dict(p, active=True) if p else None


def blocks(district_code):
    return _children("block", district_code)


def district_panchayats(district_code):
    return [dict(p, block=b["name"], block_code=b["code"]) for b in blocks(district_code) for p in panchayats(b["code"])]


def location(level, unit_code):
    """Names and codes of a planning unit and the places above it (gp, block or district)."""
    if level not in ("gp", "block", "district") or not unit_code:
        return None
    if level in ("block", "district") and len(unit_code) == 10:  # Block and District plans are made for one Panchayat
        level = "gp"
    me = place(level, unit_code)
    if not me:
        return None
    st, dt = place("state", unit_code[:2]), place("district", unit_code[:4])
    bk = place("block", unit_code[:7]) if level in ("gp", "block") else {"code": "", "name": ""}
    if not (st and dt and bk):
        return None
    return {"state": st, "district": dt, "block": bk, "gp": me if level == "gp" else None}


def crumbs(p):
    """State > District > Block > GP names for a user's profile."""
    out = []
    for level, code in (("state", p.state_code), ("district", p.district_code), ("block", p.block_code), ("gp", p.gp_code)):
        x = place(level, code) if code else None
        if x:
            out.append(x["name"])
    return out
