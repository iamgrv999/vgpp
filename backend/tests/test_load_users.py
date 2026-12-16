import os
import tempfile
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

HEAD = "username,password,role,name,nrega_state_code,nrega_district_code,nrega_block_code,nrega_gp_code\n"


class LoadUsersTest(TestCase):
    def load(self, body, *args):
        fd, path = tempfile.mkstemp(suffix=".csv")
        os.close(fd)
        with open(path, "w", encoding="utf-8-sig") as f:
            f.write(HEAD + body)
        try:
            out = StringIO()
            call_command("load_users", path, *args, stdout=out)
            return out.getvalue()
        finally:
            os.remove(path)

    def test_loads_once_and_keeps_changed_passwords(self):
        body = ("block_x,Secret#1,Block,X,33,3310,3310014,\n"
                "grampanchayat_y,Secret#1,Gram Panchayat,Y,33,3310,3310014,3310014060\n")
        self.assertIn("2 added", self.load(body))
        u = User.objects.get(username="block_x")
        self.assertTrue(u.check_password("Secret#1"))
        self.assertNotIn("Secret#1", u.password)
        self.assertEqual((u.profile.role, u.profile.block_code, u.profile.gp_code), ("block", "3310014", ""))
        u.set_password("changed")
        u.save()
        self.assertIn("0 added", self.load(body))
        self.assertTrue(User.objects.get(username="block_x").check_password("changed"))
        self.load(body, "--reset")
        self.assertTrue(User.objects.get(username="block_x").check_password("Secret#1"))

    def test_bad_line_loads_nothing(self):
        with self.assertRaises(CommandError):
            self.load("block_x,Secret#1,Block,X,33,3310,3310014,\ngp_z,Secret#1,Gram Panchayat,Z,33,3310,3310014,3.31E+09\n")
        self.assertFalse(User.objects.filter(username="block_x").exists())
