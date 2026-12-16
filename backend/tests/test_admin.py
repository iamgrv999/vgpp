"""System Admin user management, audit log, and the State / Ministry overview (GIZ process flow 8.4-8.6)."""
import json
import os

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase

from workflow.models import AdminAudit

API = "/vbgramg/vgpp/api"
User = get_user_model()


class AdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)
        call_command("create_admin", "admin1", password="Admin12345")

    def login(self, user, pw):
        c = Client(enforce_csrf_checks=True)
        r = c.post(f"{API}/auth/login", json.dumps({"username": user, "password": pw}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        c.csrf = r.json()["csrf"]
        return c

    def call(self, c, method, path, data=None):
        fn = getattr(c, method)
        if data is not None:
            return fn(API + path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=c.csrf)
        return fn(API + path, HTTP_X_CSRFTOKEN=c.csrf)

    def test_add_change_reset_and_audit(self):
        a = self.login("admin1", "Admin12345")
        r = self.call(a, "post", "/admin/users", {"username": "bpo_kanker", "name": "BPO Kanker", "role": "block", "area_code": "3310014"})
        self.assertEqual(r.status_code, 200, r.content)
        pw = r.json()["password"]
        self.assertTrue(pw and len(pw) == 12)
        u = User.objects.get(username="bpo_kanker")
        self.assertEqual((u.profile.role, u.profile.state_code, u.profile.district_code, u.profile.block_code), ("block", "33", "3310", "3310014"))
        b = self.login("bpo_kanker", pw)
        self.assertEqual(self.call(b, "get", "/auth/me").json()["role"], "block")
        # duplicate username, missing area, wrong role
        self.assertEqual(self.call(a, "post", "/admin/users", {"username": "BPO_kanker", "name": "x", "role": "block", "area_code": "3310014"}).status_code, 409)
        self.assertEqual(self.call(a, "post", "/admin/users", {"username": "gp_x", "name": "x", "role": "gp", "area_code": ""}).status_code, 400)
        self.assertEqual(self.call(a, "post", "/admin/users", {"username": "gp_y", "name": "x", "role": "boss"}).status_code, 400)
        # switch off: the open session ends too
        r = self.call(a, "put", "/admin/users/bpo_kanker", {"active": False})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.call(b, "get", "/auth/me").status_code, 401)
        r = self.call(a, "post", "/admin/users/bpo_kanker/reset-password", {})
        self.assertTrue(r.json()["password"])
        acts = list(AdminAudit.objects.filter(target="bpo_kanker").values_list("action", flat=True))
        for x in ("user_created", "user_updated", "password_reset", "login"):
            self.assertIn(x, acts)
        self.assertFalse(any(pw in json.dumps(e.detail) for e in AdminAudit.objects.all()))  # never a password
        log = self.call(a, "get", "/admin/audit?target=bpo_kanker").json()
        self.assertGreaterEqual(log["total"], 4)

    def test_only_sysadmin_and_last_admin_kept(self):
        g = self.login("sureli_planner", "demo-password")
        self.assertEqual(self.call(g, "get", "/admin/users").status_code, 403)
        a = self.login("admin1", "Admin12345")
        self.assertEqual(self.call(a, "put", "/admin/users/admin1", {"active": False}).status_code, 400)
        self.assertEqual(self.call(a, "get", "/admin/users?q=sureli").json()["total"], 1)

    def test_state_overview_limited_to_state(self):
        a = self.login("admin1", "Admin12345")
        pw = self.call(a, "post", "/admin/users", {"username": "cg_state", "name": "State Admin CG", "role": "state", "area_code": "33"}).json()["password"]
        s = self.login("cg_state", pw)
        d = self.call(s, "get", "/overview?scope=27").json()  # another state: shown its own instead
        self.assertEqual(d["scope"], "33")
        self.assertEqual(d["child_level"], "district")
        self.assertTrue(any(r["code"] == "3310" for r in d["items"]))
        self.assertEqual(self.call(s, "get", "/admin/users").status_code, 403)
        d = self.call(s, "get", "/overview?scope=3310014").json()
        self.assertEqual(d["child_level"], "gp")
        self.assertIn("3310014060", [r["code"] for r in d["items"]])

    def test_state_and_ministry_view_a_panchayat(self):
        """GIZ 8.5: State (own state) and Ministry (all India) open a Panchayat's plan and resolution, view only."""
        from tests.test_phase3 import Phase3Tests
        t = Phase3Tests()
        t._testMethodName = "test_return_correct_resend_and_approve"
        Phase3Tests.setUp(t)
        rid = Phase3Tests.submitted(t)  # Sureli submits its Gram Sabha resolution
        a = self.login("admin1", "Admin12345")
        pw = self.call(a, "post", "/admin/users", {"username": "cg_state2", "name": "State Admin CG", "role": "state", "area_code": "33"}).json()["password"]
        s = self.login("cg_state2", pw)
        d = self.call(s, "get", "/overview/gp/3310014060").json()
        self.assertEqual(d["resolution"]["status"], "Submitted")
        self.assertEqual([w["no"] for w in d["annual"]], ["A1", "A2"])
        self.assertTrue(d["signed_pdf"])
        self.assertEqual(self.call(s, "get", f"/resolutions/{rid}/document").status_code, 200)
        self.assertEqual(self.call(s, "put", "/plans/gp/3310014060/2027-28", {"works": [], "annual_order": []}).status_code, 403)
        self.assertEqual(self.call(s, "post", f"/resolutions/{rid}/print-closed").status_code, 403)
        self.assertEqual(self.call(s, "get", "/overview/gp/2726009034").status_code, 403)  # another state
        m = self.login("ministrydemomse", os.environ.get("DEMO_PASSWORD", "change-me"))
        self.assertEqual(self.call(m, "get", "/overview/gp/3310014060").status_code, 200)
        self.assertEqual(self.call(self.login("sureli_planner", "demo-password"), "get", "/overview/gp/3310014060").status_code, 403)
