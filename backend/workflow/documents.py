"""Resolution document: content, fixed pagination, resolution code (SHA-256) and page QR codes.

The Gram Sabha resolution follows MoRD's "v4 Final template of Gram Sabha" (19 Nov 2026):
header lines, A. Resolution, B. Summary of VGPP, C. Certification, D. Attendance, Annexure-A (annual plan works)
and Annexure-B (perspective plan works).
The Block resolution follows MoRD's Block Panchayat template ("block res temp-2"): the Block's own works in
Annexure-A1/B1, and the works of the Gram Sabha resolutions of all Panchayats in the Block, unchanged, in
Annexure-A2/B2 (the template labels the last annexure "B1" a second time; it is B2 here).
"""
import hashlib
import json
import math
from datetime import timezone as dt_tz
from zoneinfo import ZoneInfo

import segno

from . import masters

IST = ZoneInfo("Asia/Kolkata")
QR_VERSION = 1

ACT = "Under Viksit Bharat \u2013 Guarantee for Rozgar and Ajeevika Mission, Gramin (VB\u2013G RAM G) Act, 2025"

TEMPLATES = {
    "gp": {
        "id": "MoRD Gram Sabha template v4",
        "title": "GRAM SABHA RESOLUTION",
        "subtitle": "Approval of Viksit Gram Panchayat Plan (VGPP)",
        "act": ACT,
        "para": [
            "The Gram Sabha hereby APPROVES the Viksit Gram Panchayat Plan (VGPP) of {unit} Gram Panchayat for the year(s) {fy} "
            "as placed before it. The details of works are listed in Annexure-A of this resolution.",
            "This Gram Sabha confirms that the VGPP has been prepared on a saturation basis, after considering identified development gaps, "
            "demand for works, local priorities and available resources, and reflects the genuine needs of all sections of the village community.",
            "This Gram Sabha authorises the Gram Panchayat to upload this resolution, along with the approved list of works, on the Yuktdhara "
            "Planning Portal and to submit the finalised VGPP electronically to the Block level for consolidation.",
            "This Gram Sabha further resolves to remain engaged in the periodic review, monitoring, and social audit of the implementation of "
            "the approved VGPP, and in assessing the outcomes achieved through the planned interventions.",
        ],
        "cert": "It is certified that the above resolution was passed in the Gram Sabha meeting held on ____________ at ____________ (venue), "
                "and that the meeting was conducted after due public notice and with the requisite quorum as prescribed under the State Panchayati Raj Act.",
        "signatories": [["Panchayat Secretary", "(Recording Officer)"], ["Sarpanch / President", "Gram Panchayat"]],
        "meeting": "Gram Sabha",
    },
    # MoRD Block Panchayat template ("block res temp-2")
    "block": {
        "id": "MoRD Block Panchayat template (block res temp-2)",
        "title": "BLOCK PANCHAYAT RESOLUTION",
        "subtitle": "Approval of Viksit Gram Panchayat Plan (VGPP)",
        "act": ACT,
        "para": [
            "The Block Panchayat Samiti hereby APPROVES the Block-level works proposed for {unit} Block for the year(s) {fy} as placed before it. "
            "The details of these Block-level works are listed in Annexure-A1 (Annual Plan) and Annexure-B1 (Perspective Plan) of this resolution.",
            "The Block Panchayat Samiti hereby CONSOLIDATES AND AGGREGATES the Viksit Gram Panchayat Plans (VGPPs) approved by the respective "
            "Gram Sabhas across the Block without any alteration or modification of the works approved at the Gram Panchayat level. The aggregated "
            "summary of Gram Panchayat works is enclosed in Annexure-A2 (Annual Plan) and Annexure-B2 (Perspective Plan).",
            "The Block Panchayat Samiti confirms that the Block-level plan has been prepared on a saturation basis, addressing inter-village "
            "development gaps, block-level priorities, and available resources in alignment with the guidelines of the Act.",
            "The Block Panchayat Samiti authorises the Block Development Officer (BDO) / Executive Officer to upload this resolution, along with "
            "the approved Block-level works and the aggregated Gram Panchayat plans, onto the VGPP Portal, and to submit the consolidated Plan "
            "electronically to the District Panchayat (Zilla Parishad) for further consolidation.",
            "The Block Panchayat Samiti resolves to conduct periodic reviews and monitoring of the implementation of the approved Block-level "
            "works, and to facilitate the transmission of relevant records to the respective Gram Sabhas for social audit purposes.",
        ],
        "cert": "It is certified that the above resolution was passed in the Block Panchayat Samiti meeting held on ____________ at ____________ (venue), "
                "and that the meeting was convened after due notice and with the requisite quorum as prescribed under the State Panchayati Raj Act.",
        "signatories": [["Block Development Officer / Executive Officer", ""], ["Chairperson / Pramukh / President", "Block Panchayat Samiti"]],
        "meeting": "Block Panchayat Samiti",
        "summary_note": "Includes both Block-level approved works and aggregated GP-level approved works.",
    },
    # District Panchayat (Zilla Parishad) resolution: provisional, in the structure of the Block template,
    # until MoRD issues the official District template.
    "district": {
        "id": "District Panchayat resolution (provisional, Block template structure)",
        "title": "DISTRICT PANCHAYAT RESOLUTION",
        "subtitle": "Approval of Viksit Gram Panchayat Plan (VGPP)",
        "act": ACT,
        "para": [
            "The District Panchayat (Zilla Parishad) hereby APPROVES the District-level works proposed for {unit} District for the year(s) {fy} as placed before it. "
            "The details of these District-level works are listed in Annexure-A1 (Annual Plan) and Annexure-B1 (Perspective Plan) of this resolution.",
            "The District Panchayat hereby CONSOLIDATES the Viksit Gram Panchayat Plans approved by the Gram Sabhas of the District without any "
            "alteration of the works approved at the Gram Panchayat level. The aggregated Gram Panchayat works are enclosed in Annexure-A2 and Annexure-B2.",
            "The District Panchayat confirms that the District-level plan has been prepared on a saturation basis, addressing inter-block "
            "development gaps, district-level priorities, and available resources in alignment with the guidelines of the Act.",
            "The District Panchayat authorises the Chief Executive Officer to upload this resolution, with the approved District-level works and the "
            "aggregated plans, onto the VGPP Portal.",
        ],
        "cert": "It is certified that the above resolution was passed in the District Panchayat meeting held on ____________ at ____________ (venue), "
                "and that the meeting was convened after due notice and with the requisite quorum as prescribed under the State Panchayati Raj Act.",
        "signatories": [["Chief Executive Officer", "District Panchayat"], ["Chairperson / Adhyaksha", "District Panchayat"]],
        "meeting": "District Panchayat",
        "summary_note": "Includes both District-level approved works and aggregated GP-level approved works.",
    },
}

