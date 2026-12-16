"""NRIS integration: rural assets, duplicate check, temporary and approved work IDs.  Run: python manage.py test tests"""
import json
import os
from unittest import mock

from django.core.management import call_command
from django.test import Client, TestCase

from integrations import clients, sync
from integrations.models import ExternalAsset, LocationCode, NrisWork
from workflow.models import Resolution

API = "/vbgramg/vgpp/api"
FY = "2027-28"
GP = "3310014060"
ENV = {"VGPP_API_MODE": "sample", "VGPP_SYNC_INLINE": "1", "VGPP_SAMPLE_DELAY": "0"}
WORKS = [
    {"id": "R101", "cid": 41, "name": "Construction of Main Canal for Community", "cat": "Category 1 - Water", "unit": "Meters", "local": "Sureli canal", "qty": 150, "line": [[20.2551, 81.2987], [20.2538, 81.3009], [20.2527, 81.3031]]},
    {"id": "R102", "cid": 2, "name": "Construction of Farm Pond for Individual", "cat": "Category 1 - Water", "unit": "No.", "local": "Mandavi pond", "qty": 1, "lat": 20.26051, "lng": 81.28651},  # on a sample NRIS farm pond
    {"id": "R103", "cid": 1, "name": "Construction of Cyclone Shelter for Community", "cat": "Category 4 - Disaster", "unit": "No.", "local": "Koliyari shelter", "qty": 1, "lat": 20.2462, "lng": 81.3106},  # only plotted works can be annual (test_sync)
]


