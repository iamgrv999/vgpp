"""MoM of 23 Nov 2026, point 2: New Requirements (Step 2), VGPP Planning (Steps 4-5) and Approval stay in sync.

The server copy of the plan is the record for every step. These tests walk one plan through
Step 2 edits -> Step 4 plotting -> Step 5 annual plan -> approval, and check that each step sees the
same works, and that no step can leave the others in a state they cannot show."""
import json

from django.core.management import call_command
from django.test import Client, TestCase

from tests.test_approval import API, FY, GP, WORKS
from workflow.models import Plan, Resolution

URL = f"/plans/gp/{GP}/{FY}"


class SyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def setUp(self):
        self.c = Client(enforce_csrf_checks=True)
        r = self.c.post(f"{API}/auth/login", json.dumps({"username": "sureli_planner", "password": "demo-password"}), content_type="application/json")
        self.csrf = r.json()["csrf"]

    def call(self, method, path, data=None):
        fn = getattr(self.c, method)
        if data is not None:
            return fn(API + path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=self.csrf)
        return fn(API + path, HTTP_X_CSRFTOKEN=self.csrf)

    def put(self, works, annual, base=None):
        body = {"works": works, "annual_order": list(annual)}
        if base is not None:
            body["base"] = base
        return self.call("put", URL, body)

    def plan(self):
        return self.call("get", URL).json()

    def open_res(self):
        r = self.call("post", "/resolutions/open", {"level": "gp", "unit": GP, "fy": FY})
        return r

    # ---- Step 2 -> Step 5: removing a requirement --------------------------------------------------------
    def test_removed_work_must_leave_the_annual_plan(self):
        at = self.put(WORKS, ["R101", "R102"]).json()["updated_at"]
        # a stale annual plan that still lists the removed work is refused, so Step 5 never shows a missing work
        r = self.put(WORKS[1:], ["R101", "R102"], at)
        self.assertEqual(r.status_code, 400)
        # Step 2 removes it from both lists together (what the page sends)
        r = self.put(WORKS[1:], ["R102"], at)
        self.assertEqual(r.status_code, 200, r.content)
        p = self.plan()
        self.assertEqual([w["id"] for w in p["works"]], ["R102", "R103"])
        self.assertEqual(p["annual_order"], ["R102"])
        cert = self.call("get", URL + "/certificate").json()["document"]
        self.assertEqual([w["local"] for w in cert["annex_a"]], ["Koliyari shelter"])

    # ---- Step 2 edit -> Step 4/5/certificate ---------------------------------------------------------------
    def test_edited_name_and_quantity_reach_planning_and_certificate(self):
        at = self.put(WORKS, ["R101", "R102"]).json()["updated_at"]
        works = [dict(WORKS[0], local="Sureli main canal", qty=180)] + WORKS[1:]
        r = self.put(works, ["R101", "R102"], at)
        self.assertEqual(r.status_code, 200, r.content)
        w = next(x for x in self.plan()["works"] if x["id"] == "R101")
        self.assertEqual((w["local"], w["qty"]), ("Sureli main canal", 180))
        self.assertEqual(w["line"], WORKS[0]["line"])  # the edit keeps the plotted location
        row = self.call("get", URL + "/certificate").json()["document"]["annex_a"][0]
        self.assertEqual((row["local"], row["qty_n"]), ("Sureli main canal", 180))

    # ---- Step 5 needs plotted works ---------------------------------------------------------------------
    def test_unplotted_work_cannot_enter_the_annual_plan(self):
        unplotted = {k: v for k, v in WORKS[2].items() if k not in ("lat", "lng")}
        r = self.put(WORKS[:2] + [unplotted], ["R101", "R103"])
        self.assertEqual(r.status_code, 400)
        self.assertIn("Plot", r.json()["detail"])
        self.assertEqual(self.put(WORKS[:2] + [unplotted], ["R101"]).status_code, 200)  # in the perspective plan it is fine

    def test_annual_work_keeps_its_location(self):
        at = self.put(WORKS, ["R101", "R102"]).json()["updated_at"]
        moved = {k: v for k, v in WORKS[1].items() if k not in ("lat", "lng")}
        r = self.put([WORKS[0], moved, WORKS[2]], ["R101", "R102"], at)
        self.assertEqual(r.status_code, 400)
        # taken out of the annual plan first, the location can be cleared
        self.assertEqual(self.put([WORKS[0], moved, WORKS[2]], ["R101"], at).status_code, 200)

    def test_approval_refuses_unplotted_annual_works_saved_earlier(self):
        unplotted = {k: v for k, v in WORKS[2].items() if k not in ("lat", "lng")}
        Plan.objects.create(level="gp", unit_code=GP, fy=FY, works=[WORKS[0], unplotted], annual_order=["R101", "R103"])
        r = self.open_res()
        self.assertEqual(r.status_code, 400)
        self.assertIn("Mandavi pond", r.json()["detail"])

    # ---- Step 5 -> Approval -------------------------------------------------------------------------------
    def test_changes_while_draft_reach_the_approved_snapshot(self):
        at = self.put(WORKS, ["R101", "R102"]).json()["updated_at"]
        rid = self.open_res().json()["resolution"]["id"]
        # the Draft does not lock the plan: priority and names can still change
        works = [WORKS[0], dict(WORKS[1], local="Koliyari cyclone shelter"), WORKS[2]]
        self.assertEqual(self.put(works, ["R102", "R101", "R103"], at).status_code, 200)
        snap = self.call("post", f"/resolutions/{rid}/approve").json()
        res = Resolution.objects.get(pk=rid)
        self.assertEqual([r["local"] for r in res.snapshot["annex_a"]], ["Koliyari cyclone shelter", "Sureli canal", "Mandavi pond"])
        self.assertEqual(snap["status"], Resolution.APPROVED)

    def test_approved_plan_is_locked_and_matches_snapshot(self):
        self.put(WORKS, ["R101", "R102"])
        rid = self.open_res().json()["resolution"]["id"]
        self.call("post", f"/resolutions/{rid}/approve")
        p = self.plan()
        self.assertTrue(p["lock"]["locked"])
        r = self.put(WORKS, ["R102"], p["updated_at"])
        self.assertEqual(r.status_code, 409)
        res = Resolution.objects.get(pk=rid)
        by_id = {w["id"]: w for w in p["works"]}
        self.assertEqual([r["local"] for r in res.snapshot["annex_a"]], [by_id[i]["local"] for i in p["annual_order"]])
        # deleting the resolution (before submission) unlocks planning again
        self.assertEqual(self.call("delete", f"/resolutions/{rid}").status_code, 200)
        self.assertFalse(self.plan()["lock"]["locked"])
        self.assertEqual(self.put(WORKS, ["R102"], self.plan()["updated_at"]).status_code, 200)
