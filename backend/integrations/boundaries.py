"""Boundaries kept in our database (GeoJSON). Used by /api/maps/boundaries and the loader commands."""
import json

from django.conf import settings
from django.db import transaction

from .models import Boundary


def _points(geom):
    t, c = geom.get("type"), geom.get("coordinates") or []
    if t == "Polygon":
        return [p for ring in c for p in ring]
    if t == "MultiPolygon":
        return [p for poly in c for ring in poly for p in ring]
    if t in ("LineString", "MultiPoint"):
        return list(c)
    if t == "MultiLineString":
        return [p for line in c for p in line]
    if t == "Point":
        return [c]
    return []


def bbox(geom):
    pts = [(float(p[0]), float(p[1])) for p in _points(geom) if len(p) >= 2]
    if not pts:
        raise ValueError("geometry has no coordinates")
    lngs, lats = [p[0] for p in pts], [p[1] for p in pts]
    if not (6 <= min(lats) and max(lats) <= 38 and 68 <= min(lngs) and max(lngs) <= 98):
        raise ValueError("coordinates are not lng/lat inside India (expected GeoJSON in EPSG:4326)")
    return min(lats), min(lngs), max(lats), max(lngs)


def save(kind, code, name, geom, parent="", source="", props=None):
    s, w, n, e = bbox(geom)
    Boundary.objects.update_or_create(kind=kind, code=str(code)[:40], defaults=dict(
        name=str(name or "")[:200], parent_code=str(parent or "")[:40], source=source[:60], geometry=geom,
        south=s, west=w, north=n, east=e, props=props or {}))


def load_geojson(fc, kind, code_field, name_field="", parent_field="", parent="", source=""):
    """Save every feature of a FeatureCollection. Returns (saved, skipped reasons)."""
    saved, skipped = 0, []
    with transaction.atomic():
        for i, f in enumerate(fc.get("features") or []):
            p, g = f.get("properties") or {}, f.get("geometry") or {}
            code = p.get(code_field) if code_field else None
            if code in (None, "") or g.get("type") not in ("Polygon", "MultiPolygon"):
                skipped.append(f"feature {i}: no {code_field} or not a polygon")
                continue
            try:
                save(kind, code, p.get(name_field, "") if name_field else "", g,
                     p.get(parent_field, parent) if parent_field else parent, source,
                     {k: v for k, v in p.items() if isinstance(v, (str, int, float, bool)) or v is None})
                saved += 1
            except ValueError as e:
                skipped.append(f"feature {i} ({code}): {e}")
    return saved, skipped


def load_builtin():
    """The GP boundary the MVP ships with (Sureli), so the table is never empty."""
    d = json.loads((settings.DATA_DIR / "sureli.json").read_text(encoding="utf-8"))
    ring = [[lng, lat] for lat, lng in d["boundary"]]
    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])
    save("gp", "3310014060", "Sureli", {"type": "Polygon", "coordinates": [ring]}, parent="3310014", source="VGPP sample (Bhoogram)")


def feature(b, with_geometry=True):
    return {"type": "Feature", "geometry": b.geometry if with_geometry else None,
            "properties": {"kind": b.kind, "code": b.code, "name": b.name, "parent_code": b.parent_code, "source": b.source,
                           "bbox": [b.west, b.south, b.east, b.north]}}


def _in_ring(lng, lat, ring):
    inside = False
    for i in range(len(ring)):
        x1, y1 = ring[i - 1][0], ring[i - 1][1]
        x2, y2 = ring[i][0], ring[i][1]
        if (y2 > lat) != (y1 > lat) and lng < (x1 - x2) * (lat - y2) / ((y1 - y2) or 1e-12) + x2:
            inside = not inside
    return inside


def contains(geom, lng, lat):
    """True when the point (lng, lat) lies inside a GeoJSON Polygon or MultiPolygon (holes respected)."""
    polys = [geom.get("coordinates") or []] if geom.get("type") == "Polygon" else geom.get("coordinates") or []
    for rings in polys:
        if rings and _in_ring(lng, lat, rings[0]) and not any(_in_ring(lng, lat, h) for h in rings[1:]):
            return True
    return False


def gp_contains(gp_code, lng, lat):
    """None when the Panchayat has no boundary in our database (the check is then skipped)."""
    b = Boundary.objects.filter(kind="gp", code=gp_code).first()
    return contains(b.geometry, lng, lat) if b else None


def _cross(a, b, c, d):
    """True when segment a-b properly crosses segment c-d (points are (x, y))."""
    def o(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return (v > 1e-15) - (v < -1e-15)
    return o(a, b, c) * o(a, b, d) < 0 and o(c, d, a) * o(c, d, b) < 0


def shape_within(geom, pts):
    """True when a work's shape (points as (lng, lat): one point, a line, or a polygon ring) lies inside the
    boundary geometry: every corner inside AND no edge crossing the boundary."""
    if not all(contains(geom, x, y) for x, y in pts):
        return False
    if len(pts) < 2:
        return True
    polys = [geom.get("coordinates") or []] if geom.get("type") == "Polygon" else geom.get("coordinates") or []
    edges = [(r[i - 1], r[i]) for rings in polys for r in rings for i in range(1, len(r))]
    segs = list(zip(pts, pts[1:]))
    if len(pts) >= 3 and pts[0] != pts[-1]:
        segs.append((pts[-1], pts[0]))
    return not any(_cross(s[0], s[1], e[0], e[1]) for s in segs for e in edges)


def gp_shape_within(gp_code, pts):
    """None when the Panchayat has no boundary in our database (the check is then skipped)."""
    b = Boundary.objects.filter(kind="gp", code=gp_code).first()
    return shape_within(b.geometry, pts) if b else None


def area_m2(pts):
    """Approximate area (m²) of a small polygon given as (lng, lat) corners."""
    import math
    if len(pts) < 3:
        return 0.0
    lat0 = math.radians(sum(p[1] for p in pts) / len(pts))
    xy = [(math.radians(p[0]) * 6371000 * math.cos(lat0), math.radians(p[1]) * 6371000) for p in pts]
    return abs(sum(xy[i - 1][0] * xy[i][1] - xy[i][0] * xy[i - 1][1] for i in range(len(xy)))) / 2
