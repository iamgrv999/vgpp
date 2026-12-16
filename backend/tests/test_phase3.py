"""Phase 3 (Nov 2026): return / correct and resend, per-work status, dashboards, notifications."""
from django.core.management import call_command
from django.test import TestCase

from tests.test_approval import FY, GP, ApprovalFlowTests

B = f"/reviews/block/{GP}/{FY}"
D = f"/reviews/district/{GP}/{FY}"


class Phase3Tests(TestCase):
    setUp = ApprovalFlowTests.setUp
    call = ApprovalFlowTests.call
    put_plan = ApprovalFlowTests.put_plan
    approved = ApprovalFlowTests.approved
    submitted = ApprovalFlowTests.submitted
    login_as = ApprovalFlowTests.login_as

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def states(self):
        self.login_as("sureli_planner")
        r = self.call("get", "/my/resolutions").json()
        return {w["no"]: w["status"]["state"] for w in r["items"][0]["works"]}

    def test_return_correct_resend_and_approve(self):
        rid = self.submitted()
        self.assertEqual(self.states(), {"A1": "pending_block", "A2": "pending_block"})
        # the block is told about the submission
        self.login_as("kanker_block")
        n = self.call("get", "/notifications").json()
        self.assertGreaterEqual(n["unread"], 1)
        self.assertEqual(n["items"][0]["kind"], "review_waiting")
        r = self.call("get", B).json()
        self.assertIn("flags", r)
        self.call("put", B, {"decisions": {"A1": {"dec": "acc", "tier": "gp", "conv": "convergence", "scheme": "Jal Jeevan Mission"},
                                           "A2": {"dec": "ret", "why": "Move it away from the existing shelter"}}})
        f = self.call("post", f"{B}/finish").json()
        self.assertEqual(f["final"], "Partly accepted (part returned)")
        self.assertEqual(f["decisions"]["A1"]["scheme"], "Jal Jeevan Mission")
        self.assertTrue(f["ack"].startswith("ACK-BL-"))
        self.assertEqual(self.states(), {"A1": "pending_district", "A2": "returned"})
        # the GP is told, sees the returned work with its reason, corrects it and sends it back
        n = self.call("get", "/notifications").json()
        self.assertIn("returned", n["by_kind"])
        ret = self.call("get", f"/returns/{rid}").json()
        self.assertEqual([w["no"] for w in ret["works"]], ["A2"])
        self.assertEqual(ret["works"][0]["status"]["reason"], "Move it away from the existing shelter")
        bad = self.call("put", f"/returns/{rid}/A2", {"local": "Koliyari shelter", "lat": 21.5, "lng": 82.5})
        self.assertEqual(bad.status_code, 400)
        ok = self.call("put", f"/returns/{rid}/A2", {"local": "Koliyari shelter (moved)", "lat": 20.2470, "lng": 81.3100})
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(self.states()["A2"], "correcting")
        self.assertEqual(self.call("put", f"/returns/{rid}/A1", {"local": "x"}).status_code, 409)  # not returned
        s = self.call("post", f"/returns-send/{rid}").json()
        self.assertEqual(s["sent"], ["A2"])
        self.assertEqual(self.states()["A2"], "pending_block")
        # the block reviews only the corrected work again; A1 stays decided
        self.login_as("kanker_block")
        r = self.call("get", B).json()
        self.assertEqual(r["final"], "")
        self.assertTrue(r["decisions"]["A1"]["fin"])
        self.assertEqual(r["revisions"]["A2"][0]["rev"], 1)
        self.assertEqual([w["local"] for w in r["works"] if w["no"] == "A2"], ["Koliyari shelter (moved)"])
        self.call("put", B, {"decisions": {"A1": {"dec": "ret", "why": "try to change a finished decision"}, "A2": {"dec": "acc"}}})
        f = self.call("post", f"{B}/finish").json()
        self.assertEqual(f["decisions"]["A1"]["dec"], "acc")  # finished decisions never change
        self.assertEqual(f["final"], "Forwarded to District")
        # the district approves A1 and returns A2. There is no Reject (GIZ process flow): a reject is not saved
        self.login_as("kanker_district")
        r = self.call("get", D).json()
        self.assertEqual(sorted(w["no"] for w in r["works"]), ["A1", "A2"])
        self.call("put", D, {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "rej", "why": "Not eligible this year"}}})
        self.assertEqual(self.call("post", f"{D}/finish").status_code, 409)  # A2 has no decision
        self.call("put", D, {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "ret", "why": "Not eligible this year"}}})
        self.assertEqual(self.call("post", f"{D}/finish").json()["final"], "Partly approved by District")
        self.assertEqual(self.states(), {"A1": "approved", "A2": "returned"})
        self.assertEqual(self.call("put", f"/returns/{rid}/A1", {"local": "again"}).status_code, 409)  # approved: final
        # dashboards read live data
        self.login_as("kanker_block")
        d = self.call("get", f"/dashboard/block?fy={FY}").json()
        self.assertEqual(d["totals"]["approved"], 1)
        self.assertEqual(d["totals"]["annual_works"], 2)  # GIZ cards: annual works and their estimated cost
        self.assertEqual(d["totals"]["est_missing"] == 2, d["totals"]["est_cost"] == 0)  # no estimate adds nothing
        self.login_as("kanker_district")
        self.assertEqual(self.call("get", "/dashboard/district").json()["totals"]["submitted"], 1)
        self.assertEqual(self.call("get", "/dashboard/block").status_code, 403)

    def test_district_return_goes_back_to_district(self):
        rid = self.submitted()
        self.login_as("kanker_block")
        self.call("put", B, {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "acc"}}})
        self.call("post", f"{B}/finish")
        self.login_as("kanker_district")
        self.call("put", D, {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "ret", "why": "Reduce the size"}}})
        self.call("post", f"{D}/finish")
        self.assertEqual(self.states()["A2"], "returned")
        self.call("put", f"/returns/{rid}/A2", {"local": "Koliyari shelter"})
        self.call("post", f"/returns-send/{rid}")
        self.assertEqual(self.states(), {"A1": "approved", "A2": "pending_district"})
        self.login_as("kanker_district")
        r = self.call("get", D).json()
        self.assertEqual(r["final"], "")
        self.assertNotIn("A2", r["decisions"])
        self.assertEqual(self.call("post", "/notifications/read-all", {"kinds": []}).status_code, 200)
        self.assertEqual(self.call("get", "/notifications").json()["unread"], 0)


