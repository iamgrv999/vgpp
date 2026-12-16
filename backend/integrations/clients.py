"""Clients for the government APIs (estimates, e-Jal, eGramSwaraj, Jal Shakti, NRIS, NREGA permissible works). Called only by the server (never from the browser).

Each source runs in "live" mode (calls the real API) or "sample" mode (reads a saved response from
integrations/samples/, so every screen can be shown without reaching the API).

Default: live for estimates, e-Jal and eGramSwaraj; Jal Shakti is live only when JALSHAKTI_TOKEN is set,
NRIS is live too: its token comes from the Generate Token API (no login needed, per the "Rural Asset Details"
integration document); NRIS_USERNAME / NRIS_PASSWORD or a fixed NRIS_TOKEN are used only if DoRD issues them.
When a live call fails, the screens keep the data saved from the last good call; if nothing was saved yet,
the sample response is used instead and marked as sample (see sync._load). Override in .env:

    VGPP_API_MODE=sample              # all sources (for demos without network)
    VGPP_API_MODE_ESTIMATES=sample    # per source: ESTIMATES, EJAL, EGRAMSWARAJ, JALSHAKTI, NRIS, WORKS

Only the Python standard library is used (no new packages). The standard HTTPS_PROXY variable is honoured.
"""
import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

log = logging.getLogger("vgpp.integrations")
SAMPLES = Path(__file__).resolve().parent / "samples"
SOURCES = ("estimates", "ejal", "egramswaraj", "jalshakti", "nris", "works")
USER_AGENT = "VGPP-Portal/1.0 (+server integration)"


def env(name, default=""):
    return os.environ.get(name, default).strip()


_forced = threading.local()  # sources temporarily read from the sample responses (fallback), per thread


def configured_mode(source):
    """The mode set in .env, or the default (live; Jal Shakti only once its token is set)."""
    m = env(f"VGPP_API_MODE_{source.upper()}") or env("VGPP_API_MODE")
    if not m:
        needs = {"jalshakti": env("JALSHAKTI_TOKEN"), "works": env("VGPP_WORKS_USERNAME") and env("VGPP_WORKS_PASSWORD")}
        m = "live" if needs.get(source, True) else "sample"
    return "live" if m.lower() == "live" else "sample"


def mode(source):
    return "sample" if source in getattr(_forced, "sources", ()) else configured_mode(source)


class use_sample:
    """with use_sample("ejal"): ...  -> the fetch functions read the saved sample response for this source."""
    def __init__(self, source):
        self.source = source

    def __enter__(self):
        _forced.sources = set(getattr(_forced, "sources", ())) | {self.source}

    def __exit__(self, *a):
        _forced.sources = set(getattr(_forced, "sources", ())) - {self.source}


