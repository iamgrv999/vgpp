"""Refresh data from the government APIs (for cron / a scheduler on the server).

    python manage.py sync_external                 # everything: estimates + each map-ready GP
    python manage.py sync_external estimates
    python manage.py sync_external works                   # NREGA permissible works of the state (limits, shape)
    python manage.py sync_external egramswaraj --gp 3310014060
    python manage.py sync_external ejal --gp 3310014060    # runs e-Jal again (slow on the first run)
    python manage.py sync_external nris                    # NRIS rural assets of each map-ready GP
    python manage.py sync_external nris_ids                # ask NRIS again for missing work IDs

Suggested server schedule: estimates daily, eGramSwaraj and Jal Shakti nightly. e-Jal is not refreshed
automatically; it runs when a planner asks for recommendations or when an admin presses Refresh.
"""
from django.core.management.base import BaseCommand

from integrations import sync
from workflow import masters


class Command(BaseCommand):
    help = "Refresh data from the government APIs into the VGPP database"

    def add_arguments(self, parser):
        parser.add_argument("source", nargs="?", choices=["estimates", "works", "egramswaraj", "jalshakti", "ejal", "nris", "nris_ids", "all"], default="all")
        parser.add_argument("--gp", action="append", help="NREGA GP code (repeatable). Default: all map-ready GPs")

    def handle(self, source, gp, **opts):
        gps = gp or [p["code"] for p in masters.panchayats(masters.BLOCK["code"]) if p["active"]]
        jobs = []
        if source in ("all", "estimates"):
            jobs.append(("estimates", masters.STATE["code"]))
        if source == "works" or (source == "all" and sync.clients.mode("works") == "live"):
            jobs.append(("works", masters.STATE["code"]))
        if source == "nris_ids":
            jobs.append(("nris_ids", "all"))
        for s in (["egramswaraj", "jalshakti", "nris"] if source == "all" else [source] if source not in ("estimates", "works", "nris_ids") else []):
            jobs += [(s, g) for g in gps]
        failed = 0
        for s, scope in jobs:
            result = sync.JOBS[s](scope)
            ok = getattr(result, "ok", None)
            if ok is None:  # e-Jal returns the Recommendation
                ok = result.status == "done"
            msg = getattr(result, "message", "") or getattr(result, "error", "") or f"{len(getattr(result, 'works', []))} works"
            failed += not ok
            self.stdout.write(f"{'OK  ' if ok else 'FAIL'} {s:12} {scope:11} {msg}")
        if failed:
            raise SystemExit(1)
