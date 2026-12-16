"""A0 map sheet as a PDF, made on the server for every stage (Phase 4, Nov 2026).

One sheet layout for all stages: title block, map (satellite imagery when the imagery service answers, the GP
boundary, works with names and priority numbers), legend, works list, scale bar, north arrow and footer.
A0 landscape = 1189 x 841 mm, drawn at 96 dpi. The layout is provisional until MoRD shares its official format.

Views: assets (Step 1/3), plan (Step 4: every work of the plan), annual (Step 5: annual works numbered, the rest
greyed), resolution (approved snapshot with any corrections; used by the approval and review pages).
"""
import io
import json
import math
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from ninja.errors import HttpError
from PIL import Image, ImageDraw, ImageFont

from . import documents, masters
from .api import can_read, check_fy, prof, require, router, unit_name
from .models import LocalAsset, Plan, Resolution

DPI = 96
MM = DPI / 25.4
W, H = round(1189 * MM), round(841 * MM)
THEME = {"water": (22, 135, 203), "infra": (164, 46, 255), "live": (16, 165, 76), "dis": (242, 108, 33)}
THEME_NAME = {"water": "Water Security", "infra": "Rural Infrastructure", "live": "Livelihood Infrastructure", "dis": "Disaster Preparedness"}
ORANGE, GREY, MAGENTA, RED = (232, 119, 46), (150, 162, 174), (208, 24, 220), (217, 48, 37)
NAVY, INK, MUTED = (11, 96, 148), (16, 38, 59), (90, 107, 125)
SAT = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"