def config():
    """Endpoints and settings, overridable from .env. Keys and tokens are never sent to the browser."""
    return {
        "estimates": env("VGPP_ESTIMATES_URL", "https://secure.dord.gov.in/secureindia_ws/r/template/xmltemplates"),
        "ejal": env("VGPP_EJAL_URL", "https://e-jal.dord.gov.in/api/v1/recommended-works"),
        "ejal_key": env("EJAL_API_KEY"),
        "egramswaraj": env("VGPP_EGRAMSWARAJ_URL", "https://egramswaraj.gov.in/webservice/gramoudayGpGeotaggedAssetData"),
        "egramswaraj_photo": env("VGPP_EGRAMSWARAJ_PHOTO_URL", "https://egramswaraj.gov.in/getMactionPhotoImage.do"),
        "jalshakti": env("VGPP_JALSHAKTI_URL", "https://ejalshakti.gov.in/WebAPI/GeoTagging/GetWaterSourceGeotagging_CGWB"),
        "jalshakti_token": env("JALSHAKTI_TOKEN"),
        # How the Jal Shakti token is sent is not in the API document yet: a header name, or "query:<param>".
        "jalshakti_token_as": env("JALSHAKTI_TOKEN_AS", "bearer"),
        # NRIS (DoRD rural assets and work IDs). The login is "shared separately" by the API owner.
        "nris": env("VGPP_NRIS_URL", "https://maps.dord.gov.in/assets-api").rstrip("/"),
        "nris_token": env("NRIS_TOKEN"),  # a fixed token, if DoRD issues one instead of a login
        "nris_username": env("NRIS_USERNAME"),
        "nris_password": env("NRIS_PASSWORD"),
        # JSON field names of the login body; the API document does not give them yet
        "nris_login_fields": (env("NRIS_LOGIN_FIELDS", "username,password").split(",") + ["", ""])[:2],
        "nris_scheme": env("NRIS_SCHEME", "VBGRAMG"),  # scheme name for VB-G RAM G works (to be confirmed by DoRD)
        "nris_work_type": env("NRIS_WORK_TYPE", "1"),  # allowed values not documented yet; "1" is the document's example
        "nris_creation_flag": env("NRIS_WORK_CREATION_FLAG", ""),
        "nris_distance": env("NRIS_DISTANCE_METRES", "20"),
        "nris_asset_schemes": [x.strip() for x in env("NRIS_ASSET_SCHEMES", "MGNREGA,PMAYG").split(",") if x.strip()],
        # NREGA (NIC Team-3) "VGPP API": the permissible works of a state with limits, rate, unit and shape.
        # Username and password go in headers as SHA-512; set them only in .env (plain or already hashed).
        "works": env("VGPP_WORKS_URL", "https://vbgramgweb4.dord.gov.in/gramg_webapi/api/Permissible_Works_API"),
        "works_username": env("VGPP_WORKS_USERNAME"),
        "works_password": env("VGPP_WORKS_PASSWORD"),
        "timeout": float(env("VGPP_HTTP_TIMEOUT", "40") or 40),
        "ejal_timeout": float(env("VGPP_EJAL_TIMEOUT", "900") or 900),
    }


class ApiError(Exception):
    """The API could not be reached or returned something we cannot use. The message is shown to admins."""


def _open(req, timeout, retries=2):
    last = None
    for attempt in range(retries + 1):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            body = e.read(300).decode("utf-8", "replace")
            if e.code < 500 or attempt == retries:
                raise ApiError(f"HTTP {e.code} from {req.host}: {body}") from None
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = e
            if attempt == retries:
                raise ApiError(f"Could not reach {req.host}: {getattr(e, 'reason', e)}") from None
        time.sleep(2 * (attempt + 1))
    raise ApiError(f"Could not reach {req.host}: {last}")


def _get(url, params=None, headers=None, timeout=None, raw=False):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    t0 = time.monotonic()
    with _open(req, timeout or config()["timeout"]) as r:
        body = r.read(50 * 1024 * 1024)  # 50 MB cap
        ctype = r.headers.get("Content-Type", "")
    log.info("GET %s -> %d bytes in %.1fs", url.split("?")[0], len(body), time.monotonic() - t0)
    return (body, ctype) if raw else body


def _sample(name):
    return (SAMPLES / name).read_bytes()


# ------------------------------------------------------------------ 0. Permissible works (NREGA "VGPP API")

WORKS_ERRORS = {"ERR001": "the username is missing", "ERR002": "the password is missing",
                "ERR007": "the username or password is wrong"}


def sha512(value):
    """Lower-case hex SHA-512, as the permissible works API expects. A value that already is one is kept."""
    v = str(value or "")
    return v.lower() if re.fullmatch(r"[0-9a-fA-F]{128}", v) else hashlib.sha512(v.encode("utf-8")).hexdigest()


def works_headers(cfg=None):
    cfg = cfg or config()
    if not (cfg["works_username"] and cfg["works_password"]):
        raise ApiError("Set VGPP_WORKS_USERNAME and VGPP_WORKS_PASSWORD in .env")
    return {"username": sha512(cfg["works_username"]), "password": sha512(cfg["works_password"])}


def parse_works(data):
    """The rows of a permissible works reply, or ApiError with the API's own reason."""
    if not isinstance(data, dict):
        raise ApiError("The permissible works API did not return a JSON object")
    rows = data.get("Data")
    if str(data.get("status", "")).lower() != "true" or not isinstance(rows, list):
        code = str(data.get("statusCode") or "")
        reason = WORKS_ERRORS.get(code) or data.get("message") or code or "no data"
        raise ApiError(f"Permissible works API: {reason}")
    return rows


