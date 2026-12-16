"""Load the NREGA -> LGD code mapping into the LocationCode table.

Two file formats are read (the format is detected from the header row):

1. The MoRD master file (VBGRAMG_MASTER_DATA_*.csv, '|' separated, one row per village), with the columns
   STATE_CODE, DISTRICT_CODE, BLOCK_CODE, PANCHAYAT_CODE, ... LGD_ST_Code, LGD_Dist_Code, LGD_Block_Code, LGD_Panch_Code.
2. A small CSV with the columns  level,nrega_code,lgd_code,name   (level = state, district, block or gp).

    python manage.py load_location_codes VBGRAMG_MASTER_DATA_repaired_utf8.csv              # all states
    python manage.py load_location_codes VBGRAMG_MASTER_DATA_repaired_utf8.csv --state 33   # Chhattisgarh only

Under Docker, copy the file into the backend container first:
    docker compose cp VBGRAMG_MASTER_DATA_repaired_utf8.csv backend:/app/var/
    docker compose exec backend python manage.py load_location_codes /app/var/VBGRAMG_MASTER_DATA_repaired_utf8.csv

Running it again updates the codes; nothing else changes.
"""
import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from integrations.models import LocationCode

LEVELS = {"state", "district", "block", "gp"}
# master file: level -> (NREGA code column, NREGA name column, LGD code column)
MASTER = {"state": ("STATE_CODE", "STATE_NAME", "LGD_ST_Code"),
          "district": ("DISTRICT_CODE", "DISTRICT_NAME", "LGD_Dist_Code"),
          "block": ("BLOCK_CODE", "BLOCK_NAME", "LGD_Block_Code"),
          "gp": ("PANCHAYAT_CODE", "PANCHAYAT_NAME", "LGD_Panch_Code")}


def read_master(f, states):
    """Unique (level, nrega, lgd, name) from the village-level master file, plus a list of problems."""
    out, clash = {}, set()
    for r in csv.DictReader(f, delimiter="|"):
        if states and r["STATE_CODE"].strip() not in states:
            continue
        for level, (code, name, lgd) in MASTER.items():
            c, l = r[code].strip(), r[lgd].strip()
            if not c.isdigit() or not l.isdigit():
                continue  # a few villages have no LGD Panchayat code
            key = (level, c)
            if key in out and out[key][0] != l:
                clash.add(key)
            out.setdefault(key, (l, r[name].strip()))
    return out, clash


def read_simple(f):
    rows = list(csv.DictReader(f))
    bad = [i for i, r in enumerate(rows, 2) if (r.get("level") or "").strip().lower() not in LEVELS
           or not (r.get("nrega_code") or "").strip().isdigit() or not (r.get("lgd_code") or "").strip().isdigit()]
    if bad:
        raise CommandError(f"Rows with a wrong level or non-numeric code: {bad[:20]}")
    return {(r["level"].strip().lower(), r["nrega_code"].strip()): (r["lgd_code"].strip(), (r.get("name") or "").strip())
            for r in rows}, set()


class Command(BaseCommand):
    help = "Load NREGA to LGD codes (MoRD master file or a level,nrega_code,lgd_code,name CSV)"

    def add_arguments(self, parser):
        parser.add_argument("csv_file")
        parser.add_argument("--state", action="append", help="NREGA state code to load (repeatable). Default: all")

    def handle(self, csv_file, state, **o):
        import os
        if not os.path.isfile(csv_file):
            raise CommandError(f"File not found: {csv_file}. Give the full path, in quotes if it has spaces.")
        with open(csv_file, newline="", encoding="utf-8-sig") as f:
            head = f.readline()
            f.seek(0)
            if "PANCHAYAT_CODE" in head and "LGD_Panch_Code" in head:
                codes, clash = read_master(f, set(state or []))
            elif "nrega_code" in head:
                codes, clash = read_simple(f)
            else:
                raise CommandError("Unknown file format. Expected the MoRD master file or the columns level,nrega_code,lgd_code,name.")
        if not codes:
            raise CommandError("No codes found in the file" + (f" for state {', '.join(state)}" if state else "") + ".")
        objs = [LocationCode(level=lv, nrega_code=c, lgd_code=l, name=n[:120]) for (lv, c), (l, n) in codes.items() if (lv, c) not in clash]
        with transaction.atomic():
            LocationCode.objects.bulk_create(objs, batch_size=2000, update_conflicts=True,
                                             unique_fields=["level", "nrega_code"], update_fields=["lgd_code", "name"])
        by = {lv: sum(1 for k in codes if k[0] == lv) for lv in MASTER}
        self.stdout.write(f"Loaded {len(objs)} codes: " + ", ".join(f"{n} {lv}" for lv, n in by.items()))
        if clash:
            self.stdout.write(f"Skipped {len(clash)} codes that point to more than one LGD code, e.g. {sorted(clash)[:5]}")
