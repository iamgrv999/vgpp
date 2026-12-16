"""Make (or reset) a System Admin login, who then adds every other login on the User Management page.

    python manage.py create_admin <username>                    # asks for the password
    python manage.py create_admin <username> --password <pw>    # for scripts
    python manage.py create_admin --from-env                    # VGPP_ADMIN_USERNAME / VGPP_ADMIN_PASSWORD; only if missing (start-up)
"""
import getpass
import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from ninja.errors import HttpError

from workflow.admin_api import USERNAME_RE, check_password
from workflow.models import AdminAudit, Profile


def make(username, password, reset=True):
    if not USERNAME_RE.match(username or ""):
        raise CommandError("The username needs 3 to 60 letters, numbers or . _ @ - (no spaces).")
    try:
        check_password(password or "")
    except HttpError as e:
        raise CommandError(str(e))
    User = get_user_model()
    u, made = User.objects.get_or_create(username=username)
    if not made and not reset:
        return False
    u.set_password(password)
    u.is_active = True
    u.save()
    Profile.objects.update_or_create(user=u, defaults=dict(role="sysadmin", display_name="System Admin", state_code="",
                                                           district_code="", block_code="", gp_code=""))
    AdminAudit.objects.create(actor="(server command)", action="user_created" if made else "password_reset", target=username,
                              detail={"role": "sysadmin", "via": "create_admin"})
    return True


class Command(BaseCommand):
    help = "Make or reset a System Admin login"

    def add_arguments(self, parser):
        parser.add_argument("username", nargs="?")
        parser.add_argument("--password")
        parser.add_argument("--from-env", action="store_true")

    def handle(self, *args, username=None, password=None, from_env=False, **kw):
        if from_env:
            username, password = os.environ.get("VGPP_ADMIN_USERNAME", "").strip(), os.environ.get("VGPP_ADMIN_PASSWORD", "")
            if not (username and password):
                return
            if make(username, password, reset=False):
                self.stdout.write(f"System Admin login {username} made from .env")
            return
        if not username:
            raise CommandError("Give the username: python manage.py create_admin <username>")
        if not password:
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Password again: "):
                raise CommandError("The two passwords differ.")
        make(username, password)
        self.stdout.write(f"System Admin login {username} is ready.")
