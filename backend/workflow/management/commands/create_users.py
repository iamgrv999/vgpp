"""Create a login for every District, Block and Gram Panchayat from the MoRD master file, and write them to a CSV.

    python manage.py create_users VBGRAMG_MASTER_DATA_repaired_utf8.csv --out ..\\..\\vgpp_user_logins.csv
    python manage.py create_users <file> --state 33 --out <csv>        # one state (default: 33, Chhattisgarh)
    python manage.py create_users <file> --all-states --out <csv>      # every state (about 2.8 lakh logins)

Usernames: district_<name>, block_<name>, grampanchayat_<name> (lowercase, other characters become "_").
A name used twice gets its parent's name added (block_kanker_kanker -> block name + district name), then the code.
Every login gets the same password: --password, else VGPP_DEFAULT_USER_PASSWORD in .env, else a random one.
Running it again updates the areas and sets the password again; it never deletes a user.

The CSV holds passwords: keep it outside the code folder (never in a zip or in git).
"""
import csv
import os
import re
import secrets
from collections import Counter

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from workflow.models import Profile

ROLE = {"district": "district", "block": "block", "gp": "gp"}
PREFIX = {"district": "district", "block": "block", "gp": "grampanchayat"}
LABEL = {"district": "District", "block": "Block", "gp": "Gram Panchayat"}


def slug(s):
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", str(s or "").strip().lower())).strip("_") or "x"


def read_master(path, state):
    """Units (level, NREGA code) -> row of names and codes, from the '|' separated master file (one row per village)."""
    units = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, delimiter="|"):
            if state and r["STATE_CODE"].strip() != state:
                continue
            base = {k: (r.get(k) or "").strip() for k in ("STATE_CODE", "STATE_NAME", "DISTRICT_CODE", "DISTRICT_NAME", "BLOCK_CODE",
                                                           "BLOCK_NAME", "PANCHAYAT_CODE", "PANCHAYAT_NAME", "LGD_ST_Code",
                                                           "LGD_Dist_Code", "LGD_Block_Code", "LGD_Panch_Code")}
            units.setdefault(("district", base["DISTRICT_CODE"]), base)
            units.setdefault(("block", base["BLOCK_CODE"]), base)
            units.setdefault(("gp", base["PANCHAYAT_CODE"]), base)
    return units


def usernames(units):
    """Unique username per unit: name, then + parent name, then + grandparent name, then + code."""
    chain = {"district": ["DISTRICT_NAME", "STATE_NAME"], "block": ["BLOCK_NAME", "DISTRICT_NAME", "STATE_NAME"],
             "gp": ["PANCHAYAT_NAME", "BLOCK_NAME", "DISTRICT_NAME"]}
    code_col = {"district": "DISTRICT_CODE", "block": "BLOCK_CODE", "gp": "PANCHAYAT_CODE"}
    out = {}
    for level in ("district", "block", "gp"):
        keys = [k for k in units if k[0] == level]
        depth = {k: 1 for k in keys}
        while True:
            name = {k: PREFIX[level] + "_" + "_".join(slug(units[k][c]) for c in chain[level][:depth[k]])
                    if depth[k] <= len(chain[level]) else
                    PREFIX[level] + "_" + slug(units[k][chain[level][0]]) + "_" + units[k][code_col[level]] for k in keys}
            seen = Counter(name.values())
            clash = [k for k in keys if seen[name[k]] > 1 and depth[k] <= len(chain[level])]
            if not clash:
                break
            for k in clash:
                depth[k] += 1
        out.update(name)
    return out


