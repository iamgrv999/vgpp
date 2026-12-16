"""Map layers served from our own server (tile cache in front of Bhuvan and India-WRIS).

The browser asks OUR server for 256 px map tiles (/api/maps/tiles/<layer>/<z>/<x>/<y>.png). The server
returns the tile from its disk cache, or fetches it once from the government WMS server, saves it and
returns it. When the government server is down, saved tiles are still served (even past their age), so
the pilot area keeps working. `python manage.py seed_map_tiles` downloads an area in advance.

Clicks on the map ("what is here?") go through the server too (GetFeatureInfo) and are cached the same way.
Only the layers listed in LAYERS can be requested (no open proxy). Base maps (Esri imagery, OpenStreetMap)
are still loaded by the browser directly.
"""
import json
import logging
import math
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import difflib
import http.client
import io
import socket
import sys
import gzip
import threading
import re
from functools import lru_cache
from pathlib import Path

from django.conf import settings

log = logging.getLogger("vgpp.maps")
USER_AGENT = "VGPP-Portal/1.0 (+map cache)"

HOSTS = {
    "vec1": "https://bhuvan-vec1.nrsc.gov.in/bhuvan/wms",
    "vec2": "https://bhuvan-vec2.nrsc.gov.in/bhuvan/wms",
    "wris": "https://arc.indiawris.gov.in/server/services/SubInfoSysLCC/River_StreamOrder/MapServer/WMSServer",
}
INFO_FORMAT = {"vec1": "application/json", "vec2": "application/json", "wris": "application/geo+json"}

# Layers that cover all of India: id -> (host, WMS layer).
NATIONAL = {
    "dist": ("vec2", "admin:INDIA_DIST_250K"),
    "taluk": ("vec2", "admin:INDIA_TALUK_250K"),
    "water": ("vec1", "basemap:waterbody_DEM"),
    "stream": ("wris", "6"),
    "wbody": ("wris", "13"),
    "river": ("wris", "1"),
    "wrisws": ("wris", "15"),
}
# Layers Bhuvan publishes per state (or per district): id -> (host, namespace, name tag, scope).
# The WMS layer for a Panchayat is found in the GetCapabilities list of the host, using the state's
# abbreviation(s) on Bhuvan (for example CH or CG, RJ) and, for district layers, the district name.
STATE_LAYERS = {
    "vill": ("vec1", "basemap", "{a}_Vill", "state"),
    "ws": ("vec2", "watershed", "{a}_WS", "state"),
    "lulc10": ("vec2", "sisdpv2", "{a}_*_lulc_v2", "district"),
    "lulc50": ("vec2", "lulc", "{a}_LULC50K_*", "state"),
    "ld": ("vec2", "ld", "{a}_LD50K_*", "state"),
    "ero": ("vec2", "erosion", "{a}_ERO50K_*", "state"),
    "wl": ("vec2", "wasteland", "{a}_WL50K_*", "state"),
    "slope": ("vec1", "sdv", "{a}_slope", "state"),
    "drn": ("vec2", "iwmp", "{a}_*_drn", "district"),
    "gm": ("vec2", "geomorphology", "{a}_GM50K_*", "state"),
    "ln": ("vec2", "lineament", "{a}_LN50K_*", "state"),
    "hab": ("vec2", "pmgsy_v2", "Habitation_{a}", "state"),
}
LAYER_IDS = set(NATIONAL) | set(STATE_LAYERS)
# Bhuvan's abbreviations by state name (some states use two: on Bhuvan "CH" is Chhattisgarh for thematic layers,
# "CG" for the village layer).
STATE_ABBR = {
    "andhra pradesh": ["AP"], "arunachal pradesh": ["AR"], "assam": ["AS"], "bihar": ["BR"], "chhattisgarh": ["CH", "CG"], "goa": ["GA"],
    "gujarat": ["GJ"], "haryana": ["HR"], "himachal pradesh": ["HP"], "jammu and kashmir": ["JK"], "jharkhand": ["JH"], "karnataka": ["KA"],
    "kerala": ["KL"], "madhya pradesh": ["MP"], "maharashtra": ["MH"], "manipur": ["MN"], "meghalaya": ["ML"], "mizoram": ["MZ"],
    "nagaland": ["NL"], "odisha": ["OD", "OR"], "punjab": ["PB"], "rajasthan": ["RJ"], "sikkim": ["SK"], "tamil nadu": ["TN"],
    "telangana": ["TS", "TG", "AP"], "tripura": ["TR"], "uttar pradesh": ["UP"], "uttarakhand": ["UK", "UT"], "west bengal": ["WB"],
    "delhi": ["DL"], "ladakh": ["LA", "JK"], "puducherry": ["PY"], "chandigarh": ["CG"],
}
MIN_Z, MAX_Z = 5, 18
R = 6378137.0
HALF = math.pi * R