@mock.patch.dict(os.environ, ENV)
class NrisTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def login(self, user="sureli_planner"):
        c = Client(enforce_csrf_checks=True)
        r = c.post(f"{API}/auth/login", json.dumps({"username": user, "password": "demo-password"}), content_type="application/json")
        c.csrf = r.json()["csrf"]
        return c

    def call(self, c, method, path, data=None):
        fn = getattr(c, method)
        if data is not None:
            return fn(API + path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=c.csrf)
        return fn(API + path, HTTP_X_CSRFTOKEN=c.csrf)

    def approve(self, c):
        self.assertEqual(self.call(c, "put", f"/plans/gp/{GP}/{FY}", {"works": WORKS, "annual_order": ["R101", "R102", "R103"]}).status_code, 200)
        rid = self.call(c, "post", "/resolutions/open", {"level": "gp", "unit": GP, "fy": FY}).json()["resolution"]["id"]
        with self.captureOnCommitCallbacks(execute=True):
            r = self.call(c, "post", f"/resolutions/{rid}/approve")
        self.assertEqual(r.status_code, 200, r.content)
        return Resolution.objects.get(pk=rid)

    def test_default_mode_is_live_and_token_needs_no_login(self):
        with mock.patch.dict(os.environ, {"VGPP_API_MODE": "", "NRIS_USERNAME": "", "NRIS_PASSWORD": "", "NRIS_TOKEN": ""}):
            self.assertEqual(clients.mode("nris"), "live")
            clients._nris.update(token="", exp=0.0)
            with mock.patch.object(clients, "_post_json", return_value={"token": "abc"}) as post:
                self.assertEqual(clients.nris_token(force=True), "abc")
            self.assertEqual(post.call_args[0][1], {})  # empty body: the Generate Token API takes no login

    def test_ids_at_gram_sabha_and_district_approval(self):
        c = self.login()
        res = self.approve(c)
        rows = {n.work_id: n for n in NrisWork.objects.filter(resolution_id=res.pk)}
        self.assertEqual(rows["R101"].status, NrisWork.TEMP)
        self.assertTrue(rows["R101"].temp_id.startswith("T-SAMPLE-"))
        self.assertEqual(rows["R102"].status, NrisWork.DUPLICATE)  # a registered farm pond is within 20 m
        self.assertIn("SAMPLE-CH-0001", rows["R102"].error)
        self.assertEqual(rows["R103"].status, NrisWork.TEMP)
        # the annexure row keeps the work id
        self.assertEqual([r["id"] for r in res.snapshot["annex_a"]], ["R101", "R102", "R103"])
        # District approves A1: approved ID; running again changes nothing
        sync.queue_work_ids(res, {"A1"})
        sync.queue_work_ids(res, {"A1"})
        r101 = NrisWork.objects.get(resolution_id=res.pk, work_id="R101")
        self.assertEqual((r101.status, r101.approved_id), (NrisWork.APPROVED, "NRIS-SAMPLE-" + r101.temp_id.rsplit("-", 1)[-1]))
        self.assertEqual(NrisWork.objects.filter(resolution_id=res.pk).count(), 3)
        # shown to the planner and on the Data sources page
        items = self.call(c, "get", f"/data/nris/works/gp/{GP}/{FY}").json()["items"]
        self.assertEqual(len(items), 3)
        d = self.call(self.login("kanker_district"), "get", "/data/sources").json()
        self.assertEqual(len(d["nris_works"]), 3)
        self.assertEqual(self.call(c, "post", "/data/nris/retry").status_code, 403)

    def test_feasibility_endpoint(self):
        c = self.login()
        near = self.call(c, "post", "/data/nris/feasibility", {"gp": GP, "lat": 20.2605, "lng": 81.2865}).json()
        self.assertFalse(near["feasible"])
        self.assertEqual(near["asset"]["public_asset_id"], "SAMPLE-CH-0001")
        far = self.call(c, "post", "/data/nris/feasibility", {"gp": GP, "lat": 20.25, "lng": 81.29}).json()
        self.assertTrue(far["feasible"])
        self.assertEqual(self.call(c, "post", "/data/nris/feasibility", {"gp": "3310014001", "lat": 20.25, "lng": 81.29}).status_code, 403)

    def test_assets_sample_only_for_sureli(self):
        c = self.login()
        r = self.call(c, "get", f"/data/nris-assets/{GP}").json()
        self.assertEqual(r["count"], 3)
        self.assertEqual({a["scheme"] for a in r["items"]}, {"MGNREGA", "PMAYG"})
        self.assertIn(20.2548, [a["lat"] for a in r["items"]])
        sync.sync_nris_assets("3310014001")
        self.assertEqual(ExternalAsset.objects.filter(source="nris", gp_code="3310014001").count(), 0)
        # eGramSwaraj list is not mixed with NRIS rows
        self.assertTrue(all(a["photo"] for a in self.call(c, "get", f"/data/assets/{GP}").json()["items"]))

    def test_geojson_parsing(self):
        self.assertEqual(clients.parse_geojson_points("{coordinates: [[94.35, 26.08]]}"), [[26.08, 94.35]])
        self.assertEqual(clients.parse_geojson_points({"type": "Point", "coordinates": [81.29, 20.25]}), [[20.25, 81.29]])
        self.assertEqual(clients.parse_geojson_points("bad"), [])

    def test_live_calls(self):
        LocationCode.objects.update_or_create(level="gp", nrega_code=GP, defaults={"lgd_code": "126272", "name": "Sureli"})
        calls = []
        tok = "x.eyJleHAiOjQxMDI0NDQ4MDB9.y"  # exp in 2100

        def fake(url, body, headers=None, timeout=None):
            calls.append((url.rsplit("/api/", 1)[1], body, (headers or {}).get("Authorization")))
            if url.endswith("GenerateToken"):
                return {"token": tok}
            if url.endswith("check_feasibility"):
                return {"status": "false", "result": {"feasibility_status": False, "asset_object": {"public_asset_id": "P1", "asset_type": "Pond", "scheme": "MGNREGA", "distance_meters": 12}}}
            if url.endswith("GenerateTempId"):
                return {"status": "true", "result": "T-CH-KN-1"}
            if url.endswith("GenerateApprovedId"):
                return {"status": "true", "approved_work_id": "NRIS-2026-CH-KN-9"}
            return {"status": "true", "TotalRuralAssetCount": 1, "result": [{"PublicAssetId": "P1", "Category": "Core", "SubCategory": "Pond", "schemeName": "MGNREGA", "Geotype": "Point", "GeoJson": "{coordinates: [[81.29, 20.25]]}"}]}
        clients._nris.update(token="", exp=0)
        with mock.patch.dict(os.environ, {"VGPP_API_MODE": "live", "NRIS_USERNAME": "u", "NRIS_PASSWORD": "p"}), \
                mock.patch.object(clients, "_post_json", side_effect=fake):
            f = sync.feasibility(GP, 20.25, 81.29)
            self.assertEqual((f["feasible"], f["asset"]["public_asset_id"]), (False, "P1"))
            self.assertEqual(calls[1][1]["lgd_panchayat_code"], "126272")
            self.assertEqual(calls[1][1]["geographic_coordinates"], {"longitude": 81.29, "latitude": 20.25})
            self.assertEqual(calls[1][2], f"Bearer {tok}")
            self.assertEqual(clients.nris_temp_id({"work_id": "1"}), "T-CH-KN-1")
            self.assertEqual(clients.nris_approved_id("T-CH-KN-1", {"type": "Point", "coordinates": [[81.29, 20.25]]}), "NRIS-2026-CH-KN-9")
            self.assertEqual(sum(1 for x in calls if x[0].endswith("GenerateToken")), 1)  # the token is reused
            run = sync.sync_nris_assets(GP)
            self.assertTrue(run.ok, run.message)
            a = ExternalAsset.objects.get(source="nris", asset_cd="P1")
            self.assertEqual((a.lat, a.lng, a.gp_code), (20.25, 81.29, GP))

    def test_live_token_renewed_once_after_401(self):
        n = {"login": 0, "call": 0}

        def fake(url, body, headers=None, timeout=None):
            if url.endswith("GenerateToken"):
                n["login"] += 1
                return {"token": f"t{n['login']}"}
            n["call"] += 1
            if headers["Authorization"] == "Bearer t1":
                raise clients.ApiError("HTTP 401 from maps.dord.gov.in: expired")
            return {"status": "true", "result": None}
        clients._nris.update(token="", exp=0)
        with mock.patch.dict(os.environ, {"VGPP_API_MODE": "live", "NRIS_USERNAME": "u", "NRIS_PASSWORD": "p"}), \
                mock.patch.object(clients, "_post_json", side_effect=fake):
            self.assertTrue(clients.nris_feasibility("126272", 20.25, 81.29)["feasible"])
        self.assertEqual(n, {"login": 2, "call": 2})


class NrisDoubleJsonTest(TestCase):
    def test_json_sent_as_a_string_is_read(self):
        import io
        import json as _j
        body = _j.dumps(_j.dumps({"status": "true", "TotalRuralAssetCount": 18})).encode()
        resp = mock.MagicMock()
        resp.__enter__.return_value = io.BytesIO(body)
        with mock.patch.object(clients, "_open", return_value=resp):
            self.assertEqual(clients._post_json("https://x/api", {})["TotalRuralAssetCount"], 18)


class NrisNoDataTest(TestCase):
    def test_no_data_messages(self):
        for m in ("Data Not found", "No data found", "No Records Found", "no assets found"):
            self.assertTrue(clients.re_no_data(m), m)
        self.assertFalse(clients.re_no_data("Invalid token"))
