"""Tests of the government API integrations (sample mode, plus live-mode parsing with mocked responses).
Run: python manage.py test tests"""
import json
import os
from unittest import mock

from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from integrations import clients, estimates, matching, sync
from integrations.models import EstimateTemplate, ExternalAsset, LocationCode, Recommendation, WaterSource

API = "/vbgramg/vgpp/api"
FY = "2027-28"
GP = "3310014060"
ENV = {"VGPP_API_MODE": "sample", "VGPP_SYNC_INLINE": "1", "VGPP_SAMPLE_DELAY": "0"}

# Real eGramSwaraj rows (format as returned by the live API, 20 Nov 2026): one row per geotag point
EGS_ROWS = [
    {"sno": 5, "fin_yr": "2024-2025", "activity_cd": 105167099, "activity_name": "Construction of roads", "activity_stts": "176",
     "activity_cost": 200000, "asset_cd": 497998030, "ast_nm": "सी सी रोड निर्माण कार्य", "ast_cat_name": "Roads, Bridges & Culverts",
     "ast_subcat_name": "Road CC", "lat_lon": "23.751876666666664,23.752074999999998-77.20121,77.201275", "plygn_draw": "L"},
    {"sno": 6, "fin_yr": "2024-2025", "activity_cd": 105167099, "activity_name": "Construction of roads", "activity_stts": "176",
     "activity_cost": 200000, "asset_cd": 497998030, "ast_nm": "सी सी रोड निर्माण कार्य", "ast_cat_name": "Roads, Bridges & Culverts",
     "ast_subcat_name": "Road CC", "lat_lon": "23.752023333333334,23.752023333333334-77.20118000000001,77.20118666666667", "plygn_draw": "L"},
    {"sno": 1, "fin_yr": "2024-2025", "activity_cd": 105166016, "activity_name": "Drainage Construction", "activity_stts": "176",
     "activity_cost": 300000, "asset_cd": 497997981, "ast_nm": "पाईप नाली निर्माण कार्य", "ast_cat_name": "Liquid Waste Management",
     "ast_subcat_name": "Drainage channel for multiple villages", "lat_lon": "23.751873333333332-77.20152333333334", "plygn_draw": "P"},
]