class MapError(Exception):
    pass


def cache_dir():
    return Path(os.environ.get("VGPP_MAP_CACHE_DIR") or (settings.VAR_DIR / "map_cache"))


def max_age_days():
    try:
        return float(os.environ.get("VGPP_MAP_CACHE_DAYS", "90"))
    except ValueError:
        return 90.0


def tile_bbox(z, x, y):
    """EPSG:3857 bounds of an XYZ tile."""
    size = 2 * HALF / (2 ** z)
    minx = -HALF + x * size
    maxy = HALF - y * size
    return minx, maxy - size, minx + size, maxy


def lonlat_to_tile(lon, lat, z):
    """Tile (x, y) and the pixel (i, j) inside it for a point."""
    n = 2 ** z
    fx = (lon + 180.0) / 360.0 * n
    fy = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    x, y = int(fx), int(fy)
    return x, y, min(255, int((fx - x) * 256)), min(255, int((fy - y) * 256))


def tiles_for_bbox(south, west, north, east, z):
    x0, y0, _, _ = lonlat_to_tile(west, north, z)
    x1, y1, _, _ = lonlat_to_tile(east, south, z)
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


_ctx = None


def ssl_context():
    """Default trust store plus any extra CA certificates in integrations/certs/ (for example the
    intermediate certificate that India-WRIS does not send) or in VGPP_EXTRA_CA_FILE."""
    global _ctx
    if _ctx is None:
        ctx = ssl.create_default_context()
        extra = [p for p in (Path(__file__).resolve().parent / "certs").glob("*.pem")]
        if os.environ.get("VGPP_EXTRA_CA_FILE"):
            extra.append(Path(os.environ["VGPP_EXTRA_CA_FILE"]))
        for p in extra:
            try:
                ctx.load_verify_locations(cafile=str(p))
            except (OSError, ssl.SSLError) as e:
                log.warning("extra CA %s not loaded: %s", p, e)
        _ctx = ctx
    return _ctx


# Government map servers sometimes drop a connection: give up connecting quickly, try once more, and only after
# several failures in a row leave that server alone for a short while (so it cannot stall the other layers).
CONNECT_TIMEOUT = 6
DOWN_AFTER = 3
DOWN_FOR = 60
_down = {}
_fails = {}


class _Connection(http.client.HTTPSConnection):
    def connect(self):
        read_timeout, self.timeout = self.timeout, CONNECT_TIMEOUT
        try:
            super().connect()
        finally:
            self.timeout = read_timeout
        self.sock.settimeout(read_timeout)


class _Handler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_Connection, req, context=ssl_context())