def fetch_permissible_works(state_code):
    """All permissible works of a state (NREGA state code, e.g. "33"), one dict per work."""
    if mode("works") == "sample":
        return parse_works(json.loads(_sample("permissible_works.json")))
    cfg = config()
    try:
        # The server's own help page gives a JSON body {"State_Code": ..}; the Word document shows a form field.
        data = _post_json(cfg["works"], {"State_Code": state_code}, works_headers(cfg))
    except ApiError as e:
        if "Some error Occurred" in str(e):
            raise ApiError("Permissible works API: login accepted, but the server answered "
                           "'Some error Occurred' (HTTP 500). This is on the API's side.") from None
        raise
    return parse_works(data)


# ------------------------------------------------------------------ 1. Estimates (DoRD SECURE Model Sharing)

def fetch_estimates(state_code):
    """All estimate templates of a state, as a list of dicts (one per <template>)."""
    if mode("estimates") == "sample":
        body = _sample(f"estimates_{state_code}.xml") if (SAMPLES / f"estimates_{state_code}.xml").exists() else _sample("estimates_33.xml")
    else:
        body = _get(config()["estimates"], {"Scode": state_code})
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise ApiError(f"Estimates API did not return valid XML: {e}") from None
    if root.tag != "templates":
        raise ApiError(f"Estimates API returned <{root.tag}>, expected <templates>")
    return [{c.tag: (c.text or "").strip() for c in t} | {"_id": t.get("id")} for t in root.findall("template")]


# ------------------------------------------------------------------ 2. e-Jal recommended works

def fetch_ejal(codes, on_progress=None):
    """Recommended Water Security works for one GP. codes: NREGA state/district/block/panchayat ids.
    Uses the streaming mode so the screen can show their progress steps; returns the final payload."""
    body = {"state_nrega_id": codes["state"], "district_nrega_id": codes["district"],
            "block_nrega_id": codes["block"], "panchayat_nrega_id": codes["gp"], "stream": True}
    if mode("ejal") == "sample":
        payload = json.loads(_sample("ejal.json"))
        for step, label in enumerate(["Warming up AI gateway", "Analyzing water budget data", "Checking data quality",
                                      "Generating recommendations", "Writing detailed report", "Verifying & building PDF"]):
            if on_progress:
                on_progress(step, 5, label)
            time.sleep(float(env("VGPP_SAMPLE_DELAY", "0.6") or 0))
        return payload
    cfg = config()
    if not cfg["ejal_key"]:
        raise ApiError("EJAL_API_KEY is not set in .env")
    req = urllib.request.Request(cfg["ejal"], data=json.dumps(body).encode(), method="POST",
                                 headers={"X-API-Key": cfg["ejal_key"], "Content-Type": "application/json",
                                          "Accept": "text/event-stream", "User-Agent": USER_AGENT})
    event, final = None, None
    with _open(req, cfg["ejal_timeout"], retries=0) as r:
        if "event-stream" not in r.headers.get("Content-Type", ""):
            return _ejal_check(json.loads(r.read()))  # server answered without streaming (cached result)
        for raw_line in r:
            line = raw_line.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip() or "{}")
                if event == "progress" and on_progress:
                    on_progress(data.get("step", 0), data.get("total", 5), data.get("label", ""))
                elif event == "done":
                    final = data
                elif event == "error":
                    raise ApiError(f"e-Jal: {data.get('error') or data}")
    if final is None:
        raise ApiError("e-Jal stream ended without a result")
    return _ejal_check(final)


def _ejal_check(payload):
    if not payload.get("success"):
        raise ApiError(f"e-Jal: {payload.get('error') or 'request failed'}")
    return payload


# ------------------------------------------------------------------ 3. eGramSwaraj geotagged assets

