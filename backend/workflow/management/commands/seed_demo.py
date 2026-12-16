"""Create the demo accounts (idempotent). Passwords come from VGPP_DEMO_PASSWORD."""
import os
import sys

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand

from workflow import masters
from workflow.models import Profile

USERS = [
    ("sureli_planner", "gp", "Sureli GP Planner", "3310014060"),
    ("kanker_block", "block", "Block Programme Officer, Kanker", ""),
    ("kanker_district", "district", "District Programme Coordinator, Kanker", ""),
]


class Command(BaseCommand):
    help = "Create or update the VGPP demo accounts"

    def handle(self, *args, **opts):
        password = os.environ.get("VGPP_DEMO_PASSWORD", "demo-password")
        User = user_model = get_user_model()
        for username, role, name, gp in USERS:
            user, created = User.objects.get_or_create(username=username)
            if created or os.environ.get("VGPP_RESET_DEMO_PASSWORDS") == "1":
                user.set_password(password)
                user.save()
            Profile.objects.update_or_create(user=user, defaults=dict(
                role=role, display_name=name, state_code=masters.STATE["code"], district_code=masters.DISTRICT["code"],
                block_code=masters.BLOCK["code"] if role in ("block", "gp") else "", gp_code=gp))
            self.stdout.write(f"{'created' if created else 'updated'} {username} ({role})")
        from integrations.management.commands import load_places  # every place of India (first start only)
        from integrations.models import LocationCode
        bulk = "test" not in sys.argv and os.environ.get("VGPP_SKIP_BULK_DATA") != "1"  # tests use their own small data
        if bulk and LocationCode.objects.filter(level="village").count() < 1000:
            self.stdout.write("Loading the places of India (first start, about a minute) ...")
            load_places.load(self.stdout)
        # test Panchayat planners: username plannerdemomse_<NREGA GP code>, password from DEMO_PASSWORD
        for gp in ("2726009034", "2726009069", "3310014060"):
            place = masters.place("gp", gp)
            if not place:
                continue
            name = f"plannerdemomse_{gp}"
            u, made = user_model.objects.get_or_create(username=name)
            if made:
                u.set_password(os.environ.get("DEMO_PASSWORD", "change-me"))
                u.save()
            Profile.objects.update_or_create(user=u, defaults=dict(role="gp", display_name=f"{place['name']} GP Planner", state_code=gp[:2],
                                                                   district_code=gp[:4], block_code=gp[:7], gp_code=gp))
        # test Block and District logins for the same pilot Panchayats (MoRD, 26 Nov 2026):
        # blockdemomse_<NREGA block code> and districtdemomse_<NREGA district code>, password from DEMO_PASSWORD
        for role, code in (("block", "2726009"), ("district", "2726"), ("block", "3310014"), ("district", "3310")):
            place = masters.place(role, code)
            if not place:
                continue
            name = f"{role}demomse_{code}"
            u, made = user_model.objects.get_or_create(username=name)
            if made:
                u.set_password(os.environ.get("DEMO_PASSWORD", "change-me"))
                u.save()
            title = "Block Programme Officer" if role == "block" else "District Programme Coordinator"
            Profile.objects.update_or_create(user=u, defaults=dict(
                role=role, display_name=f"{title}, {place['name']}", state_code=code[:2], district_code=code[:4],
                block_code=code if role == "block" else "", gp_code=""))
        from integrations import codes  # NREGA codes of every known place (LGD codes come from the official mapping)
        codes.seed()
        from integrations import boundaries  # the built-in Sureli GP boundary, so the boundaries table is never empty
        from integrations.models import Boundary
        if not Boundary.objects.filter(kind="gp", code="3310014060").exists():
            boundaries.load_builtin()
        from integrations.management.commands import load_gp_boundaries  # GP outlines (Survey of India villages merged)
        if bulk:
            load_gp_boundaries.load(self.stdout)
        from integrations.management.commands import load_asset_csv  # completed assets MoRD sent as CSV (data/asset_csv/)
        load_asset_csv.load(self.stdout)
        call_command("create_admin", from_env=True, stdout=self.stdout)  # first System Admin from VGPP_ADMIN_USERNAME / _PASSWORD
        # demo State Admin (Chhattisgarh, Rajasthan) and Ministry Official logins, view only (GIZ process flow 8.4-8.5)
        for role, code, title in (("state", "33", "State Admin, Chhattisgarh"), ("state", "27", "State Admin, Rajasthan"), ("ministry", "", "Ministry Official")):
            if code and not masters.place("state", code):
                continue
            name = f"{role}demomse_{code}" if code else f"{role}demomse"
            u, made = user_model.objects.get_or_create(username=name)
            if made:
                u.set_password(os.environ.get("DEMO_PASSWORD", "change-me"))
                u.save()
            Profile.objects.update_or_create(user=u, defaults=dict(role=role, display_name=title, state_code=code,
                                                                   district_code="", block_code="", gp_code=""))
