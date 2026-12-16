"""Completed assets MoRD sends as CSV (sureli-available-assets.csv, 26 Nov 2026)."""
import tempfile
from pathlib import Path

from django.test import TestCase

from integrations.api import place_assets
from integrations.management.commands import load_asset_csv
from integrations.models import ExternalAsset

HEAD = "﻿#,Work Code,Geotagged Stage,Permissible Work,Work Name,Sub Theme,Theme,Local Name,Scheme,Latitude,Longitude\n"
ROWS = [
    "1,3310014060/WH/1111588421,2,Rejuvenation of Pond for Community,Rejuvenation of Pond for Community,Renovation of traditional water bodies,Water Security,तालाब,MGNREGA,20.260083,81.29121\n",
    "2,3310014060/IF/2222,3,Construction of Farm Pond for Individual,Construction of Farm Pond for Individual,Farm ponds,Water Security,Farm pond Koliyari,MGNREGA,20.25,81.30\n",
    "3,,3,Construction of Farm Pond for Individual,x,x,Water Security,x,MGNREGA,20.25,81.30\n",  # no work code: skipped
]


class AssetCsvTests(TestCase):
    def write(self, rows):
        f = Path(tempfile.mkdtemp()) / "a.csv"
        f.write_text(HEAD + "".join(rows), encoding="utf-8")
        return f

    def test_load_and_reload(self):
        self.assertEqual(load_asset_csv.load_file(self.write(ROWS)), {"3310014060": 2})
        self.assertEqual(load_asset_csv.load_file(self.write(ROWS[1:2])), {"3310014060": 1})  # a new file replaces the GP's rows
        self.assertEqual(ExternalAsset.objects.filter(source="mord_csv").count(), 1)

    def test_missing_column(self):
        f = Path(tempfile.mkdtemp()) / "b.csv"
        f.write_text("Work Code,Latitude\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_asset_csv.load_file(f)

    def test_place_assets_merge_with_nris_and_english_only(self):
        load_asset_csv.load_file(self.write(ROWS))
        ExternalAsset.objects.create(source="nris", gp_code="3310014060", asset_cd="CH-1", activity_name="MGNREGA",
                                     category="Core Rural Infrastructure", sub_category="Farm Pond", shape="point",
                                     lat=20.25, lng=81.30, raw=[{"SchemeAssetId": "3310014060/IF/2222"}])
        a = place_assets("3310014060")
        self.assertEqual(len(a), 2)  # the NRIS asset and its CSV row are one asset
        nris = next(x for x in a if x["src"] == "nris")
        self.assertEqual((nris["work"], nris["stage"]), ("Construction of Farm Pond for Individual", "3"))
        csv_row = next(x for x in a if x["src"] == "mord_csv")
        self.assertEqual(csv_row["work"], "Rejuvenation of Pond for Community")
        self.assertEqual(csv_row["local"], "Rejuvenation of Pond for Community")  # Hindi name hidden, English work name shown


PIPE_HEAD = "Work Code|Geotagged Stage|Permissible Work|Work Name|Sub Theme|Theme|Local Name|Scheme|Latitude|Longitude\n"


class AssetCsvPipeTests(TestCase):
    """MoRD's 27 Nov 2026 files: "|" separated, no # column, several geotags per work, some codes without a Panchayat."""

    def load(self, rows):
        f = Path(tempfile.mkdtemp()) / "p.csv"
        f.write_text("﻿" + PIPE_HEAD + "".join(rows), encoding="utf-8")
        skipped = {}
        return load_asset_csv.load_file(f, skipped), skipped

    def row(self, code, lat, lng, stage="3"):
        return f"{code}|{stage}|Construction of Cattle Shelter for Individual|x|Shelters|Category 3 - Livelihood-related Infrastructure|y|MGNREGA|{lat}|{lng}\n"

    def test_pipe_file_and_several_geotags_make_one_point_work(self):
        gp = "2726009034"
        rows = [self.row(f"{gp}/IF/1", 24.1100, 73.8500), self.row(f"{gp}/IF/1", 24.1100, 73.8500),  # repeated geotag
                self.row(f"{gp}/IF/1", 24.1101, 73.8501), self.row(f"{gp}/IF/1", 24.1150, 73.8600),  # 2 together, 1 far
                self.row(f"{gp}/IF/2", 24.12, 73.85, "0")]
        done, skipped = self.load(rows)
        self.assertEqual(done, {gp: 2})
        a = ExternalAsset.objects.get(asset_cd=f"{gp}/IF/1")
        self.assertEqual((a.shape, round(a.lat, 4), round(a.lng, 4)), ("point", 24.1100, 73.85))  # the spot most geotags share
        self.assertEqual(len(a.raw["geotags"]), 3)  # repeats dropped, none lost
        self.assertGreater(a.raw["spread_m"], 500)
        out = {x["id"]: x for x in place_assets(gp)}
        self.assertEqual((out[f"{gp}/IF/1"]["geotags"], out[f"{gp}/IF/2"]["geotags"]), (3, 1))
        self.assertEqual(out[f"{gp}/IF/1"]["shape"], "point")

    def test_rows_without_a_panchayat_code_are_reported_not_loaded(self):
        done, skipped = self.load([self.row("SR-25103", 24.1, 73.8), self.row("Jp Kanker - 1019", 20.2, 81.3),
                                   self.row("3310014060/IF/9", 20.25, 81.3), self.row("3310/WC/5", 20.26, 81.31)])
        self.assertEqual(done, {"3310014060": 2})  # the shortened 3310/... code joins the file's one Panchayat
        self.assertEqual(len(skipped["work code has no NREGA Panchayat code"]), 2)

    def test_api_assets_come_first_and_csv_fills_the_rest(self):
        """The saved NRIS / eGramSwaraj asset is the one shown when the CSV lists the same work."""
        gp = "3310014060"
        self.load([self.row(f"{gp}/IF/7", 20.25, 81.30), self.row(f"{gp}/IF/8", 20.26, 81.31)])
        ExternalAsset.objects.create(source="nris", gp_code=gp, asset_cd="N1", activity_name="MGNREGA", category="Water",
                                     sub_category="Pond", shape="point", lat=20.25, lng=81.30, raw=[{"SchemeAssetId": f"{gp}/IF/7"}])
        out = place_assets(gp)
        self.assertEqual(sorted(x["src"] for x in out), ["mord_csv", "nris"])
        self.assertEqual(next(x for x in out if x["src"] == "mord_csv")["id"], f"{gp}/IF/8")