# Thematic domains: (key, name in "B. Summary of VGPP", name in the Annexures) exactly as in the v4 template.
THEMES = [
    ("water", "Water Security (incl. minimum threshold as per Aquifer/Block category)", "Water Security through Water Related Works"),
    ("infra", "Core Rural Infrastructure", "Core Rural Infrastructure"),
    ("live", "Rural Livelihoods", "Livelihood-Related Infrastructure"),
    ("dis", "Special Works for Mitigation of Extreme Weather Events", "Works for the Mitigation of Extreme Weather Events"),
]
ANNEX_THEME = {k: a for k, _, a in THEMES}
ANNEX_KEY = {a: k for k, _, a in THEMES}
THEME_BY_CAT = {"Category 1": "water", "Category 2": "infra", "Category 3": "live", "Category 4": "dis"}
UNIT_LABEL = {"No.": "No.", "Hectare": "Hectare", "Meters": "Metres", " Meters": "Metres", "cum": "Cubic metres", "Kilometers": "Km", "Plants": "Plants"}
RM_WORDS = ("repair", "renovation", "rejuvenation", "restoration", "desilting", "maintenance", "strengthening", "reclamation")

ROWS_PER_PAGE = 860  # height available for annexures on one A4 page, in layout units (about px at 96 dpi)
HEAD_UNITS = 130     # annexure heading + the five-line column header
LINE_UNITS, ROW_PAD = 15, 12
ATTENDANCE_ROWS = 6


def theme_key(cat):
    return THEME_BY_CAT.get((cat or "")[:10], "water")


def fmt_qty(q):
    try:
        q = float(q)
    except (TypeError, ValueError):
        return str(q or "")
    return f"{q:,.0f}" if q == int(q) else f"{q:,.2f}"


def _location(w):
    if w.get("lat") is not None and w.get("lng") is not None:
        return f"{float(w['lat']):.5f}, {float(w['lng']):.5f}"
    if w.get("line"):
        return f"Line, {len(w['line'])} points"
    if w.get("area"):
        return f"Area, {len(w['area'])} points"
    return "Not plotted"


def _cost(w):
    est = w.get("est") if isinstance(w.get("est"), dict) else None
    try:
        return float(est["total"]) if est and est.get("total") is not None else None
    except (TypeError, ValueError):
        return None


