"""Put one Panchayat back to "planned and plotted, resolution not yet approved", for demonstrating the full flow.

    python manage.py demo_reset_gp 3310014060            # FY 2027-28
    python manage.py demo_reset_gp 3310014060 --fy 2027-28

The plan (works, locations, annual order) is kept. Every resolution of that Panchayat for the year, at any stage
(approved, submitted, under Block or District review), is marked deleted, like a deleted resolution in the portal:
the row, its code and its history stay in the database, so the code is never reused. Its notifications are removed.
The Panchayat can then approve, print, upload and submit a new resolution. Take a database backup first.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from workflow.models import Notification, Plan, Resolution, ResolutionEvent


class Command(BaseCommand):
    help = "Demo only: reopen a Panchayat's plan (keep the works, mark its resolutions deleted)"

    def add_arguments(self, parser):
        parser.add_argument("gp")
        parser.add_argument("--fy", default="2027-28")

    def handle(self, *args, gp, fy, **kw):
        plan = Plan.objects.filter(level="gp", unit_code=gp, fy=fy).first()
        if not plan:
            raise CommandError(f"No plan for {gp} in {fy}.")
        with transaction.atomic():
            rs = list(Resolution.objects.filter(level="gp", unit_code=gp, fy=fy, deleted_at__isnull=True))
            for r in rs:
                r.deleted_at = timezone.now()
                r.save(update_fields=["deleted_at"])
                ResolutionEvent.objects.create(resolution=r, action="deleted", detail={"via": "demo_reset_gp", "status": r.status})
            n = Notification.objects.filter(resolution__in=rs).delete()[0]
        plotted = sum(1 for w in plan.works if w.get("lat") is not None or w.get("line") or w.get("area"))
        self.stdout.write(f"{gp} {fy}: {len(rs)} resolution(s) marked deleted ({', '.join(r.status for r in rs) or 'none'}), "
                          f"{n} notification(s) removed. Plan kept: {len(plan.works)} works, {plotted} plotted, {len(plan.annual_order)} in the annual plan.")
