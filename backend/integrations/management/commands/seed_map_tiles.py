"""Download map tiles of an area in advance into our tile cache, so the maps work even when Bhuvan or
India-WRIS is down.

    python manage.py seed_map_tiles                                  # Sureli GP area, all layers, zoom 10-16
    python manage.py seed_map_tiles --bbox 80.9,20.0,81.6,20.6 --max-zoom 14   # a larger area (west,south,east,north)
    python manage.py seed_map_tiles --layers stream,drn,vill --refresh          # some layers, fetch again
    python manage.py seed_map_tiles --gp 3310014060                  # the area of a GP saved in the boundaries table

It is polite to the government servers: a few requests at a time. Running it again only fetches missing tiles.
"""
from concurrent.futures import ThreadPoolExecutor

from django.core.management.base import BaseCommand, CommandError

from integrations import maps
from integrations.models import Boundary


class Command(BaseCommand):
    help = "Download map tiles of an area into the server's map cache"

    def add_arguments(self, parser):
        parser.add_argument("--bbox", help="west,south,east,north in degrees")
        parser.add_argument("--gp", help="NREGA GP code whose boundary is saved (default Sureli 3310014060)")
        parser.add_argument("--margin", type=float, default=0.01, help="degrees added around a GP (default 0.01, about 1 km)")
        parser.add_argument("--layers", default="all", help="comma-separated layer ids, or all")
        parser.add_argument("--min-zoom", type=int, default=10)
        parser.add_argument("--max-zoom", type=int, default=16)
        parser.add_argument("--workers", type=int, default=4)
        parser.add_argument("--refresh", action="store_true", help="fetch again even when a saved tile exists")
        parser.add_argument("--max-tiles", type=int, default=20000, help="stop if the area needs more tiles than this")

    def handle(self, bbox, gp, margin, layers, min_zoom, max_zoom, workers, refresh, max_tiles, **o):
        if bbox:
            try:
                w, s, e, n = [float(v) for v in bbox.split(",")]
            except ValueError:
                raise CommandError("--bbox must be west,south,east,north") from None
        else:
            b = Boundary.objects.filter(kind="gp", code=gp or "3310014060").first()
            if not b:
                raise CommandError(f"No saved boundary for GP {gp or '3310014060'}. Give --bbox, or load boundaries first.")
            w, s, e, n = b.west - margin, b.south - margin, b.east + margin, b.north + margin
        gp = gp or "3310014060"
        avail = maps.available(gp)
        ids = [k for k, v in avail.items() if v] if layers == "all" else [x.strip() for x in layers.split(",") if x.strip()]
        bad = [x for x in ids if not avail.get(x)]
        if bad:
            raise CommandError(f"Not available for {gp}: {', '.join(bad)}. Available: {', '.join(k for k, v in avail.items() if v)}")
        min_zoom, max_zoom = max(maps.MIN_Z, min_zoom), min(maps.MAX_Z, max_zoom)
        jobs = [(lid, z, x, y) for z in range(min_zoom, max_zoom + 1) for x, y in maps.tiles_for_bbox(s, w, n, e, z) for lid in ids]
        if len(jobs) > max_tiles:
            raise CommandError(f"{len(jobs)} tiles needed; lower --max-zoom, use a smaller area, or raise --max-tiles.")
        self.stdout.write(f"{len(jobs)} tiles: {len(ids)} layers, zoom {min_zoom}-{max_zoom}, area {w:.3f},{s:.3f},{e:.3f},{n:.3f}")
        count = {"hit": 0, "miss": 0, "stale": 0, "fail": 0}
        fails = {}

        if not any(maps.NATIONAL.get(i, ("",))[0] == "wris" for i in ids):
            maps.DOWN_AFTER = 10 ** 9  # keep trying Bhuvan through dropped connections
        for lid in ids:
            try:
                maps.legend(lid, gp)
            except maps.MapError:
                pass

        def one(job):
            try:
                state = maps.tile(*job, refresh=refresh, gp=gp)[1]
                return ("fail", job[0], "not fetched yet") if state == "scaled" else (state, job[0], "")
            except maps.MapError as ex:
                return "fail", job[0], str(ex)
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
            for i, (state, lid, err) in enumerate(pool.map(one, jobs), 1):
                count[state] += 1
                if err:
                    fails.setdefault(lid, err)
                if i % 200 == 0:
                    self.stdout.write(f"  {i}/{len(jobs)} ...")
        self.stdout.write(f"Done: {count['miss']} downloaded, {count['hit']} already saved, {count['stale']} old copies kept, {count['fail']} failed")
        for lid, err in fails.items():
            self.stdout.write(f"  {lid}: {err}")