def fmt_inr(v, sign=True):
    """Indian digit grouping, with the rupee sign unless the column heading already says (₹): ₹ 12,34,567."""
    n = int(round(v))
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        s = head + "," + tail
    return ("-" if n < 0 else "") + ("\u20b9 " if sign else "") + s


def _spend(works):
    """Total estimated expenditure of the works that have a DoRD model estimate (the heading says (₹))."""
    known = [c for c in (_cost(w) for w in works) if c is not None]
    return fmt_inr(sum(known), sign=False) if known else "—"


def _spend_note(works):
    n = len(works)
    have = sum(1 for w in works if _cost(w) is not None)
    if not n or not have:
        return "Expenditure is left blank until DoRD model estimates are available for these works."
    if have == n:
        return "Expenditure is the total of the DoRD model estimates of the works."
    return (f"Expenditure is the total of the DoRD model estimates of the works. {n - have} of {n} works have no "
            "model estimate yet and are not included.")


def work_category(name):
    """New construction or repair & maintenance (R&M), from the permissible work's name."""
    return "R&M" if str(name or "").strip().lower().startswith(RM_WORDS) else "New"


def _row(w, priority=None):
    cat = masters.catalogue_by_id().get(w.get("cid"), {})
    gp = masters.panchayat(w["gp"]) if w.get("gp") else None
    return {
        "id": w.get("id"),  # the work's id in the plan (links the annexure row to NRIS work IDs)
        "theme": ANNEX_THEME[theme_key(w.get("cat") or cat.get("cat"))],
        "category": work_category(w.get("name")),
        "priority": priority,
        "work": str(w.get("name", ""))[:200],
        "local": str(w.get("local") or "")[:120],
        "gp": gp["name"] if gp else "",
        "qty": f"{fmt_qty(w.get('qty'))} {UNIT_LABEL.get(w.get('unit'), w.get('unit') or '')}".strip(),
        "type": cat.get("type", ""),
        "cost": fmt_inr(_cost(w), sign=False) if _cost(w) is not None else "—",  # heading says (₹)  # DoRD model estimate, when one covers the work
        "persondays": (w.get("est") or {}).get("persondays"),
        "location": _location(w),
        "geom": _geom(w),  # plotted shape, for the Map tab and the A0 map sheet
        "cid": w.get("cid"),  # catalogue id and raw quantity (cost comes only from the saved DoRD estimate)
        "qty_n": w.get("qty"),
    }


def _geom(w):
    """The work's plotted geometry (point, line or area), kept in the approved snapshot so the
    resolution map always shows exactly the works that were approved."""
    def pts(v):
        try:
            return [[round(float(a), 6), round(float(b), 6)] for a, b in v][:2000]
        except (TypeError, ValueError):
            return None
    if w.get("lat") is not None and w.get("lng") is not None:
        try:
            return {"type": "point", "coords": [round(float(w["lat"]), 6), round(float(w["lng"]), 6)]}
        except (TypeError, ValueError):
            return None
    if w.get("line"):
        c = pts(w["line"])
        return {"type": "line", "coords": c} if c else None
    if w.get("area"):
        c = pts(w["area"])
        return {"type": "area", "coords": c} if c else None
    return None


def plan_rows(plan):
    by_id = {w.get("id"): w for w in plan.works}
    annual = [by_id[i] for i in plan.annual_order if i in by_id]
    annual_ids = {w["id"] for w in annual}
    persp_only = [w for w in plan.works if w.get("id") not in annual_ids]
    return annual, persp_only


def _units(row):
    """Height of one annexure row: the tallest of its wrapped cells (theme, work and local name, quantity)."""
    gp = 14 if row.get("gp") else 0
    lines = max(math.ceil(len(row.get("theme", "")) / 15),
                math.ceil((len(row["work"]) + len(row["local"]) + 3) / (40 - gp)),
                math.ceil(len(row.get("qty", "")) / 10), 1)
    return ROW_PAD + LINE_UNITS * lines