class A0Tests(TestCase):
    setUp, call, put_plan, approved, submitted, login_as = (Phase3Tests.setUp, Phase3Tests.call, Phase3Tests.put_plan,
                                                          Phase3Tests.approved, Phase3Tests.submitted, Phase3Tests.login_as)
    setUpTestData = Phase3Tests.setUpTestData
    """Phase 4: server-made A0 map PDF at every stage (imagery service mocked out)."""

    def test_a0_sheets(self):
        from unittest import mock
        from pypdfium2 import PdfDocument
        with mock.patch("workflow.a0map._tile", return_value=None):
            self.put_plan()
            for view in ("assets", "plan", "annual"):
                r = self.call("get", f"/maps-a0/plan/gp/{GP}/{FY}?view={view}")
                self.assertEqual(r.status_code, 200, r.content[:300])
                self.assertEqual(r["Content-Type"], "application/pdf")
                w, h = PdfDocument(r.content)[0].get_size()
                self.assertAlmostEqual(w / 72 * 25.4, 1189, delta=3)  # A0 landscape in mm
                self.assertAlmostEqual(h / 72 * 25.4, 841, delta=3)
            rid = self.submitted()
            self.assertEqual(self.call("get", f"/maps-a0/resolution/{rid}").status_code, 200)
            self.login_as("kanker_block")
            self.assertEqual(self.call("get", f"/maps-a0/resolution/{rid}").status_code, 200)


