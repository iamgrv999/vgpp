"""A returned work the Panchayat proposes to drop (GIZ process flow 8.1, Phase IV case 3)."""
from django.test import TestCase

from tests.test_phase3 import B, D, Phase3Tests


class DropTests(TestCase):
    setUp, call, put_plan, approved = Phase3Tests.setUp, Phase3Tests.call, Phase3Tests.put_plan, Phase3Tests.approved
    submitted, login_as, states = Phase3Tests.submitted, Phase3Tests.login_as, Phase3Tests.states
    setUpTestData = Phase3Tests.setUpTestData
    def test_drop_proposal_goes_through_block_and_district(self):
        rid = self.submitted()
        self.login_as("kanker_block")
        self.call("put", B, {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "ret", "why": "Move it away from the existing shelter"}}})
        self.call("post", f"{B}/finish")
        self.login_as("sureli_planner")
        self.assertEqual(self.call("put", f"/returns/{rid}/A2/drop", {"reason": ""}).status_code, 400)
        self.assertEqual(self.call("put", f"/returns/{rid}/A1/drop", {"reason": "not needed"}).status_code, 409)
        r = self.call("put", f"/returns/{rid}/A2/drop", {"reason": "Land is not available"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.states()["A2"], "correcting")
        self.call("post", f"/returns-send/{rid}")
        self.login_as("sureli_planner")
        w = {x["no"]: x for x in self.call("get", "/my/resolutions").json()["items"][0]["works"]}
        self.assertEqual(w["A2"]["status"]["label"], "Drop proposed, pending at Block")
        self.login_as("kanker_block")
        r = self.call("get", B).json()
        self.assertTrue([x for x in r["works"] if x["no"] == "A2"][0]["drop"])
        self.call("put", B, {"decisions": {"A2": {"dec": "acc"}}})
        self.call("post", f"{B}/finish")
        self.login_as("kanker_district")
        self.call("put", D, {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "acc"}}})
        self.call("post", f"{D}/finish")
        self.assertEqual(self.states(), {"A1": "approved", "A2": "dropped"})

    def test_correction_withdraws_drop(self):
        rid = self.submitted()
        self.login_as("kanker_block")
        self.call("put", B, {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "ret", "why": "Move it"}}})
        self.call("post", f"{B}/finish")
        self.login_as("sureli_planner")
        self.call("put", f"/returns/{rid}/A2/drop", {"reason": "Land is not available"})
        self.call("put", f"/returns/{rid}/A2", {"local": "Koliyari shelter", "lat": 20.2470, "lng": 81.3100})
        ret = self.call("get", f"/returns/{rid}").json()
        self.assertFalse(ret["works"][0].get("drop"))