def paginate(annex_a, annex_b, extra=()):
    """Fixed pagination. Page 1 carries the resolution; annexures follow with repeated headings.
    A table row is never split across pages. extra: more (key, rows) annexures (Block: A2, B2)."""
    pages = [{"sections": [{"kind": "resolution"}]}]
    cur, used = [], 0
    for key, rows in (("A", annex_a), ("B", annex_b), *extra):
        idx = 0
        first = True
        while first or idx < len(rows):
            need_head = HEAD_UNITS
            first_row = _units(rows[idx]) if idx < len(rows) else ROW_PAD + LINE_UNITS
            if used + need_head + first_row > ROWS_PER_PAGE and cur:
                pages.append({"sections": cur})
                cur, used = [], 0
            start, used = idx, used + need_head
            if not rows:
                used += ROW_PAD + LINE_UNITS
            while idx < len(rows) and used + _units(rows[idx]) <= ROWS_PER_PAGE:
                used += _units(rows[idx])
                idx += 1
            cur.append({"kind": "annex", "annex": key, "start": start, "end": idx, "cont": not first})
            first = False
            if idx < len(rows):
                pages.append({"sections": cur})
                cur, used = [], 0
    if cur:
        pages.append({"sections": cur})
    for i, p in enumerate(pages, 1):
        p["p"] = i
    return pages


def _annex_titles(level, unit, fy):
    if level == "district":
        return {"A": f"Annexure-A1: List of Approved Annual Plan Works for FY ({fy}) \u2013 {unit} District",
                "B": f"Annexure-B1: List of Approved Perspective Plan Works [VGPP] \u2013 {unit} District",
                "A2": f"Annexure-A2: List of Approved Annual Plan Works for FY ({fy}) \u2013 All Gram Panchayats in {unit} District",
                "B2": f"Annexure-B2: List of Approved Perspective Plan Works [VGPP] \u2013 All Gram Panchayats in {unit} District"}
    if level != "block":
        return {"A": f"Annexure-A: List of Approved Annual Plan Works for FY ({fy})", "B": "Annexure-B: List of Approved Perspective Plan Works [VGPP]"}
    return {"A": f"Annexure-A1: List of Approved Annual Plan Works for FY ({fy}) \u2013 {unit} Block",
            "B": f"Annexure-B1: List of Approved Perspective Plan Works [VGPP] \u2013 {unit} Block",
            "A2": f"Annexure-A2: List of Approved Annual Plan Works for FY ({fy}) \u2013 All Gram Panchayats in {unit} Block",
            "B2": f"Annexure-B2: List of Approved Perspective Plan Works [VGPP] \u2013 All Gram Panchayats in {unit} Block"}


def _gp_annexes(plan):
    """Annexure-A2/B2 of the Block resolution: the works of each Panchayat's Gram Sabha resolution for the same
    year, taken unchanged from its approved (frozen) document. Panchayats without an approved resolution are left out."""
    from .models import Resolution
    a2, b2 = [], []
    if len(plan.unit_code) == 10:  # a resolution made for one Panchayat carries that Panchayat's works
        gps = [{"code": plan.unit_code, "name": (masters.location("gp", plan.unit_code) or {}).get("gp", {}).get("name", plan.unit_code)}]
    elif plan.level == "district":
        gps = masters.district_panchayats(plan.unit_code)
    else:
        gps = masters.panchayats(plan.unit_code)
    for p in gps:
        res = (Resolution.objects.filter(level="gp", unit_code=p["code"], fy=plan.fy).exclude(status=Resolution.DRAFT)
               .exclude(snapshot=None).order_by("-approved_at").first())
        if not res:
            continue
        keep = lambda r: {k: v for k, v in r.items() if k != "geom"} | {"gp": p["name"], "scheme": r.get("scheme", ""), "agency": r.get("agency", "")}
        a2 += [keep(r) for r in res.snapshot.get("annex_a") or []]
        b2 += [keep(r) for r in res.snapshot.get("annex_b") or []]
    return a2, b2


def _as_work(row):
    """An annexure row as a work for the summary (its saved DoRD estimate, if any)."""
    try:
        c = float(str(row.get("cost", "")).replace(",", "").replace("\u20b9", "").strip())
    except ValueError:
        return {}
    return {"est": {"total": c}}