@mock.patch.dict(os.environ, ENV)
class IntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def login(self, user="sureli_planner"):
        c = Client(enforce_csrf_checks=True)
        r = c.post(f"{API}/auth/login", json.dumps({"username": user, "password": "demo-password"}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        c.csrf = r.json()["csrf"]
        return c

    def call(self, c, method, path, data=None):
        fn = getattr(c, method)
        if data is not None:
            return fn(API + path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=c.csrf)
        return fn(API + path, HTTP_X_CSRFTOKEN=c.csrf)

    # ---------------- matching and estimates

    def test_template_matched_by_sno(self):
        self.assertEqual(matching.match_template("Construction of Crematorium for Community (S No. 174 in the interim permissible list of 375 works)")[1:], (150, "sno"))
        self.assertEqual(matching.match_template("Construction of Filtration Chamber for Defunct Borewell for Community (S No. 50 in the interim permissible list of 375 works)")[1], 47)

    def test_ejal_names_matched_community_first(self):
        cid, cands = matching.match_work_name("Construction of Earthen Check Dam")
        self.assertEqual(len(cands), 2)
        self.assertTrue(matching.masters.catalogue_by_id()[cid]["name"].endswith("for Community"))
        self.assertIsNone(matching.match_work_name("Construction of Something Unknown")[0])

    def test_estimates_sync_and_plan_save(self):
        run = sync.sync_estimates("33")
        self.assertTrue(run.ok)
        self.assertEqual(EstimateTemplate.objects.exclude(catalogue_id=None).count(), 4)
        c = self.login()
        r = self.call(c, "get", "/data/estimates")
        self.assertEqual(r.json()["count"], 4)
        works = [{"id": "R1", "cid": 500, "name": "Construction of Additional Classroom for Government School for Community",
                  "cat": "Category 2 - Core Rural Infrastructure", "unit": "No.", "local": "School Para classroom", "qty": 2, "lat": 20.2566, "lng": 81.2989},
                 {"id": "R2", "cid": 41, "name": "Construction of Main Canal for Community", "cat": "Category 1 - Water", "unit": "Meters", "local": "Sureli canal", "qty": 150,
                  "line": [[20.2551, 81.2987], [20.2538, 81.3009], [20.2527, 81.3031]]}]
        r = self.call(c, "put", f"/plans/gp/{GP}/{FY}", {"works": works, "annual_order": ["R1", "R2"]})
        self.assertEqual(r.status_code, 200, r.content)
        saved = r.json()["works"]
        self.assertEqual(saved[0]["est"]["total"], 1358866.0)  # 6,79,433 x 2
        self.assertEqual(saved[0]["est"]["persondays"], 584)
        self.assertNotIn("est", saved[1])  # no DoRD template for the canal
        # resolution: Estimated Cost column and Summary expenditure
        rid = self.call(c, "post", "/resolutions/open", {"level": "gp", "unit": GP, "fy": FY}).json()["resolution"]["id"]
        doc = self.call(c, "get", f"/resolutions/{rid}").json()["document"]
        self.assertEqual(doc["annex_a"][0]["cost"], "13,58,866")  # column heading says (₹)
        self.assertEqual(doc["annex_a"][1]["cost"], "—")
        total = doc["summary"][-1]
        self.assertEqual(total["exp_annual"], "13,58,866")
        self.assertIn("1 of 2 works have no model estimate", doc["summary_note"])

    def test_unit_size_scaling(self):
        t = EstimateTemplate(state_code="33", template_id=1, name="x", unit_value=0.4, unit="Hectare", total=69781, persondays=170)
        self.assertAlmostEqual(estimates.factor(t, 1.2, "Hectare"), 3.0)
        t2 = EstimateTemplate(state_code="33", template_id=2, name="y", unit_value=100, unit="Meters", total=1000)
        self.assertAlmostEqual(estimates.factor(t2, 0.5, "Kilometers"), 5.0)

    def test_fmt_inr(self):
        from workflow.documents import fmt_inr
        self.assertEqual(fmt_inr(1358866), "₹ 13,58,866")
        self.assertEqual(fmt_inr(999), "₹ 999")
        self.assertEqual(fmt_inr(123456789), "₹ 12,34,56,789")

    # ---------------- e-Jal

    def test_ejal_run_and_poll(self):
        c = self.login()
        self.assertEqual(self.call(c, "get", f"/data/recommendations/{GP}").json()["status"], "none")
        self.assertTrue(self.call(c, "post", f"/data/recommendations/{GP}/run").json()["started"])
        r = self.call(c, "get", f"/data/recommendations/{GP}").json()
        self.assertEqual(r["status"], "done")
        self.assertEqual(len(r["works"]), 8)
        self.assertTrue(all(w["catalogue_id"] for w in r["works"]))

    def test_ejal_live_stream_parsing(self):
        stream = (b'event: progress\ndata: {"step": 1, "total": 5, "label": "Analyzing water budget data", "status": "running"}\n\n'
                  b': heartbeat\n\n'
                  b'event: done\ndata: {"success": true, "cached": false, "location": {}, "works": [{"work_name": "Construction of Farm Pond", "quantity": 2}]}\n\n')

        class Resp:
            headers = {"Content-Type": "text/event-stream"}
            def __iter__(self): return iter(stream.splitlines(keepends=True))
            def __enter__(self): return self
            def __exit__(self, *a): return False
        seen = []
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_EJAL": "live", "EJAL_API_KEY": "test-key"}), \
                mock.patch("integrations.clients._open", return_value=Resp()) as op:
            payload = clients.fetch_ejal(clients_codes(), lambda s, t, l: seen.append(s))
        req = op.call_args[0][0]
        self.assertEqual(req.get_header("X-api-key"), "test-key")
        self.assertEqual(json.loads(req.data)["panchayat_nrega_id"], GP)
        self.assertEqual(seen, [1])
        self.assertEqual(payload["works"][0]["quantity"], 2)

    # ---------------- eGramSwaraj

    def test_lat_lon_parsing(self):
        self.assertEqual(sync.parse_lat_lon("23.751873333333332-77.20152333333334"), [[23.751873333333332, 77.20152333333334]])
        self.assertEqual(len(sync.parse_lat_lon("23.7654506,23.751948333333335,23.75196-77.205485,77.201205,77.20123833333334")), 3)
        self.assertEqual(sync.parse_lat_lon("garbage"), [])

    def test_egramswaraj_live_rows_grouped(self):
        LocationCode.objects.filter(level="gp", nrega_code=GP).update(lgd_code="999999")
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_EGRAMSWARAJ": "live"}), \
                mock.patch("integrations.clients._get", side_effect=lambda url, *a, **k: json.dumps(EGS_ROWS if url.endswith("/2024") else []).encode()) as g:
            run = sync.sync_assets(GP)
        self.assertTrue(run.ok, run.message)
        self.assertIn("/22/999999/2024", " ".join(c.args[0] for c in g.call_args_list))
        road = ExternalAsset.objects.get(asset_cd="497998030")
        self.assertEqual(road.shape, "line")
        self.assertEqual(len(road.coords), 2)  # two geotag rows -> two line parts
        self.assertEqual(ExternalAsset.objects.get(asset_cd="497997981").shape, "point")

    def test_egramswaraj_live_needs_lgd(self):
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_EGRAMSWARAJ": "live"}):
            run = sync.sync_assets("3310014001")  # a Panchayat without a sample: the error is shown
        self.assertFalse(run.ok)
        self.assertIn("LGD code not loaded", run.message)

    def test_assets_api_hides_hindi_and_serves_photo(self):
        sync.sync_assets(GP)
        c = self.login()
        r = self.call(c, "get", f"/data/assets/{GP}").json()
        self.assertGreater(r["count"], 0)
        self.assertNotIn("name", r["items"][0])  # Hindi asset name is not sent
        self.assertFalse(any("ऀ" <= ch <= "ॿ" for ch in json.dumps(r, ensure_ascii=False)))
        p = self.call(c, "get", f"/data/assets/{GP}/photo/{r['items'][0]['id']}")
        self.assertEqual(p.status_code, 200)
        self.assertEqual(p["Content-Type"], "image/jpeg")
        self.assertEqual(self.call(c, "get", f"/data/assets/{GP}/photo/12345").status_code, 404)

    # ---------------- Jal Shakti

    def test_jalshakti_sample_and_invalid_token(self):
        self.assertTrue(sync.sync_water(GP).ok)
        self.assertEqual(WaterSource.objects.count(), 6)
        LocationCode.objects.filter(level="gp", nrega_code=GP).update(lgd_code="999999")
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_JALSHAKTI": "live"}), \
                mock.patch("integrations.clients._get", return_value=b'{"Status":false,"Message":"InValid token","Result":null}'):
            run = sync.sync_water(GP)
        self.assertFalse(run.ok)
        self.assertIn("InValid token", run.message)
        self.assertEqual(WaterSource.objects.count(), 6)  # saved data kept

    # ---------------- access

    def test_access(self):
        c = self.login()
        self.assertEqual(self.call(c, "get", "/data/assets/3310014001").status_code, 403)  # another Panchayat
        self.assertEqual(self.call(c, "get", "/data/sources").status_code, 403)  # planners cannot manage sources
        d = self.login("kanker_district")
        self.assertEqual(self.call(d, "get", "/data/sources").status_code, 200)
        self.assertEqual(self.call(d, "post", "/data/sources/estimates/refresh").status_code, 200)
        self.assertEqual(EstimateTemplate.objects.count(), 4)

    def test_manual_match_survives_refresh(self):
        sync.sync_estimates("33")
        d = self.login("kanker_district")
        self.assertEqual(self.call(d, "put", "/data/estimates/22/match", {"catalogue_id": 507}).status_code, 200)
        sync.sync_estimates("33")
        t = EstimateTemplate.objects.get(template_id=22)
        self.assertEqual((t.catalogue_id, t.match), (507, "manual"))

    def test_location_codes_loaded(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write("level,nrega_code,lgd_code,name\ngp,3310014060,123456,Sureli\n")
        call_command("load_location_codes", f.name, verbosity=0)
        from integrations import codes
        self.assertEqual(codes.lgd_for_gp(GP), ("22", "123456"))

    def test_location_codes_from_master_file(self):
        """The MoRD master file (one '|' row per village) loads, with the --state filter; villages without an LGD GP code are skipped."""
        import tempfile
        head = ("STATE_CODE|STATE_NAME|DISTRICT_CODE|DISTRICT_NAME|BLOCK_CODE|BLOCK_NAME|PANCHAYAT_CODE|PANCHAYAT_NAME|VILLAGE_CODE|VILLAGE_NAME|"
                "LGD_ST_Code|LGD_ST_Name|LGD_Dist_Code|LGD_Dist_Name|LGD_Block_Code|LGD_Block_Name|LGD_Panch_Code|LGD_Panch_Name|LGD_Village_Code|LGD_Village_Name\n")
        rows = ["33|CHHATTISGARH|3310|KANKER|3310014|KANKER|3310014060|Sureli|3310014060001|Koliyari|22|CG|381|KANKER|3662|KANKER|126272|SURELI|447811|Koliyari",
                "33|CHHATTISGARH|3310|KANKER|3310014|KANKER|3310014060|Sureli|3310014060003|Sureli|22|CG|381|KANKER|3662|KANKER|126272|SURELI|447809|Sureli",
                "33|CHHATTISGARH|3310|KANKER|3310014|KANKER|3310014061|Nogp|3310014061001|X|22|CG|381|KANKER|3662|KANKER||||",
                "01|ANDAMAN|0101|SOUTH|0101001|Prothrapur|0101001002|GOVINDNAGAR|0101001002001|G|35|AN|602|SA|6496|P|234510|G|645517|G"]
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write(head + "\n".join(rows) + "\n")
        call_command("load_location_codes", f.name, "--state", "33", verbosity=0)
        from integrations import codes
        from integrations.models import LocationCode
        self.assertEqual(codes.lgd_for_gp(GP), ("22", "126272"))
        self.assertEqual((codes.lgd("district", "3310"), codes.lgd("block", "3310014")), ("381", "3662"))
        self.assertFalse(LocationCode.objects.filter(nrega_code="0101001002").exists())
        self.assertEqual(codes.lgd("gp", "3310014061"), "")

    # ---------------- QA fixes (20 Nov 2026)

    def test_stale_browser_copy_cannot_overwrite_saved_plan(self):
        """QA bug 1: a browser holding the sample works (or an older copy) must not replace a newer saved plan."""
        c = self.login()
        w = lambda i: {"id": f"R{i}", "cid": 41, "name": "Construction of Main Canal for Community", "cat": "Category 1 - Water", "unit": "Meters", "local": f"Canal {i}", "qty": 10}
        url = f"/plans/gp/{GP}/{FY}"
        r = self.call(c, "put", url, {"works": [w(1), w(2)], "annual_order": [], "base": ""})  # first save
        self.assertEqual(r.status_code, 200, r.content)
        at = r.json()["updated_at"]
        r = self.call(c, "put", url, {"works": [w(1), w(2), w(3)], "annual_order": [], "base": at})  # browser A adds a work
        self.assertEqual(r.status_code, 200)
        # browser B never loaded the saved copy, or loaded the older one: refused, nothing lost
        self.assertEqual(self.call(c, "put", url, {"works": [w(9)], "annual_order": [], "base": ""}).status_code, 409)
        self.assertEqual(self.call(c, "put", url, {"works": [w(9)], "annual_order": [], "base": at}).status_code, 409)
        self.assertEqual(len(self.call(c, "get", url).json()["works"]), 3)

    def test_sample_data_stays_with_sureli(self):
        """QA bug 3: in sample mode, opening another Panchayat must not move Sureli's sample points to it."""
        other = "3310014001"
        for job in (sync.sync_water, sync.sync_assets):
            self.assertTrue(job(GP).ok)
            self.assertTrue(job(other).ok)
        self.assertEqual(WaterSource.objects.filter(gp_code=GP).count(), 6)
        self.assertEqual(WaterSource.objects.filter(gp_code=other).count(), 0)
        self.assertEqual(ExternalAsset.objects.filter(gp_code=GP).exclude(source="mord_csv").count(), 8)
        self.assertEqual(ExternalAsset.objects.filter(gp_code=other).count(), 0)

    def test_assets_gone_from_api_are_removed(self):
        """QA item 9: an asset the API no longer returns (for the years loaded) is removed; older years are kept."""
        LocationCode.objects.update_or_create(level="gp", nrega_code=GP, defaults={"lgd_code": "126272", "name": "Sureli"})
        ExternalAsset.objects.create(source="egramswaraj", gp_code=GP, asset_cd="111", fin_yr="2024-2025", shape="point", coords=[])
        ExternalAsset.objects.create(source="egramswaraj", gp_code=GP, asset_cd="222", fin_yr="2015-2016", shape="point", coords=[])
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_EGRAMSWARAJ": "live"}), \
             mock.patch.object(clients, "fetch_egramswaraj", side_effect=lambda st, gp, y: EGS_ROWS if y == 2024 else []):
            self.assertTrue(sync.sync_assets(GP, years=[2024, 2025]).ok)
        cds = set(ExternalAsset.objects.filter(gp_code=GP).exclude(source="mord_csv").values_list("asset_cd", flat=True))
        self.assertEqual(cds, {"497998030", "497997981", "222"})

    def test_manual_unlink_kept_and_one_template_per_work(self):
        """QA item 5: Not linked by hand survives a refresh; a work cannot get a second template."""
        sync.sync_estimates("33")
        d = self.login("kanker_district")
        self.assertEqual(self.call(d, "put", "/data/estimates/22/match", {"catalogue_id": None}).status_code, 200)
        sync.sync_estimates("33")
        t = EstimateTemplate.objects.get(template_id=22)
        self.assertEqual((t.catalogue_id, t.match), (None, "manual"))
        taken = EstimateTemplate.objects.get(template_id=23).catalogue_id
        r = self.call(d, "put", "/data/estimates/24/match", {"catalogue_id": taken})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Template 23", r.json()["detail"])

    # ---------------- live by default, sample as fallback (23 Nov 2026)

    def test_default_modes(self):
        with mock.patch.dict(os.environ, {"VGPP_API_MODE": "", "JALSHAKTI_TOKEN": "", "VGPP_WORKS_USERNAME": ""}):
            self.assertEqual([clients.mode(s) for s in clients.SOURCES], ["live", "live", "live", "sample", "live", "sample"])
            with mock.patch.dict(os.environ, {"JALSHAKTI_TOKEN": "abc"}):
                self.assertEqual(clients.mode("jalshakti"), "live")
            with mock.patch.dict(os.environ, {"VGPP_API_MODE_EJAL": "sample"}):
                self.assertEqual(clients.mode("ejal"), "sample")

    def test_live_failure_never_shows_sample(self):
        """No sample data is ever shown in place of live data: the failed run is recorded and nothing is loaded."""
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_ESTIMATES": "live"}),                 mock.patch.object(clients, "fetch_estimates", side_effect=clients.ApiError("connection refused")):
            run = sync.sync_estimates("33")
            self.assertFalse(run.ok)
            self.assertEqual(EstimateTemplate.objects.filter(active=True).count(), 0)

    def test_ejal_failure_keeps_saved_recommendations(self):
        self.assertEqual(sync.run_recommendation(GP).status, "done")
        with mock.patch.object(clients, "fetch_ejal", side_effect=clients.ApiError("timeout")):
            rec = sync.run_recommendation(GP)
        self.assertEqual(rec.status, "done")
        self.assertTrue(rec.works)
        self.assertIn("latest run failed", rec.error)

    def test_assets_without_lgd_show_error_not_sample(self):
        LocationCode.objects.filter(level="gp", nrega_code=GP).update(lgd_code="")
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_EGRAMSWARAJ": "live"}):
            self.assertFalse(sync.sync_assets(GP).ok)
            self.assertEqual(ExternalAsset.objects.filter(gp_code=GP).exclude(source="mord_csv").count(), 0)

    def test_location_codes_missing_file(self):
        from django.core.management.base import CommandError
        with self.assertRaisesMessage(CommandError, "File not found"):
            call_command("load_location_codes", "/no/such/file.csv", verbosity=0)


def clients_codes():
    from integrations import codes
    return codes.nrega_chain(GP)


class RefreshPolicyTests(TestCase):
    @mock.patch.dict(os.environ, ENV)
    def test_refresh_stale_starts_old_sources_only(self):
        from workflow.models import Plan
        Plan.objects.create(level="gp", unit_code=GP, fy="2027-28")  # only Panchayats with a planner or a plan are refreshed
        first = sync.refresh_stale()
        self.assertIn("estimates", first)
        self.assertIn("nris", first)
        self.assertEqual(sync.refresh_stale(), [])  # all fresh now: nothing is called again
