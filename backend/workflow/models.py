from django.conf import settings
from django.db import models


class Profile(models.Model):
    """Role and assigned area of a user. The breadcrumb is truncated to the assignment level."""
    ROLES = [("gp", "Panchayat Planner"), ("block", "Block Approver"), ("district", "District Authority"), ("mord", "MoRD"),
             ("state", "State Admin"), ("ministry", "Ministry Official"), ("sysadmin", "System Admin")]
    # area each role is tied to (GIZ process flow 8.4-8.6): State Admin sees one state, Ministry and MoRD all states,
    # System Admin manages logins and sees no plans
    AREA = {"gp": "gp", "block": "block", "district": "district", "state": "state", "mord": None, "ministry": None, "sysadmin": None}
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=10, choices=ROLES)
    display_name = models.CharField(max_length=120)
    state_code = models.CharField(max_length=10, blank=True)
    district_code = models.CharField(max_length=10, blank=True)
    block_code = models.CharField(max_length=10, blank=True)
    gp_code = models.CharField(max_length=12, blank=True)


class Plan(models.Model):
    """Perspective plan works and the Annual Action Plan of one planning unit for one financial year.

    level "gp": a Gram Panchayat's own plan (unit_code = Panchayat code).
    level "block": the block's own works (unit_code = block code); each work records the Panchayat it lies in.
    There is only one plan per unit per financial year.
    """
    LEVELS = [("gp", "Gram Panchayat"), ("block", "Block")]
    level = models.CharField(max_length=10, choices=LEVELS)
    unit_code = models.CharField(max_length=12)
    fy = models.CharField(max_length=7)  # e.g. 2027-28
    works = models.JSONField(default=list)
    annual_order = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["level", "unit_code", "fy"], name="one_plan_per_unit_fy")]


class Resolution(models.Model):
    DRAFT, APPROVED, PENDING, READY, SUBMITTED = "Draft", "Approved", "Pending", "Ready", "Submitted"
    STATUSES = [(s, s) for s in (DRAFT, APPROVED, PENDING, READY, SUBMITTED)]

    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="resolutions")
    level = models.CharField(max_length=10)
    unit_code = models.CharField(max_length=12)
    fy = models.CharField(max_length=7)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    # Approval (frozen snapshot). code = SHA-256 of the six values in spec section 8.1.
    approved_at = models.DateTimeField(null=True)
    approved_ts = models.CharField(max_length=32, blank=True)  # exact UTC string used in the hash
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    code = models.CharField(max_length=64, null=True, unique=True)
    snapshot = models.JSONField(null=True)
    page_count = models.PositiveIntegerField(null=True)
    qr_payloads = models.JSONField(null=True)

    # Accepted signed, scanned document
    doc_path = models.CharField(max_length=255, blank=True)
    doc_name = models.CharField(max_length=255, blank=True)
    doc_size = models.PositiveIntegerField(null=True)
    doc_pages = models.PositiveIntegerField(null=True)
    doc_sha256 = models.CharField(max_length=64, blank=True)
    doc_uploaded_at = models.DateTimeField(null=True)

    submitted_at = models.DateTimeField(null=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    # Corrections of returned annual works after submission (Phase 3): {"A2": {local, qty, qty_n, geom, rev, ...}}.
    # The frozen snapshot and the signed PDF are never changed; screens show the snapshot with these corrections.
    corrections = models.JSONField(default=dict, blank=True)

    # Deleted resolutions are kept (soft delete) so their Res ID and code are never reused.
    deleted_at = models.DateTimeField(null=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    @property
    def res_id(self):
        return f"RS{self.pk:03d}"


class ResolutionEvent(models.Model):
    """Audit trail of every action on a resolution."""
    resolution = models.ForeignKey(Resolution, on_delete=models.CASCADE, related_name="events")
    action = models.CharField(max_length=40)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    at = models.DateTimeField(auto_now_add=True)
    detail = models.JSONField(default=dict)


class Review(models.Model):
    """Block or District review of a submitted Gram Sabha resolution: one decision per annual work
    (accept, or return with a reason), saved as a draft until the reviewer finishes the review."""
    LEVELS = [("block", "Block"), ("district", "District")]
    resolution = models.ForeignKey(Resolution, on_delete=models.CASCADE, related_name="reviews")
    level = models.CharField(max_length=10, choices=LEVELS)
    decisions = models.JSONField(default=dict)  # {"A1": {"dec": "acc"|"ret", "why": "..."}}
    final = models.CharField(max_length=60, blank=True)
    finished_at = models.DateTimeField(null=True)
    finished_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["resolution", "level"], name="one_review_per_level")]


class LocalAsset(models.Model):
    """An existing asset the Panchayat adds by hand in Step 1 (built under a scheme whose assets the
    portal does not receive from an API, e.g. PMGSY or a state scheme)."""
    gp_code = models.CharField(max_length=12, db_index=True)
    cid = models.IntegerField(null=True)  # permissible work it matches (catalogue id)
    work = models.CharField(max_length=400)
    local_name = models.CharField(max_length=255)
    scheme = models.CharField(max_length=80)
    functional = models.BooleanField(default=True)
    lat = models.FloatField()
    lng = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")


class WorkRevision(models.Model):
    """History of a returned work corrected by its planner (Phase 3): what changed, by whom, when."""
    resolution = models.ForeignKey(Resolution, on_delete=models.CASCADE, related_name="revisions")
    no = models.CharField(max_length=8)  # annexure row, e.g. "A2"
    rev = models.PositiveIntegerField()
    returned_by = models.CharField(max_length=10)  # block or district
    reason = models.TextField(blank=True)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    at = models.DateTimeField(auto_now_add=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    sent_at = models.DateTimeField(null=True)


class Notification(models.Model):
    """In-app notice for one user (Phase 3). Read when the user opens it or marks all as read."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vgpp_notifications")
    kind = models.CharField(max_length=30)
    title = models.CharField(max_length=200)
    message = models.CharField(max_length=500, blank=True)
    link = models.CharField(max_length=200, blank=True)
    resolution = models.ForeignKey(Resolution, null=True, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    read_at = models.DateTimeField(null=True)


class AdminAudit(models.Model):
    """Every change a System Admin makes to logins, and every sign-in (GIZ process flow 8.6). Never edited or deleted by the portal."""
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor = models.CharField(max_length=150, blank=True)  # username of whoever did it (kept if that login is removed later)
    action = models.CharField(max_length=30)  # user_created, user_updated, password_reset, login, login_failed
    target = models.CharField(max_length=150, blank=True)  # the login that was changed
    detail = models.JSONField(default=dict)  # what changed (never a password)
    ip = models.CharField(max_length=45, blank=True)

    class Meta:
        ordering = ["-at", "-id"]
