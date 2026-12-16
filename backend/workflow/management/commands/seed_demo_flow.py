"""Demo only: give a few Kanker Panchayats plans at every stage of the flow, so each screen can be shown.

    python manage.py seed_demo_flow              # add the demo plans (Panchayats that already have a plan are skipped)
    python manage.py seed_demo_flow --replace    # start those Panchayats again (their resolutions are marked deleted)

Every step goes through the portal's own API as the real logins (GP planner, kanker_block, kanker_district), so the
plans, resolutions, codes, QR pages, reviews and notifications are exactly what the screens would make.

    Kapsi       3310014026  works chosen (Step 2), not plotted yet          -> show plotting (Step 4)
    Bhairadih   3310014013  approved and printed, signed copy not uploaded  -> show upload and submit
    Mode        3310014045  submitted, waiting for the Block                -> show the Block review
    Telawat     3310014062  Block returned one work to the Panchayat       -> show correct and resend
    Albeda      3310014002  Block forwarded, waiting for the District       -> show the District review
    Mandari     3310014039  approved by the District                        -> show the final state

Each Panchayat also gets a few existing assets added by hand (Step 1), of different kinds.
Sureli is never touched. NRIS is run in sample mode here, so no real NRIS IDs are created: the demo works carry
IDs that start with T-SAMPLE / NRIS-SAMPLE. The uploaded "signed copies" are generated pages that carry the
resolution's real QR codes and say they are demo copies. Planner logins are plannerdemomse_<GP code>, password
from DEMO_PASSWORD (made here if missing). Take a database backup first.
"""
import gzip
import io
import json
import math
import os
from contextlib import contextmanager

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.test import Client
from django.utils import timezone

from integrations import boundaries
from integrations.models import Boundary
from workflow import masters
from workflow.models import LocalAsset, Notification, Plan, Profile, Resolution, ResolutionEvent

API = "/vbgramg/vgpp/api"
FY = "2027-28"
BLOCK_USER, DISTRICT_USER = "kanker_block", "kanker_district"

# (cid, local name, quantity, shape): shape is point, line (length follows the quantity) or area (hectares)
WORKS = {
    "3310014026": [(279, "Kapsi nala check dam", 1, "point"), (479, "Kapsi school approach road", 450, "line"),
                   (363, "Ramesh Netam farm pond", 300, "point"), (496, "Kapsi Anganwadi centre", 1, "point"),
                   (249, "Kapsi mango orchard", 2, "area")],
    "3310014013": [(51, "Bhairadih percolation tank", 1, "point"), (306, "Bhairadih main street drain", 250, "line"),
                   (158, "Bhairadih sanitary complex", 1, "point"), (234, "Bhairadih goat shelter", 1, "point")],
    "3310014045": [(41, "Mode canal from the tank", 400, "line"), (54, "Mode school recharge pit", 1, "point"),
                   (496, "Mode Anganwadi centre", 1, "point"), (65, "Mode village pond", 2000, "area"),
                   (279, "Mode stream check dam", 1, "point")],
    "3310014062": [(479, "Telawat market road", 600, "line"), (51, "Telawat percolation tank", 1, "point"),
                   (234, "Telawat goat shelter", 1, "point"), (363, "Sunita Kawde farm pond", 300, "point")],
    "3310014002": [(431, "Albeda roadside tree line", 0.5, "line"), (279, "Albeda check dam", 1, "point"),
                   (158, "Albeda sanitary complex", 1, "point"), (65, "Albeda Talab pond", 1500, "area")],
    "3310014039": [(306, "Mandari drain to the nala", 300, "line"), (496, "Mandari Anganwadi centre", 1, "point"),
                   (54, "Mandari recharge pit", 1, "point"), (249, "Mandari guava orchard", 1.5, "area")],
}
STAGE = {"3310014026": "planned", "3310014013": "approved", "3310014045": "submitted",
         "3310014062": "block_returned", "3310014002": "at_district", "3310014039": "district_approved"}
ASSETS = [  # existing assets added by hand in Step 1 (work, scheme, functional)
    ("Hand pump", "Jal Jeevan Mission", True), ("Primary school building", "Samagra Shiksha", True),
    ("Village pond", "MGNREGA", False), ("Community hall", "15th Finance Commission", True),
]


@contextmanager
def nris_sample():
    """NRIS in sample mode and background jobs run in this process, for the length of the command."""
    keep = {k: os.environ.get(k) for k in ("VGPP_API_MODE_NRIS", "VGPP_SYNC_INLINE")}
    os.environ.update({"VGPP_API_MODE_NRIS": "sample", "VGPP_SYNC_INLINE": "1"})
    try:
        yield
    finally:
        for k, v in keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def outline(gp):
    """The Panchayat's boundary geometry: from the database, else from the boundary file shipped with the code."""
    b = Boundary.objects.filter(kind="gp", code=gp).first()
    if b:
        return b.geometry
    path = settings.DATA_DIR / "gp_boundaries.json.gz"
    if path.exists():
        for f in json.loads(gzip.open(path).read()):
            if f.get("code") == gp:
                return f["geometry"]
    return None


