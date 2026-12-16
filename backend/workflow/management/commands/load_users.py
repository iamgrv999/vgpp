"""Load logins from a CSV (the file create_users writes) into the database. Safe to run on every start.

    python manage.py load_users <csv>             # adds the logins that are missing; existing passwords are kept
    python manage.py load_users <csv> --reset     # also sets the passwords of existing logins to the CSV's

Needed columns: username, password, role (District, Block or Gram Panchayat), name, nrega_state_code,
nrega_district_code, nrega_block_code, nrega_gp_code. Passwords are stored only as hashes.
The CSV holds plain passwords: keep it outside the code folder and delete the server copy after loading.
"""
import csv
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from workflow.models import Profile

ROLES = {"district": ("district", "District"), "block": ("block", "Block"), "gram panchayat": ("gp", "Gram Panchayat"),
         "gp": ("gp", "Gram Panchayat")}
CODE_LENGTH = {"state_code": 2, "district_code": 4, "block_code": 7, "gp_code": 10}
NEEDED = {"username", "password", "role", "name", "nrega_state_code", "nrega_district_code", "nrega_block_code", "nrega_gp_code"}


def read_rows(path):
    """{username: (password, profile values)}; stops at the first bad line so nothing is half loaded."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = NEEDED - set(reader.fieldnames or [])
        if missing:
            raise CommandError(f"The CSV lacks the column(s): {', '.join(sorted(missing))}")
        out = {}
        for line, r in enumerate(reader, 2):
            name, password = (r["username"] or "").strip(), r["password"] or ""
            role = ROLES.get((r["role"] or "").strip().lower())
            codes = {k: (r[f"nrega_{k}"] or "").strip() for k in CODE_LENGTH}
            wanted = {"district": ("state_code", "district_code"), "block": ("state_code", "district_code", "block_code"),
                      "gp": tuple(CODE_LENGTH)}.get(role[0] if role else "", ())
            if not name or len(name) > 150 or not password or not role \
                    or any(not (codes[k].isdigit() and len(codes[k]) == CODE_LENGTH[k]) for k in wanted):
                raise CommandError(f"Line {line}: check the username, password, role and NREGA codes "
                                   "(if the file was saved from Excel, long codes may have been changed).")
            if name in out:
                raise CommandError(f"Line {line}: the username {name} appears twice.")
            profile = dict(role=role[0], display_name=f"{(r['name'] or '').strip().title()} {role[1]}"[:120],
                           **{k: codes[k] if k in wanted else "" for k in CODE_LENGTH})
            out[name] = (password, profile)
    return out


class Command(BaseCommand):
    help = "Load District, Block and Gram Panchayat logins from a CSV into the database."

    def add_arguments(self, p):
        p.add_argument("csv")
        p.add_argument("--reset", action="store_true", help="also reset the passwords of logins that already exist")

    def handle(self, *a, **o):
        if not os.path.exists(o["csv"]):
            raise CommandError(f"Not found: {o['csv']}")
        rows = read_rows(o["csv"])
        User = get_user_model()
        hashes = {}

        def hashed(password):  # the same password is hashed once (hashing is deliberately slow)
            if password not in hashes:
                hashes[password] = make_password(password)
            return hashes[password]

        with transaction.atomic():
            existing = dict(User.objects.values_list("username", "id"))
            new = [n for n in rows if n not in existing]
            User.objects.bulk_create([User(username=n, password=hashed(rows[n][0]), is_active=True) for n in new], batch_size=2000)
            if o["reset"]:
                users = [u for u in User.objects.all() if u.username in rows and u.username not in new]
                for u in users:
                    u.password = hashed(rows[u.username][0])
                User.objects.bulk_update(users, ["password"], batch_size=500)
            ids = dict(User.objects.values_list("username", "id"))
            have = set(Profile.objects.values_list("user_id", flat=True))
            Profile.objects.bulk_create([Profile(user_id=ids[n], **rows[n][1]) for n in rows if ids[n] not in have], batch_size=2000)
        self.stdout.write(f"{len(rows)} logins in the file: {len(new)} added, {len(rows) - len(new)} already there"
                          + (" (passwords reset)" if o["reset"] else ""))