def _fetch(url, timeout=30):
    host = urllib.parse.urlsplit(url).netloc
    if time.time() < _down.get(host, 0):
        raise MapError(f"Could not reach {host} a moment ago; trying again shortly")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = urllib.request.build_opener(_Handler())
    for attempt in (1, 2):
        try:
            with opener.open(req, timeout=timeout) as r:
                body, ctype = r.read(10 * 1024 * 1024), r.headers.get("Content-Type", "")
            _fails.pop(host, None)
            _down.pop(host, None)
            return body, ctype
        except urllib.error.HTTPError as e:
            raise MapError(f"HTTP {e.code} from {req.host}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            no_connection = isinstance(e, urllib.error.URLError)  # a slow answer is neither retried nor counted
            if no_connection and attempt == 1:
                continue
            if no_connection:
                _fails[host] = _fails.get(host, 0) + 1
                if _fails[host] >= DOWN_AFTER:
                    _down[host] = time.time() + DOWN_FOR
            raise MapError(f"Could not reach {req.host}: {getattr(e, 'reason', e)}") from None


_probed = {}


def reachable(host):
    """Can a connection to this map server be made now? (asked at most every 5 minutes)"""
    at, ok = _probed.get(host, (0, True))
    if time.time() - at > 300:
        try:
            socket.create_connection((urllib.parse.urlsplit(HOSTS[host]).hostname, 443), timeout=3).close()
            ok = True
        except OSError:
            ok = False
        _probed[host] = (time.time(), ok)
    return ok


def offline_layers(gp):
    """India-WRIS layers that cannot be shown now: the server does not answer and nothing is saved for the area."""
    if "test" in sys.argv or reachable("wris"):
        return []
    from .models import Boundary
    b = Boundary.objects.filter(kind="gp", code=gp).first()
    out = []
    for lid, (host, name) in NATIONAL.items():
        if host != "wris":
            continue
        have = b and all((cache_dir() / lid / _key(name) / str(z) / str(x) / f"{y}.png").exists()
                         for z in (11, 13, 14) for x, y in tiles_for_bbox(b.south, b.west, b.north, b.east, z))
        if not have:
            out.append(lid)
    return out


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _download_capabilities(host, path):
    body, _ = _fetch(HOSTS[host] + "?service=WMS&version=1.1.1&request=GetCapabilities", timeout=90)
    if b"<Name>" not in body or b"</WMT_MS_Capabilities>" not in body:
        raise MapError("incomplete layer list")
    _save(path, body)


_refreshing = set()


def _refresh_later(host, path):
    if host in _refreshing:
        return
    _refreshing.add(host)

    def run():
        try:
            _download_capabilities(host, path)
        except (MapError, OSError) as e:
            log.warning("layer list of %s not refreshed: %s", host, e)
    threading.Thread(target=run, daemon=True).start()


@lru_cache
def _shipped_layers():
    try:
        return json.loads(gzip.open(settings.DATA_DIR / "wms_layers.json.gz", "rt", encoding="utf-8").read())
    except OSError:
        return {}


def capabilities(host):
    """{lower-case layer name: layer name} of a host. The saved list (or the one shipped with the app) is used at
    once; a missing or week-old list is downloaded in the background."""
    path = cache_dir() / "_caps" / f"{host}.xml"
    if not path.exists():
        names = _shipped_layers().get(host)
        if names:
            _refresh_later(host, path)
            return {n.lower(): n for n in names}
        _download_capabilities(host, path)
    elif time.time() - path.stat().st_mtime >= 7 * 86400:
        _refresh_later(host, path)
    text = path.read_text(encoding="utf-8", errors="ignore")
    return {n.lower(): n for n in re.findall(r"<Name>([^<]+)</Name>", text)}


@lru_cache(maxsize=4096)
def place_of(gp):
    """(state name, district name) of a Panchayat code, from the location masters."""
    from .models import LocationCode
    if not re.fullmatch(r"\d{10}", str(gp or "")):
        return None
    st = LocationCode.objects.filter(level="state", nrega_code=gp[:2]).first()
    dt = LocationCode.objects.filter(level="district", nrega_code=gp[:4]).first()
    return (st.name if st else "", dt.name if dt else "")


# listed by Bhuvan but answering every request with a service error (checked 26 November 2026)
BROKEN = {"wasteland:rj_wl50k_1516"}


def resolve(layer_id, gp):
    """(host, WMS layer) of a layer for a Panchayat, or None when Bhuvan has no such layer for its state or district.
    State layers are found by name in the host's capabilities; nothing is assumed to exist."""
    if layer_id in NATIONAL:
        return NATIONAL[layer_id]
    spec = STATE_LAYERS.get(layer_id)
    if not spec:
        raise MapError("Unknown layer")
    host, ns, tag, scope = spec
    place = place_of(gp)
    if not place:
        return None
    try:
        names = capabilities(host)
    except MapError:
        return None
    abbrs = STATE_ABBR.get(_norm_state(place[0]), [])
    best = None
    for a in abbrs:
        pat = (ns + ":" + tag.format(a=a)).lower()
        if "*" not in pat:
            if pat in names:
                return host, names[pat]
            continue
        pre, post = pat.split("*")
        found = [n for low, n in names.items() if low.startswith(pre) and low.endswith(post) and len(low) >= len(pre) + len(post)]
        if scope == "state":
            if found:
                return host, sorted(found)[-1]  # newest year
        else:  # a district layer: the name between the state prefix and the suffix must be this district
            want = _norm(place[1])
            scored = []
            for n in found:
                mid = n[len(pre):len(n) - len(post)] if len(n) >= len(pre) + len(post) else ""
                scored.append((difflib.SequenceMatcher(None, _norm(mid), want).ratio(), n))
            scored.sort(reverse=True)
            if scored and scored[0][0] >= 0.82:
                best = best or (host, scored[0][1])
    return best


def _norm_state(name):
    n = str(name or "").lower().replace("&", "and")
    return re.sub(r"\s+", " ", n).strip()


def available(gp):
    """{layer id: WMS layer name or None} for a Panchayat."""
    out = {}
    for lid in sorted(LAYER_IDS):
        try:
            r = resolve(lid, gp)
        except MapError:
            r = None
        out[lid] = r[1] if r and r[1].lower() not in BROKEN else None
    return out


def _layer(layer_id, gp=None):
    if layer_id not in LAYER_IDS:
        raise MapError("Unknown layer")
    r = resolve(layer_id, gp)
    if not r:
        raise MapError("This layer is not available for this area")
    return r


def _key(name):
    return re.sub(r"[^A-Za-z0-9]+", "_", name)


def _fresh(path):
    return path.exists() and (time.time() - path.stat().st_mtime) < max_age_days() * 86400


def _save(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_bytes(body)
    os.replace(tmp, path)


def _from_wider(folder, z, x, y):
    """The wanted tile cut and enlarged from a saved tile of a wider zoom, or None."""
    for up in range(1, 7):
        path = folder / str(z - up) / str(x >> up) / f"{y >> up}.png"
        if z - up >= MIN_Z and path.exists():
            from PIL import Image
            size = 256 / (1 << up)
            left, top = (x % (1 << up)) * size, (y % (1 << up)) * size
            with Image.open(path) as im:
                part = im.convert("RGBA").resize((256, 256), Image.BILINEAR, box=(left, top, left + size, top + size))
            out = io.BytesIO()
            part.save(out, "PNG")
            return out.getvalue()
    return None


def tile(layer_id, z, x, y, refresh=False, gp=None):
    """(png bytes, "hit" | "miss" | "stale"). Raises MapError when the tile is neither saved nor fetchable."""
    host, name = _layer(layer_id, gp)
    if not (MIN_Z <= z <= MAX_Z) or not (0 <= x < 2 ** z) or not (0 <= y < 2 ** z):
        raise MapError("Tile out of range")
    path = cache_dir() / layer_id / _key(name) / str(z) / str(x) / f"{y}.png"
    if not refresh and _fresh(path):
        return path.read_bytes(), "hit"
    q = {"SERVICE": "WMS", "VERSION": "1.1.1", "REQUEST": "GetMap", "LAYERS": name, "STYLES": "", "SRS": "EPSG:3857",
         "BBOX": ",".join(f"{v:.4f}" for v in tile_bbox(z, x, y)), "WIDTH": 256, "HEIGHT": 256,
         "FORMAT": "image/png", "TRANSPARENT": "true"}
    try:
        body, ctype = _fetch(HOSTS[host] + "?" + urllib.parse.urlencode(q), timeout=12)
        if not body.startswith(b"\x89PNG"):
            raise MapError(f"{host} did not return an image ({ctype or 'unknown type'})")
    except MapError:
        if path.exists():  # the government server is down: the saved tile, however old, is better than none
            return path.read_bytes(), "stale"
        wider = None if refresh else _from_wider(path.parent.parent.parent, z, x, y)
        if wider:
            return wider, "scaled"
        raise
    _save(path, body)
    return body, "miss"


def legend(layer_id, gp=None):
    host, name = _layer(layer_id, gp)
    path = cache_dir() / "_legend" / f"{layer_id}_{_key(name)}.png"
    if path.exists():
        return path.read_bytes()
    q = {"service": "WMS", "version": "1.1.1", "request": "GetLegendGraphic", "format": "image/png", "width": 14, "height": 14,
         "layer": name, "legend_options": "fontSize:10;fontAntiAliasing:true"}
    body, _ = _fetch(HOSTS[host] + "?" + urllib.parse.urlencode(q))
    if not body.startswith(b"\x89PNG"):
        raise MapError("No legend for this layer")
    _save(path, body)
    return body


def info(layer_id, lat, lng, z, gp=None):
    """Attributes of the layer's feature at a point (GetFeatureInfo), as a dict, or {} when nothing is there.
    The answer is cached per tile pixel (about 2 m at zoom 16)."""
    host, name = _layer(layer_id, gp)
    z = max(MIN_Z, min(MAX_Z, int(z)))
    x, y, i, j = lonlat_to_tile(lng, lat, z)
    path = cache_dir() / "_info" / layer_id / _key(name) / str(z) / str(x) / str(y) / f"{i}_{j}.json"
    if _fresh(path):
        return json.loads(path.read_text(encoding="utf-8"))
    q = {"SERVICE": "WMS", "VERSION": "1.1.1", "REQUEST": "GetFeatureInfo", "LAYERS": name, "QUERY_LAYERS": name, "STYLES": "",
         "SRS": "EPSG:3857", "BBOX": ",".join(f"{v:.4f}" for v in tile_bbox(z, x, y)), "WIDTH": 256, "HEIGHT": 256,
         "X": i, "Y": j, "INFO_FORMAT": INFO_FORMAT[host], "FEATURE_COUNT": 1, "BUFFER": 8}
    try:
        body, _ = _fetch(HOSTS[host] + "?" + urllib.parse.urlencode(q), timeout=20)
        data = json.loads(body or b"{}")
    except (MapError, ValueError):
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        raise MapError(f"No answer from {'India-WRIS' if host == 'wris' else 'Bhuvan'}") from None
    feats = data.get("features") or []
    props = (feats[0].get("properties") or {}) if feats else {}
    props = {str(k)[:80]: v for k, v in list(props.items())[:40] if isinstance(v, (str, int, float, bool)) or v is None}
    _save(path, json.dumps(props).encode())
    return props


def cache_stats():
    out = {}
    root = cache_dir()
    for lid in sorted(LAYER_IDS):
        d = root / lid
        if d.exists():
            files = list(d.rglob("*.png"))
            out[lid] = {"tiles": len(files), "mb": round(sum(f.stat().st_size for f in files) / 1e6, 1)}
    return out




SAVE_ZOOMS = range(9, 16)
_saving = set()
_save_lock = threading.Lock()


def area_of(gp, margin=0.01):
    """(south, west, north, east) around a Panchayat: its boundary, else the middle of its assets."""
    from .models import Boundary, ExternalAsset
    b = Boundary.objects.filter(kind="gp", code=gp).first()
    if b:
        return b.south - margin, b.west - margin, b.north + margin, b.east + margin
    pts = list(ExternalAsset.objects.filter(gp_code=gp).exclude(lat=None).values_list("lat", "lng"))
    if not pts:
        return None
    cut = len(pts) * 3 // 100
    lat, lng = sorted(p[0] for p in pts), sorted(p[1] for p in pts)
    return lat[cut] - margin, lng[cut] - margin, lat[-1 - cut] + margin, lng[-1 - cut] + margin


def save_area_later(gp):
    """Save a Panchayat's maps once, in the background, when its planner first opens a map. One at a time and
    one tile at a time, so the government servers are not loaded and the screens stay responsive."""
    mark = cache_dir() / "_saved" / str(gp)
    if "test" in sys.argv or os.environ.get("VGPP_SAVE_MAPS") == "0" or gp in _saving or mark.exists():
        return
    area = area_of(gp)
    if not area:
        return
    _saving.add(gp)
    ids = [k for k, v in available(gp).items() if v]

    def run():
        from django.db import connection
        try:
            with _save_lock:
                for z in SAVE_ZOOMS:
                    for x, y in tiles_for_bbox(*area, z):
                        for lid in ids:
                            try:
                                tile(lid, z, x, y, gp=gp)
                            except MapError:
                                pass
                _save(mark, b"done")
        finally:
            _saving.discard(gp)
            connection.close()
    threading.Thread(target=run, daemon=True).start()
