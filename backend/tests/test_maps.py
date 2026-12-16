"""Map tile cache, "what is here" and boundaries.  Run: python manage.py test tests"""
import io
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.test import Client, TestCase

from integrations import maps
from integrations.models import Boundary

API = "/vbgramg/vgpp/api"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50


class MapTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        p = mock.patch.dict(os.environ, {"VGPP_MAP_CACHE_DIR": self.dir})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)
        caps = ["basemap:CG_Vill", "watershed:CG_WS", "sisdpv2:CH_Kanker_lulc_v2", "lulc:CH_LULC50K_1516", "ld:CH_LD50K_1516", "erosion:CH_ERO50K_0506",
                "wasteland:CH_WL50K_1516", "sdv:ch_slope", "iwmp:CH_KANKER_drn", "geomorphology:CH_GM50K_0506", "lineament:CH_LN50K_0506", "pmgsy_v2:Habitation_CH"]
        cp = mock.patch.object(maps, "capabilities", return_value={n.lower(): n for n in caps})  # Bhuvan's layer list, no network
        cp.start()
        self.addCleanup(cp.stop)
        self.c = Client()
        self.c.post(f"{API}/auth/login", json.dumps({"username": "sureli_planner", "password": "demo-password"}), content_type="application/json")

    def test_layer_ids_match_the_browser_list(self):
        js = (Path(settings.BASE_DIR).parent / "frontend/html/assets/js/bhuvan.js").read_text(encoding="utf-8")
        ids = re.findall(r"\{ id: '(\w+)',\s+host: '(\w+)'", js)
        self.assertEqual({i for i, _h in ids}, maps.LAYER_IDS)
        national = {i: h for i, h in ids if i in maps.NATIONAL}
        self.assertEqual(national, {i: h for i, (h, _l) in maps.NATIONAL.items()})

    def test_tile_fetched_once_then_from_cache(self):
        with mock.patch.object(maps, "_fetch", return_value=(PNG, "image/png")) as f:
            r1 = self.c.get(f"{API}/maps/tiles/stream/14/11891/7316.png")
            r2 = self.c.get(f"{API}/maps/tiles/stream/14/11891/7316.png")
        self.assertEqual((r1.status_code, r1["X-Map-Cache"], r2["X-Map-Cache"]), (200, "miss", "hit"))
        self.assertEqual(r2.content, PNG)
        self.assertEqual(f.call_count, 1)
        url = f.call_args[0][0]
        self.assertIn("arc.indiawris.gov.in", url)
        self.assertIn("LAYERS=6", url)
        self.assertIn("SRS=EPSG%3A3857", url)

    def test_saved_tile_served_when_government_server_is_down(self):
        with mock.patch.object(maps, "_fetch", return_value=(PNG, "image/png")):
            self.c.get(f"{API}/maps/tiles/drn/14/11891/7316.png?gp=3310014060")
        with mock.patch.dict(os.environ, {"VGPP_MAP_CACHE_DAYS": "0"}), \
                mock.patch.object(maps, "_fetch", side_effect=maps.MapError("Could not reach bhuvan")):
            r = self.c.get(f"{API}/maps/tiles/drn/14/11891/7316.png?gp=3310014060")
            self.assertEqual((r.status_code, r["X-Map-Cache"]), (200, "stale"))
            self.assertEqual(self.c.get(f"{API}/maps/tiles/drn/14/11891/7317.png?gp=3310014060").status_code, 502)

    def test_error_answer_not_cached_and_unknown_layer_refused(self):
        with mock.patch.object(maps, "_fetch", return_value=(b"<ServiceExceptionReport/>", "application/vnd.ogc.se_xml")):
            self.assertEqual(self.c.get(f"{API}/maps/tiles/drn/14/11891/7316.png?gp=3310014060").status_code, 502)
        self.assertFalse(any(Path(self.dir).rglob("*.png")))
        self.assertEqual(self.c.get(f"{API}/maps/tiles/evil/14/1/1.png").status_code, 404)
        self.assertEqual(self.c.get(f"{API}/maps/tiles/drn/25/1/1.png?gp=3310014060").status_code, 404)
        self.assertEqual(Client().get(f"{API}/maps/tiles/drn/14/11891/7316.png?gp=3310014060").status_code, 401)

    def test_info_cached(self):
        answer = json.dumps({"features": [{"properties": {"Order number as per Strahler method": 3, "Shape": "Polyline"}}]}).encode()
        with mock.patch.object(maps, "_fetch", return_value=(answer, "application/geo+json")) as f:
            a = self.c.get(f"{API}/maps/info/stream?lat=20.25&lng=81.29&z=16").json()
            b = self.c.get(f"{API}/maps/info/stream?lat=20.25&lng=81.29&z=16").json()
        self.assertEqual(a, b)
        self.assertEqual(a["properties"]["Order number as per Strahler method"], 3)
        self.assertEqual(f.call_count, 1)
        self.assertIn("INFO_FORMAT=application%2Fgeo%2Bjson", f.call_args[0][0])

    def test_tile_maths(self):
        x, y, i, j = maps.lonlat_to_tile(81.29, 20.25, 14)
        w, s, e, n = maps.tile_bbox(14, x, y)
        self.assertTrue(w < 81.29 * 20037508.34 / 180 < e)
        self.assertEqual(len(maps.tiles_for_bbox(20.24, 81.28, 20.26, 81.30, 10)), 1)

    def test_seed_command(self):
        out = io.StringIO()
        with mock.patch.object(maps, "_fetch", return_value=(PNG, "image/png")):
            call_command("seed_map_tiles", "--layers", "stream,drn", "--min-zoom", "12", "--max-zoom", "13", stdout=out)
            call_command("seed_map_tiles", "--layers", "stream,drn", "--min-zoom", "12", "--max-zoom", "13", stdout=out)
        text = out.getvalue()
        n = int(re.search(r"(\d+) tiles:", text).group(1))
        self.assertIn(f"Done: {n} downloaded", text)
        self.assertIn(f"Done: 0 downloaded, {n} already saved", text)

    def test_boundaries(self):
        self.assertTrue(Boundary.objects.filter(kind="gp", code="3310014060").exists())  # built in, by seed_demo
        fc = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"LGD": "433001", "NAME": "Sureli", "GP": "3310014060"},
             "geometry": {"type": "Polygon", "coordinates": [[[81.28, 20.25], [81.29, 20.25], [81.29, 20.26], [81.28, 20.25]]]}},
            {"type": "Feature", "properties": {"LGD": "999", "NAME": "Bad"},
             "geometry": {"type": "Polygon", "coordinates": [[[20.25, 81.28], [20.26, 81.29], [20.25, 81.28]]]}}]}
        f = Path(self.dir) / "v.geojson"
        f.write_text(json.dumps(fc))
        out = io.StringIO()
        call_command("load_boundaries", str(f), "--kind", "village", "--code-field", "LGD", "--name-field", "NAME", "--parent-field", "GP", stdout=out)
        self.assertIn("Loaded 1 boundaries, skipped 1", out.getvalue())
        r = self.c.get(f"{API}/maps/boundaries?kind=village&parent=3310014060").json()
        self.assertEqual((r["count"], r["features"][0]["properties"]["name"]), (1, "Sureli"))
        self.assertEqual(self.c.get(f"{API}/maps/boundaries?kind=village&bbox=80,19,80.5,19.5").json()["count"], 0)
        self.assertEqual(self.c.get(f"{API}/maps/boundaries?kind=gp&bbox=81.2,20.2,81.4,20.4").json()["count"], 1)

    def test_wris_watersheds(self):
        fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"wsconc": "C08MAM04", "area_sqkm": 345.2},
              "geometry": {"type": "Polygon", "coordinates": [[[81.2, 20.2], [81.4, 20.2], [81.4, 20.4], [81.2, 20.2]]]}}]}
        with mock.patch.object(maps, "_fetch", return_value=(json.dumps(fc).encode(), "application/geo+json")) as f:
            call_command("load_boundaries", "--wris-watersheds", stdout=io.StringIO())
        self.assertIn("f=geojson", f.call_args[0][0])
        b = Boundary.objects.get(kind="watershed", code="C08MAM04")
        self.assertEqual((b.source, b.props["area_sqkm"]), ("India-WRIS", 345.2))