def metres(lat):
    return 111320.0, 111320.0 * math.cos(math.radians(lat))  # metres per degree of latitude, of longitude


class Placer:
    """Spreads works and assets over a Panchayat: every shape wholly inside the boundary, at least 150 m apart."""

    def __init__(self, geom):
        self.geom = geom
        s, w, n, e = boundaries.bbox(geom)
        step = 8
        self.free = [(s + (n - s) * (i + 0.5) / step, w + (e - w) * (j + 0.5) / step)
                     for i in range(step) for j in range(step)]
        self.free = [p for p in self.free if boundaries.contains(geom, p[1], p[0])]
        self.free.sort(key=lambda p: (round(p[0], 3), p[1]))
        self.free = self.free[::2] + self.free[1::2]  # alternate rows so neighbours are not side by side
        self.used = []

    def _far(self, pts):
        return all(math.hypot((a - c) * metres(a)[0], (b - d) * metres(a)[1]) >= 150 for a, b in pts for c, d in self.used)

    def take(self, shape, size):
        for lat, lng in list(self.free):
            my, mx = metres(lat)
            if shape == "point":
                cands = [[(lat, lng)]]
            elif shape == "line":
                length = size * 1000 if size < 10 else size  # km for plantation lines, metres otherwise
                cands = [[(lat, lng), (lat + dy * length / 2 / my, lng + dx * length / 2 / mx), (lat + dy * length / my, lng + dx * length / mx)]
                         for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1), (0.7, 0.7))]
            else:
                side = math.sqrt(size * 10000) if size < 50 else math.sqrt(size / 1.5)  # hectares, or cum at 1.5 m deep
                h, w = side / 2 / my, side / 2 / mx
                cands = [[(lat - h, lng - w), (lat - h, lng + w), (lat + h, lng + w), (lat + h, lng - w)]]
            for pts in cands:
                if boundaries.shape_within(self.geom, [(b, a) for a, b in pts]) and self._far(pts):
                    self.free.remove((lat, lng))
                    self.used += pts
                    return [[round(a, 6), round(b, 6)] for a, b in pts]
        return None


def demo_pdf(payloads):
    """A 'signed copy' for the demo: one A4 page per QR code of the approved resolution, marked as a demo copy."""
    import segno
    from PIL import Image, ImageDraw
    dpi = 150
    pages = []
    for i, payload in enumerate(payloads, 1):
        w, h = int(8.27 * dpi), int(11.69 * dpi)
        img = Image.new("L", (w, h), 255)
        d = ImageDraw.Draw(img)
        d.text((int(0.6 * dpi), int(1.2 * dpi)), f"GRAM SABHA RESOLUTION - DEMO SIGNED COPY - page {i} of {len(payloads)}", fill=0)
        d.text((int(0.6 * dpi), int(1.5 * dpi)), "Made by seed_demo_flow for demonstrations. Not a real resolution.", fill=0)
        buf = io.BytesIO()
        segno.make(payload, error="m").save(buf, kind="png", scale=8, border=2)
        qr = Image.open(buf).convert("L")
        side = int(24 / 25.4 * dpi)
        qr = qr.resize((side, side), Image.NEAREST)
        img.paste(qr, (w - side - int(12 / 25.4 * dpi), int(12 / 25.4 * dpi)))
        pages.append(img.convert("RGB"))
    out = io.BytesIO()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=dpi)
    out.seek(0)
    out.name = "signed_resolution_demo.pdf"
    return out