class DistrictPlanningTests(TestCase):
    """Phase 4 E: District planning beside GP and Block planning; each higher-level work has a level (tier)."""
    setUp, call, login_as = Phase3Tests.setUp, Phase3Tests.call, Phase3Tests.login_as
    setUpTestData = Phase3Tests.setUpTestData

    def test_district_plans_and_approves_its_own_works(self):
        from tests.test_approval import WORKS
        self.login_as("kanker_district")
        items = self.call("get", "/block/panchayats").json()["items"]
        self.assertTrue(any(i["code"] == GP for i in items))
        self.assertEqual(self.call("post", "/block/select-panchayat", {"gp_code": GP}).status_code, 200)
        w = [dict(WORKS[2], id="D1", gp=GP, tier="district"), dict(WORKS[1], id="D2", gp=GP, tier="gp")]
        r = self.call("put", f"/plans/district/{GP}/{FY}", {"works": w, "annual_order": ["D1", "D2"]})
        self.assertEqual(r.status_code, 200, r.content)
        res = self.call("post", "/resolutions/open", {"level": "district", "unit": GP, "fy": FY}).json()["resolution"]
        a = self.call("post", f"/resolutions/{res['id']}/approve")
        self.assertEqual(a.status_code, 200, a.content)
        self.assertEqual(a.json()["document"]["title"], "DISTRICT PANCHAYAT RESOLUTION")
        listed = self.call("get", "/resolutions").json()
        self.assertEqual((listed["level"], [r["unit_code"] for r in listed["items"]]), ("district", [GP]))  # one per Panchayat
        self.assertEqual(self.call("get", f"/plans/district/3310014059/{FY}").json()["works"], [])
        # the GP plan stays the GP's: the district reads it but cannot write it
        self.assertEqual(self.call("get", f"/plans/gp/{GP}/{FY}").status_code, 200)
        self.assertEqual(self.call("put", f"/plans/gp/{GP}/{FY}", {"works": [], "annual_order": []}).status_code, 403)

    def test_block_cannot_plan_district_level_works(self):
        from tests.test_approval import WORKS
        self.login_as("kanker_block")
        w = [dict(WORKS[2], id="B1", gp=GP, tier="district")]
        self.assertEqual(self.call("put", f"/plans/block/3310014060/{FY}", {"works": w, "annual_order": []}).status_code, 400)
        w[0]["tier"] = "gp"
        self.assertEqual(self.call("put", f"/plans/block/3310014060/{FY}", {"works": w, "annual_order": []}).status_code, 200)


class BlockResolutionReviewTests(TestCase):
    """The Block's resolution for a Panchayat goes to the District: accept, return, correct, resend."""
    setUp = ApprovalFlowTests.setUp
    call = ApprovalFlowTests.call
    login_as = ApprovalFlowTests.login_as

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def test_district_reviews_block_resolution(self):
        from workflow.models import Notification, Resolution
        from tests.test_approval import WORKS
        works = [dict(WORKS[0], id="B1", gp=GP), dict(WORKS[0], id="B2", gp=GP, local="Second work")]
        self.login_as("kanker_block")
        self.assertEqual(self.call("put", f"/plans/block/{GP}/{FY}", {"works": works, "annual_order": ["B1", "B2"]}).status_code, 200)
        rid = self.call("post", "/resolutions/open", {"level": "block", "unit": GP, "fy": FY}).json()["resolution"]["id"]
        self.assertEqual(self.call("post", f"/resolutions/{rid}/approve").status_code, 200)
        self.assertEqual(self.call("get", f"{D}?src=block").status_code, 403)  # only the District reviews it
        self.login_as("kanker_district")
        self.assertFalse(self.call("get", f"{D}?src=block").json()["ready"])  # not submitted yet
        Resolution.objects.filter(pk=rid).update(status=Resolution.SUBMITTED)  # signed-document upload is tested elsewhere
        r = self.call("get", f"{D}?src=block").json()
        self.assertEqual((r["ready"], [w["no"] for w in r["works"]]), (True, ["A1", "A2"]))
        self.assertEqual(self.call("get", "/dashboard/district").json()["block_resolutions"][0]["waiting"], 2)
        self.call("put", f"{D}?src=block", {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "ret", "why": "Move it"}}})
        self.assertEqual(self.call("post", f"{D}/finish?src=block").json()["final"], "Partly approved by District")
        self.assertTrue(Notification.objects.filter(user__username="kanker_block", kind="returned").exists())
        self.login_as("kanker_block")
        self.assertEqual([x["no"] for x in self.call("get", "/dashboard/block").json()["from_district"]], ["A2"])
        ok = self.call("put", f"/returns/{rid}/A2", {"local": "Second work (moved)", "lat": 20.2470, "lng": 81.3100})
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(self.call("post", f"/returns-send/{rid}").json()["sent"], ["A2"])
        self.login_as("kanker_district")
        r = self.call("get", f"{D}?src=block").json()
        self.assertEqual({w["no"]: w["status"]["state"] for w in r["annual_all"]}, {"A1": "approved", "A2": "pending_district"})
        self.call("put", f"{D}?src=block", {"decisions": {"A2": {"dec": "acc"}}})
        self.assertEqual(self.call("post", f"{D}/finish?src=block").json()["final"], "Approved by District")