def font(size, bold=False):
    for name in (("arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("arial.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def theme_key(text):
    t = str(text or "").lower()
    return "water" if "water" in t or t.startswith("category 1") else "live" if "livelihood" in t or t.startswith("category 3") \
        else "infra" if "infra" in t or t.startswith("category 2") else "dis"


# ---------------------------------------------------------------- web mercator and imagery

def merc(lat, lng, z):
    n = 256 * 2 ** z
    x = (lng + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def _tile(z, x, y):
    from integrations import maps
    path = maps.cache_dir() / "esri" / str(z) / str(x) / f"{y}.jpg"
    if maps._fresh(path):
        return path.read_bytes()
    try:
        body, ctype = maps._fetch(SAT.format(z=z, x=x, y=y), timeout=15)
    except maps.MapError:
        return path.read_bytes() if path.exists() else None
    if not ctype.startswith("image/"):
        return None
    maps._save(path, body)
    return body


def basemap(south, west, north, east, box_w, box_h):
    """Satellite image of the bounding box scaled into box_w x box_h, plus the projection. None imagery = unavailable."""
    z = 18
    while z > 5:
        x0, y0 = merc(north, west, z)
        x1, y1 = merc(south, east, z)
        if (x1 - x0) <= box_w * 1.15 and (y1 - y0) <= box_h * 1.15:
            break
        z -= 1
    x0, y0 = merc(north, west, z)
    x1, y1 = merc(south, east, z)
    scale = min(box_w / max(1, x1 - x0), box_h / max(1, y1 - y0))
    # centre the box: widen the extent to the box's shape
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hw, hh = box_w / scale / 2, box_h / scale / 2
    x0, x1, y0, y1 = cx - hw, cx + hw, cy - hh, cy + hh
    tx0, ty0, tx1, ty1 = int(x0 // 256), int(y0 // 256), int(x1 // 256), int(y1 // 256)
    tiles = [(x, y) for x in range(tx0, tx1 + 1) for y in range(ty0, ty1 + 1)]
    img, ok = None, 0
    if len(tiles) <= 400:
        with ThreadPoolExecutor(max_workers=8) as ex:
            bodies = list(ex.map(lambda t: _tile(z, t[0], t[1]), tiles))
        mosaic = Image.new("RGB", ((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256), (226, 232, 238))
        for (x, y), b in zip(tiles, bodies):
            if b:
                try:
                    mosaic.paste(Image.open(io.BytesIO(b)).convert("RGB"), ((x - tx0) * 256, (y - ty0) * 256))
                    ok += 1
                except OSError:
                    pass
        if ok:
            crop = mosaic.crop((round(x0 - tx0 * 256), round(y0 - ty0 * 256), round(x1 - tx0 * 256), round(y1 - ty0 * 256)))
            img = crop.resize((box_w, box_h), Image.LANCZOS)

    def project(lat, lng):
        px, py = merc(lat, lng, z)
        return (px - x0) * scale, (py - y0) * scale
    m_per_px = 156543.03392 * math.cos(math.radians((south + north) / 2)) / (2 ** z) / scale
    return img, project, m_per_px, ok, len(tiles)


# ---------------------------------------------------------------- what goes on the sheet

def gp_boundary(gp_code):
    from integrations.models import Boundary
    b = Boundary.objects.filter(kind="gp", code=gp_code).first()
    if b:
        polys = [b.geometry["coordinates"]] if b.geometry.get("type") == "Polygon" else b.geometry.get("coordinates") or []
        return [[(p[1], p[0]) for p in rings[0]] for rings in polys]
    return []


def gp_assets(gp_code):
    """Existing assets from the APIs (NRIS, eGramSwaraj) and those added by the Panchayat; never sample data."""
    from integrations.api import place_assets
    return [(a["lat"], a["lng"], a["theme"]) for a in place_assets(gp_code)]


def plan_works(plan, annual_only_numbers, gp_code=None):
    """(geom, label, colour, priority) for each plotted work of a plan (of one Panchayat for a Block/District plan)."""
    order = plan.annual_order or []
    out = []
    for w in plan.works or []:
        if gp_code and plan.level != "gp" and w.get("gp") != gp_code:
            continue
        g = documents._geom(w)
        if not g:
            continue
        pr = order.index(w["id"]) + 1 if w.get("id") in order else None
        if annual_only_numbers and not pr:
            out.append((g, w.get("local") or w.get("name"), GREY, None))
        else:
            out.append((g, w.get("local") or w.get("name"), ORANGE if annual_only_numbers else THEME[theme_key(w.get("cat"))], pr))
    return out


def resolution_works(res):
    from .flow import annual_rows
    out = [(r["geom"], r.get("local") or r.get("work"), ORANGE, i) for i, r in enumerate(annual_rows(res), 1) if r.get("geom")]
    out += [(r["geom"], r.get("local") or r.get("work"), GREY, None) for r in (res.snapshot or {}).get("annex_b", []) if r.get("geom")]
    return out


# ---------------------------------------------------------------- drawing

def text_box(d, xy, text, f, fill=INK, bg=(255, 255, 255, 225), pad=6):
    x, y = xy
    l, t, r, b = d.textbbox((x, y), text, font=f)
    d.rectangle((l - pad, t - pad, r + pad, b + pad), fill=bg)
    d.text((x, y), text, font=f, fill=fill)


def nice(m):
    for v in (10, 20, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000):
        if v >= m:
            return v
    return 20000


def render(title, subtitle, stage, works, boundary, assets, ref, note="", qr=None):
    page = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(page)
    mg = round(15 * MM)
    head_h, foot_h, side_w = round(34 * MM), round(16 * MM), round(250 * MM)
    # title block
    d.rectangle((mg, mg, W - mg, mg + head_h), fill=(238, 244, 248), outline=NAVY, width=4)
    d.text((mg + 30, mg + 18), "Viksit Gram Panchayat Plan (VGPP) · Ministry of Rural Development", font=font(40, True), fill=NAVY)
    d.text((mg + 30, mg + 72), title, font=font(54, True), fill=INK)
    d.text((W - mg - 30, mg + 24), stage, font=font(44, True), fill=ORANGE, anchor="ra")
    d.text((W - mg - 30, mg + 84), subtitle, font=font(32), fill=MUTED, anchor="ra")
    # map area
    mx0, my0 = mg, mg + head_h + 20
    mx1, my1 = W - mg - side_w - 20, H - mg - foot_h - 20
    bw, bh = mx1 - mx0, my1 - my0
    pts = [p for ring in boundary for p in ring] + [tuple(c) for g, *_ in works for c in ([g["coords"]] if g["type"] == "point" else g["coords"])]
    if not pts:
        raise HttpError(404, "Nothing is mapped for this sheet yet.")
    lats, lngs = [p[0] for p in pts], [p[1] for p in pts]
    padlat, padlng = (max(lats) - min(lats)) * .06 + 1e-4, (max(lngs) - min(lngs)) * .06 + 1e-4
    img, proj, m_px, ok, n_tiles = basemap(min(lats) - padlat, min(lngs) - padlng, max(lats) + padlat, max(lngs) + padlng, bw, bh)
    layer = Image.new("RGBA", (bw, bh), (226, 232, 238, 255) if img is None else (0, 0, 0, 0))
    if img is not None:
        layer.paste(img.convert("RGBA"), (0, 0))
    ov = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    o = ImageDraw.Draw(ov)
    for ring in boundary:
        o.line([proj(*p) for p in ring] + [proj(*ring[0])], fill=MAGENTA + (255,), width=7, joint="curve")
    for lat, lng, k in assets:
        x, y = proj(lat, lng)
        o.ellipse((x - 7, y - 7, x + 7, y + 7), fill=THEME[k] + (230,), outline=(255, 255, 255, 255), width=2)
    labels = []
    for g, label, col, pr in sorted(works, key=lambda w: w[3] is not None):
        if g["type"] == "point":
            x, y = proj(*g["coords"])
            o.ellipse((x - 16, y - 16, x + 16, y + 16), fill=col + (255,), outline=(255, 255, 255, 255), width=4)
            at = (x + 22, y - 16)
        elif g["type"] == "line":
            xy = [proj(*c) for c in g["coords"]]
            o.line(xy, fill=col + (255,), width=10, joint="curve")
            at = (xy[len(xy) // 2][0] + 14, xy[len(xy) // 2][1] - 16)
        else:
            xy = [proj(*c) for c in g["coords"]]
            o.polygon(xy, fill=col + (70,), outline=col + (255,), width=6)
            at = (sum(p[0] for p in xy) / len(xy), sum(p[1] for p in xy) / len(xy))
        if col != GREY or len(works) < 40:
            labels.append((at, (f"#{pr} " if pr else "") + str(label)[:60], col != GREY))
    for at, t, strong in labels:
        text_box(o, at, t, font(30 if strong else 24, strong), fill=INK if strong else MUTED)
    layer = Image.alpha_composite(layer, ov)
    page.paste(layer.convert("RGB"), (mx0, my0))
    d.rectangle((mx0, my0, mx1, my1), outline=INK, width=3)
    # north arrow and scale bar
    nx, ny = mx1 - 90, my0 + 40
    d.polygon([(nx, ny), (nx - 30, ny + 90), (nx, ny + 70), (nx + 30, ny + 90)], fill=INK)
    d.text((nx, ny + 100), "N", font=font(44, True), fill=INK, anchor="ma")
    length = nice(m_px * bw / 6)
    px = length / m_px
    sx, sy = mx0 + 40, my1 - 60
    d.rectangle((sx - 14, sy - 50, sx + px + 120, sy + 30), fill="white")
    d.rectangle((sx, sy, sx + px / 2, sy + 14), fill=INK)
    d.rectangle((sx + px / 2, sy, sx + px, sy + 14), outline=INK, width=3)
    d.text((sx, sy - 40), "0", font=font(26), fill=INK)
    d.text((sx + px, sy - 40), f"{length / 1000:g} km" if length >= 1000 else f"{length} m", font=font(26), fill=INK, anchor="ma")
    # side panel: legend and works
    sx0 = W - mg - side_w
    d.rectangle((sx0, my0, W - mg, my1), outline=(200, 210, 220), width=3)
    y = my0 + 24
    if qr:  # the resolution's code, so the printed sheet can be matched to its resolution
        import segno
        buf = io.BytesIO()
        segno.make(qr, error="m").save(buf, kind="png", scale=8, border=2)
        q = Image.open(buf).convert("RGB")
        q = q.resize((240, 240), Image.NEAREST)
        page.paste(q, (W - mg - 260, my0 + 20))
        d.text((W - mg - 140, my0 + 266), "Resolution QR", font=font(22), fill=MUTED, anchor="ma")
    d.text((sx0 + 24, y), "Legend", font=font(38, True), fill=INK); y += 60
    entries = [(MAGENTA, "line", "Gram Panchayat boundary")]
    if any(c == ORANGE for _, _, c, _ in works):
        entries.append((ORANGE, "dot", "Annual plan work (#priority)"))
    if any(c == GREY for _, _, c, _ in works):
        entries.append((GREY, "dot", "Perspective plan work"))
    if any(c in THEME.values() for _, _, c, _ in works) or assets:
        entries += [(THEME[k], "dot", THEME_NAME[k] + (" (existing assets)" if assets and not works else "")) for k in THEME]
    for col, kind, label in entries:
        if kind == "line":
            d.line((sx0 + 28, y + 16, sx0 + 78, y + 16), fill=col, width=7)
        else:
            d.ellipse((sx0 + 38, y + 4, sx0 + 64, y + 30), fill=col, outline="white")
        d.text((sx0 + 96, y), label, font=font(28), fill=INK); y += 46
    y += 20
    numbered = sorted([w for w in works if w[3]], key=lambda w: w[3])
    if numbered:
        d.text((sx0 + 24, y), "Annual plan works", font=font(34, True), fill=INK); y += 54
        for g, label, col, pr in numbered:
            if y > my1 - 220:
                d.text((sx0 + 24, y), f"… and {len(numbered) - numbered.index((g, label, col, pr))} more", font=font(26), fill=MUTED)
                break
            d.text((sx0 + 24, y), f"{pr}.", font=font(26, True), fill=ORANGE)
            d.text((sx0 + 76, y), str(label)[:42], font=font(26), fill=INK); y += 40
    d.text((sx0 + 24, my1 - 150), f"Works shown: {len(works)} · existing assets: {len(assets)}", font=font(24), fill=MUTED)
    d.text((sx0 + 24, my1 - 112), "Imagery: Esri World Imagery" if ok else "Satellite imagery not available", font=font(24), fill=MUTED)
    d.text((sx0 + 24, my1 - 74), "Locations are planning estimates, not survey data.", font=font(24), fill=MUTED)
    # footer
    d.text((mg, H - mg - foot_h + 10), f"{ref} · Printed {documents.ist_display(timezone.now())} · A0 landscape 1189 × 841 mm · Provisional layout until the MoRD format is issued",
           font=font(28), fill=MUTED)
    if note:
        d.text((W - mg, H - mg - foot_h + 10), note, font=font(28, True), fill=RED, anchor="ra")
    out = io.BytesIO()
    page.save(out, "PDF", resolution=DPI, quality=88)
    return out.getvalue()


def pdf_response(body, name):
    r = HttpResponse(body, content_type="application/pdf")
    r["Content-Disposition"] = f'inline; filename="{name}"'
    r["Cache-Control"] = "no-store"
    return r


@router.get("/maps-a0/plan/{level}/{unit}/{fy}", tags=["maps"])
def a0_plan(request, level: str, unit: str, fy: str, view: str = "plan", gp: str = ""):
    """A0 sheet of a plan: view = assets (Step 1/3), plan (Step 4) or annual (Step 5)."""
    check_fy(fy)
    require(level in ("gp", "block", "district") and can_read(prof(request), level, unit))
    gp_code = unit if len(unit) == 10 else (gp or "")
    if level != "gp" and not (gp_code and gp_code.startswith(unit)):
        raise HttpError(400, "Choose the Panchayat to print.")
    plan = Plan.objects.filter(level=level, unit_code=unit, fy=fy).first()
    works = [] if view == "assets" or not plan else plan_works(plan, view == "annual", gp_code)
    assets = gp_assets(gp_code) if view in ("assets", "plan") else []
    stage = {"assets": "Available assets", "plan": "VGPP map · perspective plan", "annual": "Annual Action Plan map"}.get(view, "Map")
    who = f"{unit_name('gp', gp_code)} Gram Panchayat" + (f" · {level.title()} works" if level != "gp" else "")
    loc = masters.location("gp", gp_code) or {}
    sub = f"Block {loc.get('block', {}).get('name', '')} · District {loc.get('district', {}).get('name', '')} · {loc.get('state', {}).get('name', '')} · FY {fy.replace('-', '–')}"
    body = render(who, sub, stage, works, gp_boundary(gp_code), assets, f"{level.upper()}/{unit}/{fy}", "DRAFT · not part of an approved resolution")
    return pdf_response(body, f"VGPP-A0-{unit}-{fy}-{view}.pdf")


@router.get("/maps-a0/resolution/{res_id}", tags=["maps"])
def a0_resolution(request, res_id: int):
    """A0 sheet of an approved resolution: the frozen works, with corrections sent after a return."""
    res = Resolution.objects.filter(pk=res_id, deleted_at__isnull=True).first()
    if not res or not res.snapshot:
        raise HttpError(404, "The resolution is not approved yet.")
    require(can_read(prof(request), res.level, res.unit_code))
    gp_code = res.unit_code if len(res.unit_code) == 10 else ""
    loc = masters.location(res.level, res.unit_code) or {}
    title = f"{unit_name(res.level, res.unit_code)} {'Gram Panchayat' if res.level == 'gp' else 'Block'} · Resolution {res.res_id}"
    sub = f"Block {loc.get('block', {}).get('name', '')} · District {loc.get('district', {}).get('name', '')} · FY {res.fy.replace('-', '–')} · {res.status}"
    revised = any((c or {}).get("rev") for c in (res.corrections or {}).values())
    body = render(title, sub, "Gram Sabha resolution map" if res.level == "gp" else "Block resolution map", resolution_works(res),
                  gp_boundary(gp_code) if gp_code else [], [], f"{res.res_id} · code {str(res.code or '')[:16]}…",
                  "Includes corrections made after a return" if revised else "",
                  qr=json.dumps({"v": 1, "rc": res.code, "map": "A0"}, separators=(",", ":")) if res.code else None)
    return pdf_response(body, f"VGPP-A0-{res.res_id}.pdf")
