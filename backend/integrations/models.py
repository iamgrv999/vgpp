"""Data fetched from government APIs, kept in our own database.

Screens read only these tables, never a government API directly, so planning keeps working when an
API is slow or down. Every record keeps the raw response ("raw") for audit and re-processing.
Fields use standard Django types only (geometry as GeoJSON-style lists), so the same code runs on
SQLite (laptop / MVP) and PostgreSQL (server).
"""
from django.db import models
from django.utils import timezone


class LocationCode(models.Model):
    """NREGA code and LGD code of the same State / District / Block / Gram Panchayat.

    The MVP works on NREGA codes. eGramSwaraj and Jal Shakti need LGD codes, so they are looked up here.
    Load the official mapping with:  python manage.py load_location_codes <file.csv>
    """
    LEVELS = [("state", "State"), ("district", "District"), ("block", "Block"), ("gp", "Gram Panchayat")]
    level = models.CharField(max_length=10, choices=LEVELS)
    nrega_code = models.CharField(max_length=12)
    lgd_code = models.CharField(max_length=12, blank=True)
    name = models.CharField(max_length=120)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["level", "nrega_code"], name="one_code_per_level")]

    def __str__(self):
        return f"{self.level} {self.nrega_code} -> LGD {self.lgd_code or '?'} ({self.name})"


class SyncRun(models.Model):
    """One fetch from one API: when, for what, whether it worked. Shown on the Data sources page."""
    SOURCES = [("estimates", "Estimates (Model Sharing)"), ("ejal", "e-Jal recommended works"),
               ("egramswaraj", "eGramSwaraj assets"), ("jalshakti", "Jal Shakti water sources"),
               ("nris", "NRIS rural assets"), ("nris_ids", "NRIS work IDs"), ("works", "Permissible works (NREGA)")]
    source = models.CharField(max_length=20, choices=SOURCES)
    scope = models.CharField(max_length=40)  # state code or GP code
    mode = models.CharField(max_length=10)  # sample or live
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)
    ok = models.BooleanField(null=True)  # None while running
    records = models.PositiveIntegerField(default=0)
    message = models.TextField(blank=True)

    class Meta:
        indexes = [models.Index(fields=["source", "scope", "-started_at"])]


class PermissibleWork(models.Model):
    """One permissible work of a state, from the NREGA (NIC Team-3) Permissible Works API: the state's
    quantity range, rate, expenditure limit, unit and shape (Point / Line / Polygon). Linked by name to our
    catalogue of the 375 works; the screens use these values instead of the national list when present."""
    state_code = models.CharField(max_length=2, db_index=True)  # NREGA state code
    category_id = models.CharField(max_length=20, blank=True)
    sub_category_id = models.CharField(max_length=20, blank=True)
    name = models.CharField(max_length=400)  # vbgramgWorks (or permissibleWork)
    master_category = models.CharField(max_length=200, blank=True)
    sub_category = models.CharField(max_length=400, blank=True)
    work_type = models.CharField(max_length=200, blank=True)
    activity_type = models.CharField(max_length=60, blank=True)
    beneficiary_type = models.CharField(max_length=40, blank=True)
    shape_type = models.CharField(max_length=20, blank=True)
    unit = models.CharField(max_length=40, blank=True)
    unit_description = models.CharField(max_length=120, blank=True)
    min_unit = models.FloatField(null=True)
    max_unit = models.FloatField(null=True)
    rate = models.FloatField(null=True)
    limit_lakh = models.FloatField(null=True)  # expenditure limit, Rs lakh
    catalogue_id = models.IntegerField(null=True, db_index=True)
    raw = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["state_code", "catalogue_id"])]

    def __str__(self):
        return f"{self.state_code} {self.name}"


class EstimateTemplate(models.Model):
    """One model estimate from the DoRD Model Sharing API, matched to one of the 375 permissible works."""
    state_code = models.CharField(max_length=4)
    template_id = models.IntegerField()
    name = models.CharField(max_length=400)
    master_category = models.CharField(max_length=200, blank=True)
    sub_category = models.CharField(max_length=400, blank=True)
    work_type = models.CharField(max_length=120, blank=True)
    beneficiary_type = models.CharField(max_length=40, blank=True)
    work_cat_code = models.CharField(max_length=10, blank=True)
    shape_type = models.CharField(max_length=20, blank=True)
    unit_value = models.FloatField(null=True)  # e.g. 0.4 (Hectare); empty = per one work
    unit = models.CharField(max_length=30, blank=True)
    unskilled = models.FloatField(default=0)
    skilled = models.FloatField(default=0)
    semi_skilled = models.FloatField(default=0)
    material = models.FloatField(default=0)
    total = models.FloatField(default=0)
    labour_pct = models.FloatField(null=True)
    material_pct = models.FloatField(null=True)
    persondays = models.FloatField(null=True)
    # Match to the 375 permissible works: "sno" (S No. in the template name), "name", "manual", or "" (no match)
    sno = models.IntegerField(null=True)
    catalogue_id = models.IntegerField(null=True, db_index=True)
    match = models.CharField(max_length=10, blank=True)
    active = models.BooleanField(default=True)  # False when the template is no longer returned by the API
    raw = models.JSONField(default=dict)
    fetched_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["state_code", "template_id"], name="one_template_per_state")]


