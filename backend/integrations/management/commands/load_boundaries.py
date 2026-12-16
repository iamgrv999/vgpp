"""Load boundaries into our database (GeoJSON, lng/lat).

    python manage.py load_boundaries --builtin
        the Sureli GP boundary that ships with the MVP (also done by seed_demo)
    python manage.py load_boundaries villages.geojson --kind village --code-field LGD_CODE --name-field NAME --parent-field GP_CODE
        any GeoJSON FeatureCollection of polygons (for example village or GP boundaries from the state,
        Survey of India or NRSC); the property names are given with the --*-field options
    python manage.py load_boundaries --wris-watersheds --bbox 80.9,20.0,81.6,20.6
        India-WRIS watersheds that touch an area (fetched as GeoJSON from India-WRIS)

Running it again updates the same codes.
"""
import json
import urllib.parse
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from integrations import boundaries, maps
from integrations.models import Boundary

WRIS_QUERY = "https://arc.indiawris.gov.in/server/rest/services/SubInfoSysLCC/River_StreamOrder/MapServer/3/query"


class Command(BaseCommand):
    help = "Load boundaries (GeoJSON) into the VGPP database"

    def add_arguments(self, parser):
        parser.add_argument("file", nargs="?")
        parser.add_argument("--kind", choices=[k for k, _ in Boundary.KINDS])
        parser.add_argument("--code-field")
        parser.add_argument("--name-field", default="")
        parser.add_argument("--parent-field", default="")
        parser.add_argument("--parent", default="", help="parent code for every feature (if there is no parent field)")
        parser.add_argument("--source", default="")
        parser.add_argument("--builtin", action="store_true")
        parser.add_argument("--wris-watersheds", action="store_true")
        parser.add_argument("--bbox", help="west,south,east,north (for --wris-watersheds)")

    def handle(self, file, kind, code_field, name_field, parent_field, parent, source, builtin, wris_watersheds, bbox, **o):
        if builtin:
            boundaries.load_builtin()
            self.stdout.write("Loaded the built-in Sureli GP boundary")
            return
        if wris_watersheds:
            if bbox:
                w, s, e, n = [float(v) for v in bbox.split(",")]
            else:
                if not Boundary.objects.filter(kind="gp", code="3310014060").exists():
                    boundaries.load_builtin()
                b = Boundary.objects.get(kind="gp", code="3310014060")
                w, s, e, n = b.west, b.south, b.east, b.north
            q = {"geometry": f"{w},{s},{e},{n}", "geometryType": "esriGeometryEnvelope", "inSR": 4326, "outSR": 4326,
                 "spatialRel": "esriSpatialRelIntersects", "outFields": "*", "returnGeometry": "true", "f": "geojson"}
            try:
                body, _ = maps._fetch(WRIS_QUERY + "?" + urllib.parse.urlencode(q), timeout=60)
                fc = json.loads(body)
            except (maps.MapError, ValueError) as ex:
                raise CommandError(f"India-WRIS: {ex}") from None
            saved, skipped = boundaries.load_geojson(fc, "watershed", "wsconc", "wsconc", "", "", "India-WRIS")
        else:
            if not file or not kind or not code_field:
                raise CommandError("Give a GeoJSON file with --kind and --code-field (or use --builtin / --wris-watersheds).")
            path = Path(file)
            if not path.is_file():
                raise CommandError(f"File not found: {file}")
            try:
                fc = json.loads(path.read_text(encoding="utf-8-sig"))
            except ValueError as ex:
                raise CommandError(f"Not a GeoJSON file: {ex}") from None
            saved, skipped = boundaries.load_geojson(fc, kind, code_field, name_field, parent_field, parent, source or path.name)
        self.stdout.write(f"Loaded {saved} boundaries" + (f", skipped {len(skipped)}: {skipped[:5]}" if skipped else ""))
