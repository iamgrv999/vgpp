"""Load completed assets that MoRD sends as CSV files (for example sureli-available-assets.csv, 26 Nov 2026).

Columns: #, Work Code, Geotagged Stage, Permissible Work, Work Name, Sub Theme, Theme, Local Name, Scheme, Latitude, Longitude.
The Gram Panchayat is the first 10 digits of the Work Code (NREGA code). The rows of each GP in a file replace the
rows loaded earlier for that GP, so a corrected file can simply be loaded again. Files in data/asset_csv/ are loaded
on every start (seed_demo).

    python manage.py load_asset_csv                  # every CSV in data/asset_csv/
    python manage.py load_asset_csv path/to/file.csv # one file
"""
import csv
import io
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from integrations import sync
from integrations.models import ExternalAsset

SOURCE = "mord_csv"
FOLDER = settings.DATA_DIR / "asset_csv"
NEED = ("Work Code", "Permissible Work", "Latitude", "Longitude")


SAME_SPOT_METRES = 100  # geotags of one work closer than this are the same spot


def _rows(text, skipped=None):
    """Rows of the file. MoRD's files use "," (26 Nov) or "|" (27 Nov). Rows that cannot be used are counted in
    `skipped` as {reason: [work codes]}, so nothing is dropped without being reported."""
    text = text.lstrip("﻿")
    first = text.split("\n", 1)[0]
    rd = csv.DictReader(io.StringIO(text), delimiter="|" if first.count("|") > first.count(",") else ",")
    head = [h.strip() for h in (rd.fieldnames or [])]
    missing = [c for c in NEED if c not in head]
    if missing:
        raise ValueError("missing columns: " + ", ".join(missing))
    skip = skipped if skipped is not None else {}
    for r in rd:
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        code = r.get("Work Code", "")
        try:
            lat, lng = float(r["Latitude"]), float(r["Longitude"])
        except (TypeError, ValueError):
            skip.setdefault("no usable geotag", []).append(code)
            continue
        gp = code.split("/")[0]
        if not (code and gp.isdigit()):
            skip.setdefault("work code has no NREGA Panchayat code", []).append(code)
            continue
        if not (6 <= lat <= 38 and 68 <= lng <= 98):
            skip.setdefault("geotag outside India", []).append(code)
            continue
        yield gp, code, lat, lng, r


def _spot(points):
    """One position for a work with several geotags: the first geotag of the spot where most of them lie."""
    best = max(points, key=lambda p: sum(1 for q in points if sync.metres(p, q) <= SAME_SPOT_METRES))
    return best


def load_file(path, skipped=None):
    """Load one CSV file. Returns {gp_code: rows loaded}. A work with several geotags is one asset (a point):
    its position is the spot most of the geotags share, and every geotag is kept in `raw["geotags"]`."""
    by_gp, rows = {}, list(_rows(Path(path).read_text(encoding="utf-8-sig"), skipped))
    full = {gp for gp, *_ in rows if len(gp) == 10}
    work = {}  # (gp, code) -> [first row, geotags in file order without repeats, highest stage]
    for gp, code, lat, lng, r in rows:
        if len(gp) != 10:  # a shortened code such as 3310/WC/...: the file's one GP when it starts with it, else skipped
            match = [g for g in full if g.startswith(gp)]
            if len(match) != 1:
                if skipped is not None:
                    skipped.setdefault("shortened work code, Panchayat not certain", []).append(code)
                continue
            gp = match[0]
        w = work.setdefault((gp, code), [r, [], ""])
        if [lat, lng] not in w[1]:
            w[1].append([lat, lng])
        w[2] = max(w[2], r.get("Geotagged Stage", ""))
    for (gp, code), (r, pts, stage) in work.items():
        lat, lng = _spot(pts)
        spread = round(max(sync.metres(a, b) for a in pts for b in pts)) if len(pts) > 1 else 0
        by_gp.setdefault(gp, {})[code] = ExternalAsset(
            source=SOURCE, gp_code=gp, asset_cd=code, activity_name=r.get("Scheme") or "MGNREGA",
            activity_status=stage, name=r.get("Local Name") or r.get("Work Name", ""),
            category=r.get("Theme", ""), sub_category=r.get("Permissible Work", ""), shape="point",
            coords=[pts], lat=lat, lng=lng, raw={**r, "geotags": pts, "spread_m": spread})
    with transaction.atomic():
        for gp, rows in by_gp.items():
            ExternalAsset.objects.filter(source=SOURCE, gp_code=gp).delete()
            ExternalAsset.objects.filter(source=SOURCE, asset_cd__in=list(rows)).delete()
            ExternalAsset.objects.bulk_create(rows.values())
    return {gp: len(rows) for gp, rows in by_gp.items()}


def load(stdout=None):
    """Every CSV in data/asset_csv/ (called by seed_demo)."""
    done = {}
    for f in sorted(FOLDER.glob("*.csv")) if FOLDER.exists() else []:
        skipped = {}
        try:
            done.update(load_file(f, skipped))
        except (OSError, ValueError) as e:
            if stdout:
                stdout.write(f"Asset CSV {f.name} not loaded: {e}")
        if stdout:
            for why, codes in skipped.items():
                stdout.write(f"Asset CSV {f.name}: {len(codes)} rows not loaded ({why})")
    if stdout and done:
        stdout.write("Asset CSV: " + ", ".join(f"{gp} {n} assets" for gp, n in done.items()))
    return done


class Command(BaseCommand):
    help = "Load completed assets from MoRD CSV files (data/asset_csv/ or one file)"

    def add_arguments(self, parser):
        parser.add_argument("path", nargs="?")

    def handle(self, *args, path=None, **kw):
        if not path:
            load(self.stdout)
            return
        skipped = {}
        try:
            done = load_file(path, skipped)
        except (OSError, ValueError) as e:
            raise CommandError(str(e))
        for why, codes in skipped.items():
            self.stdout.write(f"{len(codes)} rows not loaded ({why})")
        self.stdout.write(", ".join(f"{gp}: {n} assets" for gp, n in done.items()) or "no rows loaded")
