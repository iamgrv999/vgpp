"""VGPP MVP API (sample data: Sureli GP, Kanker block). Docs at /vbgramg/vgpp/api/docs"""
import json
from functools import lru_cache
from typing import Optional
from django.conf import settings
from ninja import NinjaAPI
from ninja.errors import HttpError

VERSION = "0.3.0"
api = NinjaAPI(title="VGPP MVP API", version=VERSION,
               description="VGPP MVP API: sample masters (Sureli GP, Kanker block), planning, Gram Sabha / Block Panchayat "
                           "resolution approval (View, Approve, Print, Upload, Submit) and block workflows.")

from workflow.api import router as workflow_router  # noqa: E402
from integrations.api import router as data_router  # noqa: E402
from integrations.maps_api import router as maps_router  # noqa: E402

api.add_router("/", workflow_router)
api.add_router("/data/", data_router)
api.add_router("/maps/", maps_router)



@lru_cache
def _data(name):
    return json.loads((settings.DATA_DIR / f"{name}.json").read_text(encoding="utf-8"))


@api.get("/health", tags=["system"])
def health(request):
    return {"status": "ok", "service": "vgpp-mvp-api", "version": VERSION}


@api.get("/gp/{gp_code}/boundary", tags=["planning"])
def boundary(request, gp_code: str):
    if gp_code != "3310014060":
        raise HttpError(404, "Only Sureli GP (3310014060) is available in the MVP")
    ring = [[lng, lat] for lat, lng in _data("sureli")["boundary"]]
    return {"type": "Feature", "properties": {"gp_code": gp_code, "name": "Sureli"},
            "geometry": {"type": "Polygon", "coordinates": [ring + [ring[0]]]}}


@api.get("/gp/{gp_code}/assets", tags=["planning"])
def assets(request, gp_code: str, theme: Optional[str] = None):
    if gp_code != "3310014060":
        raise HttpError(404, "Only Sureli GP (3310014060) is available in the MVP")
    rows = []  # sample assets removed; live assets: /api/data/place/{gp}
    if theme:
        rows = [a for a in rows if a["theme"].lower() == theme.lower()]
    return {"type": "FeatureCollection", "count": len(rows), "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [a["lng"], a["lat"]]},
         "properties": {k: a[k] for k in ("code", "work", "sub", "theme", "local", "scheme")}} for a in rows]}


@api.get("/catalogue", tags=["masters"])
def catalogue(request, category: Optional[str] = None, q: Optional[str] = None):
    rows = _data("sureli")["catalogue"]
    if category:
        rows = [c for c in rows if c["cat"].lower().startswith(category.lower())]
    if q:
        rows = [c for c in rows if q.lower() in (c["name"] + c["type"]).lower()]
    return {"count": len(rows), "items": rows}


@api.get("/blocks/{block_code}/panchayats", tags=["masters"])
def panchayats(request, block_code: str):
    if block_code != "3310014":
        raise HttpError(404, "Only Kanker block (3310014) is available in the MVP")
    return {"count": len(_data("kanker")["panchayats"]),
            "items": [{"code": c, "name": en, "name_hi": hi} for c, en, hi in _data("kanker")["panchayats"]]}


@api.get("/districts/{district_code}/blocks", tags=["masters"])
def blocks(request, district_code: str):
    if district_code != "3310":
        raise HttpError(404, "Only Kanker district (3310) is available in the MVP")
    return {"items": [{"code": c, "name": n} for c, n in _data("kanker")["blocks"]]}


@api.get("/layers", tags=["gis"])
def layers(request):
    """Thematic map layers. Tiles are served from our own cache: /api/maps/tiles/<id>/{z}/{x}/{y}.png"""
    from integrations import maps
    return {"source": "NRSC Bhuvan and India-WRIS, cached on the VGPP server",
            "items": [{"id": k, "tiles": f"/vbgramg/vgpp/api/maps/tiles/{k}/{{z}}/{{x}}/{{y}}.png?gp=<GP code>"} for k in sorted(maps.LAYER_IDS)],
            "availability": "/vbgramg/vgpp/api/maps/available/<GP code>"}