def fetch_egramswaraj(state_lgd, gp_lgd, year):
    """Geotagged assets of a GP for one financial year (year = first year, 2024 for 2024-25).
    Returns the list of rows as sent (one row per geotag point)."""
    if mode("egramswaraj") == "sample":
        rows = json.loads(_sample("egramswaraj.json"))
        return [r for r in rows if str(r.get("fin_yr", "")).startswith(str(year))]
    body = _get(f"{config()['egramswaraj'].rstrip('/')}/{int(state_lgd)}/{int(gp_lgd)}/{int(year)}")
    try:
        data = json.loads(body or b"[]")
    except ValueError:
        raise ApiError("eGramSwaraj did not return JSON") from None
    if isinstance(data, dict):  # be tolerant of a wrapped list
        data = data.get("data") or data.get("result") or data.get("Result") or []
    if not isinstance(data, list):
        raise ApiError("eGramSwaraj returned an unexpected format")
    return data


def nris_photo_url(value):
    """The https address of an NRIS asset photo (sent with or without "https://"), only on government servers
    and the government's object storage; None when there is no usable photo."""
    u = str(value or "").strip()
    if u in ("", "-"):
        return None
    if "://" not in u:
        u = "https://" + u
    p = urllib.parse.urlsplit(u)
    host = (p.hostname or "").lower()
    if p.scheme not in ("http", "https") or not (host.endswith((".gov.in", ".nic.in"))
                                                 or re.fullmatch(r"objectstorage\.[a-z0-9-]+\.oraclecloud\.com", host)):
        return None
    return urllib.parse.urlunsplit(("https", host, urllib.parse.quote(p.path, safe="/%:@"), urllib.parse.quote(p.query, safe="=&%"), ""))


def fetch_nris_photo(url):
    """Photo of an NRIS asset: (bytes, content type)."""
    from . import maps
    try:
        body, _ = maps._fetch(url, timeout=25)
    except maps.MapError as e:
        raise ApiError(str(e)) from None
    for magic, ctype in ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG", "image/png"), (b"RIFF", "image/webp")):
        if body.startswith(magic):
            return body, ctype
    raise ApiError("No photo for this asset")


def fetch_egramswaraj_photo(asset_cd):
    """Geotagged photo of one asset: (bytes, content type)."""
    if mode("egramswaraj") == "sample":
        return _sample("asset_photo.jpg"), "image/jpeg"
    body, ctype = _get(config()["egramswaraj_photo"], {"physclPrgrssAstCd": int(asset_cd)}, raw=True)
    if not ctype.startswith("image/") and not body[:3] == b"\xff\xd8\xff" and not body[:8] == b"\x89PNG\r\n\x1a\n":
        raise ApiError("No photo for this asset")
    return body, (ctype if ctype.startswith("image/") else "image/jpeg")


# ------------------------------------------------------------------ 4. Jal Shakti water sources

def jalshakti_auth(cfg, params, headers):
    """Add the Jal Shakti token. JALSHAKTI_TOKEN_AS: "bearer" (Authorization: Bearer <token>, the way the
    issued token works), "header:<Name>" or "query:<param>"."""
    tok = cfg["jalshakti_token"]
    if not tok:
        return
    how, _, name = (cfg["jalshakti_token_as"] or "bearer").partition(":")
    if how.lower() == "bearer":
        headers["Authorization"] = "Bearer " + tok
    else:
        (params if how == "query" else headers)[name or "Token"] = tok


def fetch_jalshakti(state_lgd, gp_lgd):
    if mode("jalshakti") == "sample":
        payload = json.loads(_sample("jalshakti.json"))
    else:
        cfg = config()
        params, headers = {"LGD_StateId": int(state_lgd), "LGD_PanchayatId": int(gp_lgd)}, {}
        jalshakti_auth(cfg, params, headers)
        try:
            payload = json.loads(_get(cfg["jalshakti"], params, headers) or b"{}")
        except ValueError:
            raise ApiError("Jal Shakti did not return JSON") from None
        # A Panchayat with no geotagged source is answered with Status false and this message: that is "none", not an error.
        if not payload.get("Status") and "do not match any existing data" in str(payload.get("Message") or ""):
            return []
    if not payload.get("Status"):
        raise ApiError(f"Jal Shakti: {payload.get('Message') or 'request failed'}")
    return payload.get("Result") or []


