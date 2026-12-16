"""Load every State, District, Block, Gram Panchayat and village (NREGA code, LGD code, English name)
from data/places.csv.gz. Done automatically on the first start (seed_demo) when the table is empty,
so a fresh install knows every place of India without any other file.

    python manage.py load_places            # load what is missing
    python manage.py load_places --export   # write data/places.csv.gz from the database (maintainers)
"""
import csv
import gzip

from django.conf import settings
from django.core.management.base import BaseCommand

from integrations.models import LocationCode

FILE = settings.DATA_DIR / "places.csv.gz"


def load(stdout=None):
    if not FILE.exists():
        return 0
    have = set(LocationCode.objects.values_list("level", "nrega_code"))
    new = []
    with gzip.open(FILE, "rt", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if (r["level"], r["nrega_code"]) not in have:
                new.append(LocationCode(level=r["level"], nrega_code=r["nrega_code"], lgd_code=r["lgd_code"], name=r["name"]))
    LocationCode.objects.bulk_create(new, batch_size=5000)
    if stdout:
        stdout.write(f"places: {len(new)} added")
    return len(new)


class Command(BaseCommand):
    help = "Load the places of India from data/places.csv.gz"

    def add_arguments(self, p):
        p.add_argument("--export", action="store_true")

    def handle(self, export=False, **o):
        if not export:
            load(self.stdout)
            return
        with gzip.open(FILE, "wt", encoding="utf-8", newline="", compresslevel=9) as f:
            w = csv.writer(f)
            w.writerow(["level", "nrega_code", "lgd_code", "name"])
            for r in LocationCode.objects.order_by("level", "nrega_code").iterator(chunk_size=20000):
                w.writerow([r.level, r.nrega_code, r.lgd_code, r.name])
        self.stdout.write(f"written {FILE}")