class Recommendation(models.Model):
    """e-Jal recommended works for one Gram Panchayat. The first run takes minutes (their AI pipeline),
    so it runs in the background and the screen shows the progress steps."""
    QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"
    gp_code = models.CharField(max_length=12, unique=True)
    status = models.CharField(max_length=10, default=QUEUED)
    step = models.IntegerField(default=0)
    steps = models.IntegerField(default=5)
    label = models.CharField(max_length=120, blank=True)
    works = models.JSONField(default=list)  # [{"work_name", "quantity", "catalogue_id"}]
    location = models.JSONField(default=dict)
    error = models.TextField(blank=True)
    mode = models.CharField(max_length=10, blank=True)
    requested_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True)


class ExternalAsset(models.Model):
    """A geotagged asset of a Gram Panchayat from eGramSwaraj (assets built from the Panchayat's own funds).
    eGramSwaraj returns one row per geotag point; rows of the same asset are merged here."""
    source = models.CharField(max_length=20, default="egramswaraj")
    gp_code = models.CharField(max_length=12, db_index=True)  # NREGA code (our key)
    asset_cd = models.CharField(max_length=60)  # eGramSwaraj asset code, or NRIS PublicAssetId
    fin_yr = models.CharField(max_length=10, blank=True)
    activity_cd = models.CharField(max_length=20, blank=True)
    activity_name = models.CharField(max_length=200, blank=True)
    activity_status = models.CharField(max_length=10, blank=True)
    cost = models.FloatField(null=True)
    name = models.CharField(max_length=400, blank=True)  # may be in Hindi; the English-only UI does not show it
    category = models.CharField(max_length=200, blank=True)
    sub_category = models.CharField(max_length=200, blank=True)
    shape = models.CharField(max_length=10, blank=True)  # point / line / area
    coords = models.JSONField(default=list)  # parts: [[[lat, lng], ...], ...] (one part per geotag row)
    lat = models.FloatField(null=True)  # representative point, for the list and duplicate check
    lng = models.FloatField(null=True)
    duplicate_of = models.CharField(max_length=60, blank=True)  # code of a nearby MGNREGA asset, if any
    raw = models.JSONField(default=list)
    fetched_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "asset_cd"], name="one_asset_per_source")]


class WaterSource(models.Model):
    """A geotagged drinking water source from Jal Shakti (JJM / CGWB)."""
    gp_code = models.CharField(max_length=12, db_index=True)  # NREGA code (our key)
    source_id = models.CharField(max_length=20, unique=True)
    village = models.CharField(max_length=120, blank=True)
    village_lgd = models.CharField(max_length=12, blank=True)
    category = models.CharField(max_length=60, blank=True)
    source_type = models.CharField(max_length=120, blank=True)
    location = models.CharField(max_length=300, blank=True)
    lat = models.FloatField()
    lng = models.FloatField()
    cgwb_reported = models.CharField(max_length=10, blank=True)
    raw = models.JSONField(default=dict)
    fetched_at = models.DateTimeField(auto_now=True)


class NrisWork(models.Model):
    """NRIS IDs of one planned work. The temporary ID is asked for when the Gram Sabha resolution is approved
    (after the NRIS duplicate check); the approved ID when the District approves the work. Both are kept with
    their times, as the NRIS document asks."""
    PENDING, TEMP, APPROVED, DUPLICATE, FAILED = "pending", "temp", "approved", "duplicate", "failed"
    level = models.CharField(max_length=10)  # plan level: gp or block
    unit_code = models.CharField(max_length=12)
    fy = models.CharField(max_length=7)
    work_id = models.CharField(max_length=40)  # the work's id in the plan
    resolution_id = models.IntegerField(null=True)
    gp_code = models.CharField(max_length=12)  # NREGA code of the GP the work lies in
    work_name = models.CharField(max_length=300, blank=True)
    scheme_work_id = models.CharField(max_length=80, blank=True)  # our id as sent to NRIS
    status = models.CharField(max_length=10, default=PENDING)
    feasible = models.BooleanField(null=True)
    nearby_asset = models.JSONField(default=dict, blank=True)  # the registered asset NRIS found nearby
    temp_id = models.CharField(max_length=60, blank=True)
    temp_at = models.DateTimeField(null=True)
    approved_id = models.CharField(max_length=60, blank=True)
    approved_at = models.DateTimeField(null=True)
    want_approved = models.BooleanField(default=False)  # the District has approved this work
    mode = models.CharField(max_length=10, blank=True)  # sample or live
    error = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["level", "unit_code", "fy", "work_id"], name="one_nris_row_per_work")]


class Boundary(models.Model):
    """An administrative or hydrological boundary kept in our database as GeoJSON (lng, lat), so maps and
    checks do not depend on a government map server being up. Loaded with load_boundaries / fetch_boundaries."""
    KINDS = [("state", "State"), ("district", "District"), ("block", "Block"), ("gp", "Gram Panchayat"),
             ("village", "Village"), ("watershed", "Watershed")]
    kind = models.CharField(max_length=10, choices=KINDS)
    code = models.CharField(max_length=40)  # NREGA code for gp/block (our key), LGD or census code for villages, watershed code
    name = models.CharField(max_length=200, blank=True)
    parent_code = models.CharField(max_length=40, blank=True, db_index=True)
    source = models.CharField(max_length=60, blank=True)
    geometry = models.JSONField()  # GeoJSON geometry (Polygon or MultiPolygon), coordinates [lng, lat]
    south = models.FloatField()
    west = models.FloatField()
    north = models.FloatField()
    east = models.FloatField()
    props = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "code"], name="one_boundary_per_code")]
        indexes = [models.Index(fields=["kind", "south", "north", "west", "east"])]