# ------------------------------------------------------------------ 5. NRIS (maps.dord.gov.in/assets-api)
# Every call is a POST with a JSON body and "Authorization: Bearer <token>" (except the token call).
# The order is fixed: token, feasibility check, temporary work ID, approved work ID (at approval only).
# Tokens are kept in memory only and never logged.

_nris = {"token": "", "exp": 0.0}
_nris_lock = threading.Lock()


def _jwt_exp(token):
    """Expiry time of a JWT (read without checking the signature); 30 minutes from now if it has none."""
    import base64
    try:
        part = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return float(data["exp"])
    except Exception:  # noqa: BLE001
        return time.time() + 1800


def _post_json(url, body, headers=None, timeout=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json",
                                          "User-Agent": USER_AGENT, **(headers or {})})
    t0 = time.monotonic()
    with _open(req, timeout or config()["timeout"], retries=1) as r:
        raw = r.read(20 * 1024 * 1024)
    log.info("POST %s -> %d bytes in %.1fs", url, len(raw), time.monotonic() - t0)
    try:
        data = json.loads(raw or b"{}")
        if isinstance(data, str):  # NRIS sends its JSON as a JSON string (encoded twice)
            data = json.loads(data or "{}")
        return data
    except ValueError:
        raise ApiError(f"{req.host} did not return JSON") from None


def nris_token(force=False):
    cfg = config()
    if cfg["nris_token"]:
        return cfg["nris_token"]
    with _nris_lock:
        if not force and _nris["token"] and _nris["exp"] > time.time() + 60:
            return _nris["token"]
        f_user, f_pass = cfg["nris_login_fields"]
        # The Generate Token API takes no login (Rural Asset Details document); a login is sent only if one is set.
        login = ({f_user or "username": cfg["nris_username"], f_pass or "password": cfg["nris_password"]}
                 if cfg["nris_username"] and cfg["nris_password"] else {})
        data = _post_json(cfg["nris"] + "/api/Token/GenerateToken", login)
        res = data.get("result")
        tok = data.get("token") or (res.get("token") if isinstance(res, dict) else None)
        if not tok:
            raise ApiError(f"NRIS token not received: {str(data.get('message') or 'no token in the answer')[:200]}")
        _nris.update(token=tok, exp=_jwt_exp(tok))
        return tok


def _nris_call(path, body):
    """POST to NRIS with the token; a refused token is renewed once."""
    url = config()["nris"] + path
    for attempt in (0, 1):
        try:
            return _post_json(url, body, {"Authorization": f"Bearer {nris_token(force=attempt == 1)}"})
        except ApiError as e:
            if attempt == 0 and str(e).startswith("HTTP 401") and not config()["nris_token"]:
                continue
            raise
    raise ApiError("NRIS: token refused")


def _ok(v):
    return v is True or str(v).strip().lower() in ("true", "success", "1")


def _sample_nris_assets():
    return json.loads(_sample("nris_assets.json"))


def nris_feasibility(gp_lgd, lat, lng, scheme=None, work_type=None, public_asset_id=""):
    """Is there already a registered asset within the set distance of this point?
    Returns {"feasible": bool, "asset": {...} or None}. status "false" means a duplicate is nearby."""
    cfg = config()
    if mode("nris") == "sample":
        from math import cos, hypot, radians
        near = None
        for a in _sample_nris_assets().get("result") or []:
            pt = parse_geojson_points(a.get("GeoJson"))
            if pt:
                d = hypot((pt[0][0] - lat) * 111320, (pt[0][1] - lng) * 111320 * cos(radians(lat)))
                if d <= float(cfg["nris_distance"] or 20) and (near is None or d < near[1]):
                    near = (a, d)
        if not near:
            return {"feasible": True, "asset": None}
        a, d = near
        return {"feasible": False, "asset": {"public_asset_id": a.get("PublicAssetId"), "asset_type": a.get("SubCategory"),
                                            "scheme": a.get("schemeName"), "distance_meters": round(d, 1)}}
    data = _nris_call("/api/WorkCreation/check_feasibility", {
        "lgd_panchayat_code": str(gp_lgd), "work_type": work_type or cfg["nris_work_type"], "scheme": scheme or cfg["nris_scheme"],
        "work_creation_flag": cfg["nris_creation_flag"], "public_asset_id": public_asset_id or "",
        "distanceMeters": str(cfg["nris_distance"]), "geographic_coordinates": {"longitude": float(lng), "latitude": float(lat)}})
    if _ok(data.get("status")):
        return {"feasible": True, "asset": None}
    res = data.get("result") or {}
    if isinstance(res, dict) and (res.get("asset_object") or res.get("feasibility_status") is False):
        return {"feasible": False, "asset": res.get("asset_object") or {}}
    raise ApiError(f"NRIS feasibility check failed: {str(data.get('message') or data)[:200]}")