class Command(BaseCommand):
    help = "Create District, Block and Gram Panchayat logins from the master file and write them to a CSV."

    def add_arguments(self, p):
        p.add_argument("master")
        p.add_argument("--out", required=True, help="CSV to write (keep it outside the code folder)")
        p.add_argument("--state", default="33", help="NREGA state code (default 33, Chhattisgarh)")
        p.add_argument("--all-states", action="store_true")
        p.add_argument("--password", default="")

    def handle(self, *a, **o):
        if not os.path.exists(o["master"]):
            raise CommandError(f"Not found: {o['master']}")
        out = os.path.abspath(o["out"])
        from django.conf import settings
        if out.startswith(str(settings.BASE_DIR.parent)):
            raise CommandError("Write the CSV outside the code folder (it holds passwords).")
        units = read_master(o["master"], None if o["all_states"] else o["state"])
        if not units:
            raise CommandError("No rows for this state in the master file.")
        names = usernames(units)
        password = o["password"] or os.environ.get("VGPP_DEFAULT_USER_PASSWORD", "") or secrets.token_urlsafe(9)
        hashed = make_password(password)  # one password for all, so it is hashed once
        User = get_user_model()
        with transaction.atomic():
            existing = {u.username: u for u in User.objects.filter(username__in=names.values())}
            User.objects.bulk_create([User(username=n, password=hashed, is_active=True) for n in names.values() if n not in existing],
                                     batch_size=2000)
            User.objects.filter(username__in=list(names.values())).update(password=hashed, is_active=True)
            ids = dict(User.objects.filter(username__in=names.values()).values_list("username", "id"))
            profs = {p.user_id: p for p in Profile.objects.filter(user_id__in=ids.values())}
            new, upd = [], []
            for (level, code), r in units.items():
                uid = ids[names[(level, code)]]
                nm = {"district": r["DISTRICT_NAME"], "block": r["BLOCK_NAME"], "gp": r["PANCHAYAT_NAME"]}[level]
                vals = dict(role=ROLE[level], display_name=f"{nm.title()} {LABEL[level]}"[:120], state_code=r["STATE_CODE"],
                            district_code=r["DISTRICT_CODE"], block_code=r["BLOCK_CODE"] if level != "district" else "",
                            gp_code=r["PANCHAYAT_CODE"] if level == "gp" else "")
                if uid in profs:
                    for k, v in vals.items():
                        setattr(profs[uid], k, v)
                    upd.append(profs[uid])
                else:
                    new.append(Profile(user_id=uid, **vals))
            Profile.objects.bulk_create(new, batch_size=2000)
            Profile.objects.bulk_update(upd, list(vals), batch_size=2000)
        order = {"district": 0, "block": 1, "gp": 2}
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["username", "password", "role", "name", "state", "district", "block", "gram_panchayat",
                        "nrega_state_code", "nrega_district_code", "nrega_block_code", "nrega_gp_code",
                        "lgd_state_code", "lgd_district_code", "lgd_block_code", "lgd_gp_code"])
            for (level, code), r in sorted(units.items(), key=lambda kv: (kv[1]["STATE_CODE"], kv[1]["DISTRICT_CODE"],
                                                                         order[kv[0][0]], kv[0][1])):
                blk, gp = level != "district", level == "gp"
                w.writerow([names[(level, code)], password, LABEL[level], {"district": r["DISTRICT_NAME"], "block": r["BLOCK_NAME"],
                            "gp": r["PANCHAYAT_NAME"]}[level], r["STATE_NAME"], r["DISTRICT_NAME"], r["BLOCK_NAME"] if blk else "",
                            r["PANCHAYAT_NAME"] if gp else "", r["STATE_CODE"], r["DISTRICT_CODE"], r["BLOCK_CODE"] if blk else "",
                            r["PANCHAYAT_CODE"] if gp else "", r["LGD_ST_Code"], r["LGD_Dist_Code"],
                            r["LGD_Block_Code"] if blk else "", r["LGD_Panch_Code"] if gp else ""])
        c = Counter(k[0] for k in units)
        self.stdout.write(f"{c['district']} district, {c['block']} block and {c['gp']} Gram Panchayat logins "
                          f"({len(new)} new). List written to {out}")
