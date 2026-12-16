"""Map routes: cached tiles, legends and "what is here" for the Bhuvan / India-WRIS layers, and boundaries.
Mounted at /api/maps/. Signed-in users only."""
from typing import Optional

from django.http import HttpResponse
from ninja import Router
from ninja.errors import HttpError
from ninja.security import django_auth

from . import boundaries, maps
from .models import Boundary

router = Router(auth=django_auth, tags=["maps"])


def _png(body, state="", max_age=86400):
    r = HttpResponse(body, content_type="image/png")
    r["Cache-Control"] = f"private, max-age={max_age}"
    r["X-Content-Type-Options"] = "nosniff"
    if state:
        r["X-Map-Cache"] = state
    return r


@router.get("/tiles/{layer}/{z}/{x}/{y}.png")
def map_tile(request, layer: str, z: int, x: int, y: int, gp: Optional[str] = None):
    try:
        body, state = maps.tile(layer, z, x, y, gp=gp)
    except maps.MapError as e:
        raise HttpError(404 if str(e) in ("Unknown layer", "Tile out of range") or "not available" in str(e) else 502, str(e)) from None
    # saved maps may be kept by the browser for 30 days; a stand-in cut from a wider tile only for a few minutes
    return _png(body, state, max_age=300 if state == "scaled" else 30 * 86400)


@router.get("/legend/{layer}.png")
def map_legend(request, layer: str, gp: Optional[str] = None):
    try:
        return _png(maps.legend(layer, gp), max_age=7 * 86400)
    except maps.MapError as e:
        raise HttpError(404 if str(e) == "Unknown layer" or "not available" in str(e) else 502, str(e)) from None


@router.get("/info/{layer}")
def map_info(request, layer: str, lat: float, lng: float, z: int = 16, gp: Optional[str] = None):
    if not (6 <= lat <= 38 and 68 <= lng <= 98):
        raise HttpError(400, "The point is outside India.")
    try:
        return {"properties": maps.info(layer, lat, lng, z, gp=gp)}
    except maps.MapError as e:
        raise HttpError(404 if str(e) == "Unknown layer" or "not available" in str(e) else 502, str(e)) from None


@router.get("/available/{gp}")
def map_available(request, gp: str):
    """Which Bhuvan / India-WRIS layers exist for a Panchayat's state and district (name of the layer, or null)."""
    if not maps.place_of(gp):
        raise HttpError(404, "Unknown Panchayat.")
    maps.save_area_later(gp)
    return {"gp": gp, "layers": maps.available(gp), "offline": maps.offline_layers(gp)}


@router.get("/boundaries")
def boundary_list(request, kind: str, bbox: Optional[str] = None, parent: Optional[str] = None, code: Optional[str] = None):
    """GeoJSON FeatureCollection of saved boundaries of one kind, optionally inside a bbox "west,south,east,north"
    or under a parent code (for example the villages of a GP)."""
    if kind not in dict(Boundary.KINDS):
        raise HttpError(400, "Unknown boundary kind.")
    q = Boundary.objects.filter(kind=kind)
    if code:
        q = q.filter(code=code)
    if parent:
        q = q.filter(parent_code=parent)
    if bbox:
        try:
            w, s, e, n = [float(v) for v in bbox.split(",")]
        except ValueError:
            raise HttpError(400, "bbox must be west,south,east,north") from None
        q = q.filter(south__lte=n, north__gte=s, west__lte=e, east__gte=w)
    rows = list(q.order_by("code")[:3000])
    return {"type": "FeatureCollection", "count": len(rows), "features": [boundaries.feature(b) for b in rows]}