class Command(BaseCommand):
    help = "Demo only: Kanker Panchayat plans at every stage of the flow (planned, approved, submitted, Block, District)"

    def add_arguments(self, parser):
        parser.add_argument("--replace", action="store_true", help="start these Panchayats again")

    def handle(self, *args, replace=False, **kw):
        for u in (BLOCK_USER, DISTRICT_USER):
            if not get_user_model().objects.filter(username=u).exists():
                raise CommandError(f"Login {u} is missing. Run seed_demo first.")
        with nris_sample():
            for gp, works in WORKS.items():
                self.one(gp, works, STAGE[gp], replace)

    # -------------------------------------------------------------- helpers
    def client(self, username):
        c = Client(SERVER_NAME="localhost")
        c.force_login(get_user_model().objects.get(username=username))
        return c

    def call(self, c, method, path, data=None, files=None):
        fn = getattr(c, method)
        if files:
            r = fn(API + path, files)
        elif data is not None:
            r = fn(API + path, json.dumps(data), content_type="application/json")
        else:
            r = fn(API + path)
        if r.status_code >= 400:
            raise CommandError(f"{method.upper()} {path}: {r.status_code} {r.content[:300]!r}")
        return r.json() if r.get("Content-Type", "").startswith("application/json") else r

    def planner(self, gp, place):
        name = f"plannerdemomse_{gp}"
        u, made = get_user_model().objects.get_or_create(username=name)
        if made:
            u.set_password(os.environ.get("DEMO_PASSWORD", "change-me"))
            u.save()
        Profile.objects.update_or_create(user=u, defaults=dict(role="gp", display_name=f"{place['name']} GP Planner",
                                                               state_code=gp[:2], district_code=gp[:4], block_code=gp[:7], gp_code=gp))
        return name

    # -------------------------------------------------------------- one Panchayat
    def one(self, gp, works, stage, replace):
        place = masters.place("gp", gp)
        geom = outline(gp)
        if not place or not geom:
            self.stdout.write(f"{gp}: skipped (place or boundary not loaded)")
            return
        active = Resolution.objects.filter(level="gp", unit_code=gp, fy=FY, deleted_at__isnull=True)
        plan = Plan.objects.filter(level="gp", unit_code=gp, fy=FY).first()
        if (active.exists() or (plan and plan.works)) and not replace:
            self.stdout.write(f"{gp} {place['name']}: skipped, it already has a plan (use --replace to start it again)")
            return
        for r in active:  # --replace: like deleting the resolutions in the portal
            r.deleted_at = timezone.now()
            r.save(update_fields=["deleted_at"])
            ResolutionEvent.objects.create(resolution=r, action="deleted", detail={"via": "seed_demo_flow", "status": r.status})
            Notification.objects.filter(resolution=r).delete()
        if plan:
            plan.works, plan.annual_order = [], []
            plan.save()

        user = self.planner(gp, place)
        gpc = self.client(user)
        spot = Placer(geom)
        cat = masters.catalogue_by_id()

        if not LocalAsset.objects.filter(gp_code=gp).exists():
            for work, scheme, ok in ASSETS:
                pt = spot.take("point", 1)
                if pt:
                    self.call(gpc, "post", f"/assets-local/{gp}", {"work": work, "local_name": f"{place['name']} {work.lower()}",
                                                             "scheme": scheme, "functional": ok, "lat": pt[0][0], "lng": pt[0][1]})

        rows = []
        for n, (cid, local, qty, shape) in enumerate(works, 1):
            c = cat[cid]
            w = {"id": f"R{n:03d}", "cid": cid, "name": c["name"], "cat": c["cat"], "unit": c["unit"].strip(),
                 "local": local, "qty": qty, "annual": False}
            if stage != "planned":
                pts = spot.take(shape, qty)
                if not pts:
                    raise CommandError(f"{gp}: no room inside the boundary for {local}")
                if shape == "point":
                    w["lat"], w["lng"] = pts[0]
                else:
                    w[shape] = pts
            rows.append(w)
        annual = [] if stage == "planned" else [w["id"] for w in rows[:-1] if len(rows) > 3] or [w["id"] for w in rows]
        self.call(gpc, "put", f"/plans/gp/{gp}/{FY}", {"works": rows, "annual_order": annual})
        done = "works chosen, not plotted"
        if stage != "planned":
            rid = self.call(gpc, "post", "/resolutions/open", {"level": "gp", "unit": gp, "fy": FY})["resolution"]["id"]
            self.call(gpc, "post", f"/resolutions/{rid}/approve")
            self.call(gpc, "post", f"/resolutions/{rid}/print-closed")
            done = "approved and printed, signed copy not uploaded"
            if stage != "approved":
                res = Resolution.objects.get(pk=rid)
                self.call(gpc, "post", f"/resolutions/{rid}/document", files={"file": demo_pdf(res.qr_payloads)})
                self.call(gpc, "post", f"/resolutions/{rid}/submit")
                done = "submitted, waiting for the Block"
            if stage in ("block_returned", "at_district", "district_approved"):
                bc = self.client(BLOCK_USER)
                nos = [f"A{i}" for i in range(1, len(annual) + 1)]
                dec = {no: {"dec": "acc", "tier": "gp"} for no in nos}
                if stage == "block_returned":
                    dec[nos[-1]] = {"dec": "ret", "why": "Move it at least 100 m away from the existing village pond."}
                self.call(bc, "put", f"/reviews/block/{gp}/{FY}", {"decisions": dec})
                done = "Block: " + self.call(bc, "post", f"/reviews/block/{gp}/{FY}/finish")["final"]
            if stage == "district_approved":
                dc = self.client(DISTRICT_USER)
                self.call(dc, "put", f"/reviews/district/{gp}/{FY}", {"decisions": {no: {"dec": "acc"} for no in nos}})
                done = "District: " + self.call(dc, "post", f"/reviews/district/{gp}/{FY}/finish")["final"]
        self.stdout.write(f"{gp} {place['name']}: {len(rows)} works, {len(annual)} in the annual plan; {done}. Login {user}")
