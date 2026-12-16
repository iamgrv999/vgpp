"""Phase 1 fixes (Nov 2026): mandatory local name, assets added by hand, Step 5 certificate, buffers."""
import json

from django.core.management import call_command
from django.test import Client, TestCase

from tests.test_approval import API, FY, GP, WORKS


class Phase1Tests(TestCase):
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

    def test_local_name_required_for_new_and_edited_works(self):
        url = f"/plans/gp/{GP}/{FY}"
        bad = [dict(WORKS[0], local="  ")]
        r = self.call("put", url, {"works": bad, "annual_order": []})
        self.assertEqual(r.status_code, 400)
        self.assertIn("local name", r.json()["detail"])
        r = self.call("put", url, {"works": WORKS, "annual_order": []})
        self.assertEqual(r.status_code, 200)
        at = r.json()["updated_at"]
        # blanking an existing name is refused
        r = self.call("put", url, {"works": [dict(WORKS[0], local="")] + WORKS[1:], "annual_order": [], "base": at})
        self.assertEqual(r.status_code, 400)

    def test_approval_needs_local_names_of_annual_works(self):
        from workflow.models import Plan
        Plan.objects.create(level="gp", unit_code=GP, fy=FY, works=[dict(WORKS[0], local="")], annual_order=["R101"])
        r = self.call("post", "/resolutions/open", {"level": "gp", "unit": GP, "fy": FY})
        self.assertEqual(r.status_code, 400)
        self.assertIn("local name", r.json()["detail"])

    def test_local_asset_saved_and_boundary_checked(self):
        url = f"/assets-local/{GP}"
        ok = {"cid": 2, "work": "Construction of Farm Pond for Individual", "local_name": "Para pond", "scheme": "PMGSY", "lat": 20.2566, "lng": 81.2989}
        r = self.call("post", url, ok)
        self.assertEqual(r.status_code, 200, r.content)
        r = self.call("post", url, dict(ok, lat=21.5, lng=82.5))  # far outside Sureli
        self.assertEqual(r.status_code, 400)
        r = self.call("post", url, dict(ok, scheme=""))
        self.assertEqual(r.status_code, 400)
        # local name is optional for an existing asset (GIZ flow); 7 decimal places are kept
        r = self.call("post", url, dict(ok, local_name="", lat=20.2566123, lng=81.2989456))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["lat"], r.json()["lng"]), (20.2566123, 81.2989456))
        items = self.call("get", url).json()["items"]
        self.assertEqual(sorted(a["local_name"] for a in items), ["", "Para pond"])

    def test_certificate_preview_follows_annual_plan(self):
        url = f"/plans/gp/{GP}/{FY}"
        self.assertEqual(self.call("get", url + "/certificate").status_code, 404)
        self.assertEqual(self.call("put", url, {"works": WORKS, "annual_order": ["R102", "R101"]}).status_code, 200)
        r = self.call("get", url + "/certificate")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertTrue(d["draft"])
        self.assertEqual([w["local"] for w in d["document"]["annex_a"]], ["Koliyari shelter", "Sureli canal"])

    def test_buffers_default_100m(self):
        r = self.call("get", "/data/buffers").json()
        self.assertEqual(r["default_m"], 100.0)


class GeometryTests(Phase1Tests):
    """Phase 2: the whole shape of a plotted work must lie inside the GP boundary (checked on the server)."""

    def test_shape_inside_boundary(self):
        from integrations import boundaries
        url = f"/plans/gp/{GP}/{FY}"
        inside = dict(WORKS[2], id="P1", lat=20.2566, lng=81.2989)
        self.assertEqual(self.call("put", url, {"works": [inside], "annual_order": []}).status_code, 200)
        far = dict(inside, lat=21.5, lng=82.5)
        r = self.call("put", url, {"works": [far], "annual_order": []})
        self.assertEqual(r.status_code, 400)
        self.assertIn("outside the Gram Panchayat boundary", r.json()["detail"])
        # a line whose two ends are inside but whose middle leaves the boundary is refused
        b = boundaries.Boundary.objects.get(kind="gp", code=GP).geometry
        self.assertFalse(boundaries.shape_within({"type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 10], [5, 2], [0, 10], [0, 0]]]},
                                                 [(1, 8), (9, 8)]))
        self.assertTrue(boundaries.shape_within(b, [(81.2989, 20.2566)]))

    def test_empty_area_refused(self):
        url = f"/plans/gp/{GP}/{FY}"
        flat = dict(WORKS[2], id="P2", area=[[20.2566, 81.2989], [20.2566, 81.2989], [20.2566, 81.2989]])
        flat.pop("lat", None); flat.pop("lng", None)
        r = self.call("put", url, {"works": [flat], "annual_order": []})
        self.assertEqual(r.status_code, 400)