def build(plan, res, approved=False):
    """Content of the resolution, in the shape the browser renders (on screen and for printing)."""
    tpl = TEMPLATES[plan.level]
    loc = masters.location(plan.level, plan.unit_code)
    unit_name = loc["gp"]["name"] if plan.level == "gp" else loc["district"]["name"] if plan.level == "district" else loc["block"]["name"]
    annual, persp_only = plan_rows(plan)
    a_rows = [_row(w, i) for i, w in enumerate(annual, 1)]
    b_rows = [_row(w) for w in persp_only]
    a2_rows, b2_rows = _gp_annexes(plan) if plan.level in ("block", "district") else ([], [])
    persp = [(theme_key(w.get("cat")), w) for w in plan.works] + [(ANNEX_KEY.get(r.get("theme")), _as_work(r)) for r in a2_rows + b2_rows]
    annual_k = [(theme_key(w.get("cat")), w) for w in annual] + [(ANNEX_KEY.get(r.get("theme")), _as_work(r)) for r in a2_rows]
    summary = []
    for key, name, _ in THEMES:  # all four domains are listed, as in the template
        pw = [w for k, w in persp if k == key]
        aw = [w for k, w in annual_k if k == key]
        summary.append({"theme": name, "perspective": len(pw), "annual": len(aw), "exp_perspective": _spend(pw), "exp_annual": _spend(aw),
                        "expenditure": _spend(pw)})
    all_p, all_a = [w for _, w in persp], [w for _, w in annual_k]
    summary.append({"theme": "Total", "perspective": len(all_p), "annual": len(all_a),
                    "exp_perspective": _spend(all_p), "exp_annual": _spend(all_a), "expenditure": _spend(all_p)})
    header = ([["GRAM PANCHAYAT", loc["gp"]["name"]]] if loc.get("gp") else []) + \
             ([["BLOCK", loc["block"]["name"]]] if plan.level != "district" or loc.get("gp") else []) + [["DISTRICT", loc["district"]["name"]]]
    unit_line = (f"Gram Panchayat: {loc['gp']['name']} · Block: {loc['block']['name']} · District: {loc['district']['name']} · {loc['state']['name']}"
                 if plan.level == "gp" else f"District Panchayat: {loc['district']['name']}" + (f" · for Gram Panchayat: {loc['gp']['name']} ({loc['block']['name']} block)" if loc.get("gp") else "")
                      + f" · {loc['state']['name']}" if plan.level == "district"
                 else f"Block Panchayat: {loc['block']['name']}"
                      + (f" · for Gram Panchayat: {loc['gp']['name']}" if loc.get("gp") else "")
                      + f" · District: {loc['district']['name']} · {loc['state']['name']}")
    return {
        "level": plan.level,
        "template": tpl["id"],
        "title": tpl["title"],
        "v": 4,  # layout of MoRD's Gram Sabha template v4
        "subtitle": tpl["subtitle"],
        "act": tpl["act"],
        "header": header,
        "unit_line": unit_line,
        "fy": plan.fy,
        "res_id": res.res_id,
        "paragraphs": [p.format(unit=unit_name, fy=plan.fy) for p in tpl["para"]],
        "certification": tpl["cert"],
        "signatories": tpl["signatories"],
        "meeting": tpl["meeting"],
        "attendance_rows": ATTENDANCE_ROWS,
        "summary": summary,
        "summary_head": tpl.get("summary_note", ""),
        "summary_note": _spend_note(all_p),
        "annex_a": a_rows,
        "annex_b": b_rows,
        "annex_a2": a2_rows,
        "annex_b2": b2_rows,
        "annex_titles": _annex_titles(plan.level, unit_name, plan.fy),
        "show_gp_column": False,  # the Panchayat is shown under the work's name
        "work_count": len(annual),
        "location": {k: v for k, v in loc.items()},
        "pages": paginate(a_rows, b_rows, (("A2", a2_rows), ("B2", b2_rows)) if plan.level in ("block", "district") else ()),
        "approved": approved,
    }


# ---------------- resolution code (spec 8.1 - 8.3) ----------------

def utc_stamp(dt):
    """YYYY-MM-DDTHH:mm:ss.ffffffZ in UTC with exactly six fractional digits."""
    return dt.astimezone(dt_tz.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def hash_input(loc, approved_ts, work_count):
    values = [loc["state"]["code"], loc["district"]["code"], loc["block"]["code"],
              loc["gp"]["code"] if loc.get("gp") else "",  # block-level resolutions have no Panchayat
              approved_ts, int(work_count)]
    # Compact JSON, UTF-8 characters written directly, no BOM, no trailing newline.
    return json.dumps(values, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def resolution_code(loc, approved_ts, work_count):
    return hashlib.sha256(hash_input(loc, approved_ts, work_count)).hexdigest()


# ---------------- page QR codes (spec 8.4) ----------------

def qr_payload(code, page, total):
    return json.dumps({"v": QR_VERSION, "rc": code, "p": page, "n": total}, separators=(",", ":"))


def qr_svg_data_uri(payload):
    return segno.make(payload, error="m", micro=False).svg_data_uri(scale=4, border=2, dark="#000", light="#fff")


def ist_display(dt):
    return dt.astimezone(IST).strftime("%d %b %Y, %H:%M IST") if dt else ""
