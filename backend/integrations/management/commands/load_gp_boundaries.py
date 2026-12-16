"""Load the Gram Panchayat outlines from data/gp_boundaries.json.gz (done on the first start by seed_demo).

The outlines were built from the Survey of India village boundary database: the villages of each Gram Panchayat
(matched by LGD village code to the MoRD master file) merged into one outline. Source and terms of use: Survey of India.

    python manage.py load_gp_boundaries            # load what is missing (and refresh Sureli's sample outline)
    python manage.py load_gp_boundaries --export   # write the file from the database (maintainers)
"""
import gzip
import json

from django.conf import settings
from django.core.management.base import BaseCommand

from integrations import boundaries
from integrations.models import Boundary

FILE = settings.DATA_DIR / "gp_boundaries.json.gz"
SOURCE = "Survey of India"


def load(stdout=None):
    if not FILE.exists():
        return 0
    rows = json.loads(gzip.open(FILE, "rt", encoding="utf-8").read())
    have = {b.code: b.source for b in Boundary.objects.filter(kind="gp")}
    n = 0
    for r in rows:
        if r["code"] in have and have[r["code"]].startswith(SOURCE):
            continue
        boundaries.save("gp", r["code"], r["name"], r["geometry"], parent=r["code"][:7], source=r["source"])
        n += 1
    if stdout:
        stdout.write(f"GP boundaries: {n} loaded")
    return n


class Command(BaseCommand):
    help = "Load GP outlines from data/gp_boundaries.json.gz"

    def add_arguments(self, p):
        p.add_argument("--export", action="store_true")

    def handle(self, export=False, **o):
        if not export:
            load(self.stdout)
            return
        rows = [{"code": b.code, "name": b.name, "source": b.source, "geometry": b.geometry}
                for b in Boundary.objects.filter(kind="gp", source__startswith=SOURCE).order_by("code")]
        with gzip.open(FILE, "wt", encoding="utf-8", compresslevel=9) as f:
            f.write(json.dumps(rows, separators=(",", ":")))
        self.stdout.write(f"written {len(rows)} outlines to {FILE}")