def nris_temp_id(payload):
    """Temporary proposed-work ID (for example T-GJ-AP-9542507)."""
    if mode("nris") == "sample":
        return f"T-SAMPLE-{payload.get('work_id')}"
    data = _nris_call("/api/ProposedWork/GenerateTempId", payload)
    res = data.get("result")
    tid = res if isinstance(res, str) else (res.get("temp_work_id") or res.get("tempWorkId")) if isinstance(res, dict) else None
    if not _ok(data.get("status")) or not tid:
        raise ApiError(f"NRIS temporary ID refused: {str(data.get('message') or data)[:200]}")
    return str(tid)[:60]


def nris_approved_id(temp_id, geometry):
    """Approved work ID (for example NRIS-2026-GJ-AP-7102593). Call only at the approval stage."""
    if mode("nris") == "sample":
        return "NRIS-SAMPLE-" + str(temp_id).rsplit("-", 1)[-1]
    data = _nris_call("/api/ApprovedWork/GenerateApprovedId", {"tempWorkId": temp_id, "geographic_coordinates": geometry})
    res = data.get("result")
    aid = data.get("approved_work_id") or (res.get("approved_work_id") if isinstance(res, dict) else res if isinstance(res, str) else None)
    if not _ok(data.get("status")) or not aid:
        raise ApiError(f"NRIS approved ID refused: {str(data.get('message') or data)[:200]}")
    return str(aid)[:60]


def fetch_nris_assets(panchayat_code, scheme_code):
    """Existing rural assets of a GP for one scheme (list of dicts as sent)."""
    if mode("nris") == "sample":
        rows = _sample_nris_assets().get("result") or []
        return [r for r in rows if str(r.get("schemeName", "")).upper().replace("-", "") == scheme_code.upper().replace("-", "")]
    data = _nris_call("/api/AssetDetailsBySchemeAndPanchayat/GetAssetDetails",
                      {"panchayatCode": str(panchayat_code), "schemeCode": scheme_code})
    if not _ok(data.get("status")):
        msg = str(data.get("message") or "")
        if re_no_data(msg):
            return []
        raise ApiError(f"NRIS assets: {msg[:200] or 'request failed'}")
    rows = data.get("result") or []
    if not isinstance(rows, list):
        raise ApiError("NRIS assets returned an unexpected format")
    return rows


def re_no_data(msg):
    import re
    # "No data found", "Data Not found" (what NRIS sends for a GP without assets), "No records found" ...
    return bool(re.search(r"\b(no (data|records?|assets?)|(data|records?|assets?) not) found", msg or "", re.I))


def parse_geojson_points(s):
    """NRIS sends GeoJson as a loose string such as "{coordinates: [[94.35, 26.08]]}" ([lng, lat] pairs).
    Returns [[lat, lng], ...] inside India; [] when nothing can be read."""
    import re
    if isinstance(s, (dict, list)):
        s = json.dumps(s)
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", str(s or ""))]
    pts = []
    for i in range(0, len(nums) - 1, 2):
        a, b = nums[i], nums[i + 1]
        lng, lat = (a, b) if 68 <= a <= 98 else (b, a)
        if 6 <= lat <= 38 and 68 <= lng <= 98:
            pts.append([lat, lng])
    return pts
