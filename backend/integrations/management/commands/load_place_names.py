"""Set the English names of States, Districts, Blocks and Gram Panchayats from the NREGA master CSVs.

    python manage.py load_place_names <folder with nrega_states_*.csv, nrega_districts_*.csv, nrega_blocks_*.csv, nrega_panchayats_*.csv>

The MoRD master file sometimes has names in Hindi; the screens are English only, so the English NREGA names win.
"""
import csv
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from integrations.models import LocationCode

FILES = [("state", "nrega_states_*.csv", "State_Code", ("State_Name",)),
         ("district", "nrega_districts_*.csv", "District_Code", ("Dt_Name_Eng", "District_Name")),
         ("block", "nrega_blocks_*.csv", "Block_Code", ("Blk_Name_Eng", "Block_Name")),
         ("gp", "nrega_panchayats_*.csv", "Panchayat_Code", ("Panch_Name_Eng", "Panchayat_Name"))]


class Command(BaseCommand):
    help = "Load English place names from the NREGA master CSVs"

    def add_arguments(self, p):
        p.add_argument("folder")

    def handle(self, folder, **o):
        d = Path(folder)
        if not d.is_dir():
            raise CommandError(f"{d} is not a folder")
        for level, pattern, code_col, name_cols in FILES:
            files = sorted(d.glob(pattern))
            if not files:
                self.stdout.write(f"{level}: no {pattern}, skipped")
                continue
            names = {}
            with open(files[-1], encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    n = next((r[c].strip() for c in name_cols if (r.get(c) or "").strip()), "")
                    if n and r.get(code_col):
                        names[r[code_col].strip()] = n[:120]
            rows = [r for r in LocationCode.objects.filter(level=level).only("id", "nrega_code", "name") if r.nrega_code in names]
            changed = [r for r in rows if r.name != names[r.nrega_code]]
            for r in changed:
                r.name = names[r.nrega_code]
            with transaction.atomic():
                LocationCode.objects.bulk_update(changed, ["name"], batch_size=2000)
            self.stdout.write(f"{level}: {len(changed)} names updated ({len(rows)} matched)")
        load_villages(d, self.stdout)


def load_villages(folder, stdout):
    """Villages (needed for the NRIS temporary work ID): NREGA village code -> LGD village code and English name."""
    files = sorted(Path(folder).glob("nrega_villages_*.csv"))
    if not files:
        stdout.write("village: no nrega_villages_*.csv, skipped")
        return
    LocationCode.objects.filter(level="village").delete()  # reloaded whole (English LGD names)
    have = set()
    new = []
    with open(files[-1], encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            code = (r.get("Village_Code") or "").strip()
            if code and code not in have:
                have.add(code)
                new.append(LocationCode(level="village", nrega_code=code, lgd_code=(r.get("LGD_Village_Code") or "").strip()[:12],
                                        name=((r.get("LGD_Village_Name") or r.get("Vill_Name_Eng") or r.get("Village_Name") or "").strip())[:120]))
    LocationCode.objects.bulk_create(new, batch_size=5000)
    stdout.write(f"village: {len(new)} added")
