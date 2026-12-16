"""End-to-end tests of the approval workflow API.  Run: python manage.py test tests"""
import hashlib
import io
import json

import segno
from django.core.management import call_command
from django.test import Client, TestCase
from PIL import Image, ImageDraw, ImageFilter

from workflow import documents
from workflow.models import Resolution

API = "/vbgramg/vgpp/api"
FY = "2027-28"
GP = "3310014060"
WORKS = [
    {"id": "R101", "cid": 41, "name": "Construction of Main Canal for Community", "cat": "Category 1 - Water", "unit": "Meters", "local": "Sureli canal", "qty": 150, "line": [[20.2551, 81.2987], [20.2538, 81.3009], [20.2527, 81.3031]]},
    {"id": "R102", "cid": 1, "name": "Construction of Cyclone Shelter for Community", "cat": "Category 4 - Disaster", "unit": "No.", "local": "Koliyari shelter", "qty": 1, "lat": 20.2462, "lng": 81.3106},
    {"id": "R103", "cid": 2, "name": "Construction of Farm Pond for Individual", "cat": "Category 1 - Water", "unit": "No.", "local": "Mandavi pond", "qty": 1, "lat": 20.2566, "lng": 81.2989},
]


def page_image(payload, dpi=200, scan=False):
    w, h = int(8.27 * dpi), int(11.69 * dpi)
    img = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(img)
    d.text((int(0.6 * dpi), int(1.2 * dpi)), "GRAM SABHA RESOLUTION (test page)", fill=0)
    if payload:
        buf = io.BytesIO()
        segno.make(payload, error="m").save(buf, kind="png", scale=8, border=2)
        qr = Image.open(buf).convert("L")
        side = int(24 / 25.4 * dpi)  # printed at 24 mm
        qr = qr.resize((side, side), Image.NEAREST)
        img.paste(qr, (w - side - int(12 / 25.4 * dpi), int(12 / 25.4 * dpi)))
    if scan:  # slightly rotated, blurred, JPEG-compressed: like a phone or office scan
        img = img.rotate(1.2, fillcolor=255, expand=False).filter(ImageFilter.GaussianBlur(0.6))
        b = io.BytesIO(); img.save(b, "JPEG", quality=55); img = Image.open(io.BytesIO(b.getvalue()))
    return img.convert("RGB")


def make_pdf(payloads, **kw):
    pages = [page_image(p, **kw) for p in payloads]
    out = io.BytesIO()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=kw.get("dpi", 200))
    out.seek(0)
    out.name = "signed.pdf"
    return out


class ApprovalFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def setUp(self):
        self.c = Client(enforce_csrf_checks=True)
        r = self.c.post(f"{API}/auth/login", json.dumps({"username": "sureli_planner", "password": "demo-password"}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.csrf = r.json()["csrf"]

    def call(self, method, path, data=None, **kw):
        fn = getattr(self.c, method)
        if data is not None and not kw.get("files"):
            return fn(API + path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=self.csrf)
        if kw.get("files"):
            return fn(API + path, kw["files"], HTTP_X_CSRFTOKEN=self.csrf)
        return fn(API + path, HTTP_X_CSRFTOKEN=self.csrf)

    def put_plan(self, annual=("R101", "R102")):
        return self.call("put", f"/plans/gp/{GP}/{FY}", {"works": WORKS, "annual_order": list(annual)})

    def approved(self):
        self.assertEqual(self.put_plan().status_code, 200)
        rid = self.call("post", "/resolutions/open", {"level": "gp", "unit": GP, "fy": FY}).json()["resolution"]["id"]
        r = self.call("post", f"/resolutions/{rid}/approve")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_csrf_required(self):
        r = self.c.put(f"{API}/plans/gp/{GP}/{FY}", json.dumps({"works": [], "annual_order": []}), content_type="application/json")
        self.assertEqual(r.status_code, 403)

    def test_scope_enforced(self):
        self.assertEqual(self.call("get", "/plans/gp/3310014001/2027-28").status_code, 403)
        self.assertEqual(self.call("put", "/plans/block/3310014/2027-28", {"works": [], "annual_order": []}).status_code, 403)

    def test_draft_refresh_no_duplicate(self):
        self.put_plan()
        a = self.call("post", "/resolutions/open", {"level": "gp", "unit": GP, "fy": FY}).json()
        self.put_plan(annual=("R101", "R102", "R103"))
        b = self.call("post", "/resolutions/open", {"level": "gp", "unit": GP, "fy": FY}).json()
        self.assertTrue(a["created"]); self.assertFalse(b["created"])
        self.assertEqual(a["resolution"]["res_id"], b["resolution"]["res_id"])
        d = self.call("get", f"/resolutions/{b['resolution']['id']}").json()
        self.assertEqual(d["document"]["work_count"], 3)  # reflects the current Annual Action Plan
        self.assertEqual(d["qr"], [])  # no QR before approval
        lst = self.call("get", "/resolutions").json()
        self.assertEqual(lst["counts"]["All"], 1); self.assertEqual(lst["counts"]["Draft"], 1)

    def test_hash_matches_spec(self):
        d = self.approved()
        res = Resolution.objects.get(pk=d["id"])
        raw = json.dumps(["33", "3310", "3310014", GP, res.approved_ts, 2], separators=(",", ":"), ensure_ascii=False).encode()
        self.assertEqual(res.code, hashlib.sha256(raw).hexdigest())
        self.assertRegex(res.approved_ts, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$")
        self.assertEqual(len(d["qr"]), res.page_count)
        self.assertEqual(json.loads(res.qr_payloads[0]), {"v": 1, "rc": res.code, "p": 1, "n": res.page_count})
        self.assertEqual(list(json.loads(res.qr_payloads[0]).keys()), ["v", "rc", "p", "n"])
        # duplicate protection
        again = self.call("post", f"/resolutions/{d['id']}/approve").json()
        self.assertTrue(again["already"]); self.assertEqual(again["code"], res.code)

    def test_lock_after_approval(self):
        self.approved()
        r = self.put_plan(annual=("R101",))
        self.assertEqual(r.status_code, 409)
        self.assertIn("locked", r.json()["detail"])

    def test_full_lifecycle_and_rejections(self):
        d = self.approved()
        rid, n = d["id"], d["page_count"]
        res = Resolution.objects.get(pk=rid)
        payloads = res.qr_payloads
        # upload before the print dialogue closed
        self.assertEqual(self.call("post", f"/resolutions/{rid}/document", files={"file": make_pdf(payloads)}).status_code, 409)
        self.assertEqual(self.call("post", f"/resolutions/{rid}/print-closed").json()["status"], "Pending")

        def up(f):
            return self.call("post", f"/resolutions/{rid}/document", files={"file": f})

        not_pdf = io.BytesIO(b"hello, not a pdf"); not_pdf.name = "x.pdf"
        self.assertEqual(up(not_pdf).json()["detail"], "Only PDF files are accepted.")
        broken = io.BytesIO(b"%PDF-1.4 broken"); broken.name = "b.pdf"
        self.assertIn("could not be read", up(broken).json()["detail"])
        self.assertIn("QR code could not be read", up(make_pdf([None] * n)).json()["detail"])
        other = documents.qr_payload("0" * 64, 1, n)
        self.assertIn("does not match", up(make_pdf([other] + payloads[1:])).json()["detail"])
        if n > 1:
            self.assertIn("missing or duplicate", up(make_pdf(payloads[:-1])).json()["detail"])
            self.assertIn("out of order", up(make_pdf(list(reversed(payloads)))).json()["detail"])
        self.assertIn("missing or duplicate", up(make_pdf(payloads + [payloads[0]])).json()["detail"])
        self.assertEqual(Resolution.objects.get(pk=rid).status, "Pending")

        r = up(make_pdf(payloads, dpi=150, scan=True))  # degraded scan still verifies
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "Ready")
        self.assertEqual(r.json()["doc"]["pages"], n)
        # failed replacement keeps the accepted document and Ready
        self.assertEqual(up(make_pdf([None] * n)).status_code, 422)
        self.assertEqual(Resolution.objects.get(pk=rid).status, "Ready")
        # re-upload of a different resolution's signed copy (wrong QR code) is refused; the accepted copy stays
        r = up(make_pdf([other] + payloads[1:]))
        self.assertEqual(r.status_code, 422)
        self.assertIn("does not match", r.json()["detail"])
        self.assertEqual(Resolution.objects.get(pk=rid).status, "Ready")
        # remove -> Pending, upload again -> Ready
        self.assertEqual(self.call("delete", f"/resolutions/{rid}/document").json()["status"], "Pending")
        self.assertEqual(up(make_pdf(payloads)).json()["status"], "Ready")
        self.assertEqual(self.call("get", f"/resolutions/{rid}/document").status_code, 200)
        # submit and final lock
        self.assertEqual(self.call("post", f"/resolutions/{rid}/submit").json()["status"], "Submitted")
        self.assertTrue(self.call("post", f"/resolutions/{rid}/submit").json()["already"])
        self.assertEqual(self.call("delete", f"/resolutions/{rid}").status_code, 409)
        self.assertEqual(self.call("delete", f"/resolutions/{rid}/document").status_code, 409)
        self.assertEqual(up(make_pdf(payloads)).status_code, 409)
        self.assertEqual(self.put_plan().status_code, 409)
        self.assertEqual(self.call("get", "/resolutions").json()["counts"]["Submitted"], 1)

    def test_delete_and_recreate(self):
        d = self.approved()
        old = Resolution.objects.get(pk=d["id"])
        self.call("post", f"/resolutions/{d['id']}/print-closed")
        self.assertEqual(self.call("delete", f"/resolutions/{d['id']}").status_code, 200)
        self.assertEqual(self.put_plan(annual=("R101",)).status_code, 200)  # unlocked again
        new = self.call("post", "/resolutions/open", {"level": "gp", "unit": GP, "fy": FY}).json()["resolution"]
        self.assertNotEqual(new["res_id"], old.res_id)
        a = self.call("post", f"/resolutions/{new['id']}/approve").json()
        self.assertNotEqual(a["code"], old.code)
        self.call("post", f"/resolutions/{new['id']}/print-closed")
        # documents carrying the previous code are rejected for the recreated resolution
        r = self.call("post", f"/resolutions/{new['id']}/document", files={"file": make_pdf(old.qr_payloads)})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.call("get", "/resolutions").json()["counts"]["All"], 1)

    def test_block_select_and_block_plan(self):
        b = Client(enforce_csrf_checks=True)
        csrf = b.post(f"{API}/auth/login", json.dumps({"username": "kanker_block", "password": "demo-password"}), content_type="application/json").json()["csrf"]
        h = {"HTTP_X_CSRFTOKEN": csrf}
        self.assertEqual(b.post(f"{API}/block/select-panchayat", json.dumps({"gp_code": "9999999999"}), content_type="application/json", **h).status_code, 403)
        self.assertEqual(b.post(f"{API}/block/select-panchayat", json.dumps({"gp_code": GP}), content_type="application/json", **h).status_code, 200)
        self.assertEqual(b.get(f"{API}/plans/gp/{GP}/{FY}").status_code, 200)  # may read Panchayat plans of the block
        self.assertEqual(b.put(f"{API}/plans/gp/{GP}/{FY}", json.dumps({"works": [], "annual_order": []}), content_type="application/json", **h).status_code, 403)
        bw = [dict(WORKS[0], id="B1", gp=GP)]
        self.assertEqual(b.put(f"{API}/plans/block/3310014060/{FY}", json.dumps({"works": bw, "annual_order": ["B1"]}), content_type="application/json", **h).status_code, 200)
        rid = b.post(f"{API}/resolutions/open", json.dumps({"level": "block", "unit": "3310014060", "fy": FY}), content_type="application/json", **h).json()["resolution"]["id"]
        gp_doc = self.approved()["document"]  # the Panchayat's Gram Sabha resolution, aggregated into A2/B2
        a = b.post(f"{API}/resolutions/{rid}/approve", **h).json()
        doc = a["document"]
        self.assertEqual(doc["title"], "BLOCK PANCHAYAT RESOLUTION")
        self.assertEqual(len(doc["annex_a"]), 1)  # Annexure-A1: the Block's own works
        self.assertEqual([r["work"] for r in doc["annex_a2"]], [r["work"] for r in gp_doc["annex_a"]])
        self.assertEqual(len(doc["annex_b2"]), len(gp_doc["annex_b"]))
        self.assertTrue(doc["annex_titles"]["B2"].startswith("Annexure-B2:"))
        keys = [s["annex"] for p in doc["pages"] for s in p["sections"] if s["kind"] == "annex"]
        self.assertEqual(sorted(set(keys)), ["A", "A2", "B", "B2"])
        self.assertEqual(doc["summary"][-1]["annual"], 1 + len(gp_doc["annex_a"]))
        res = Resolution.objects.get(pk=rid)
        raw = json.dumps(["33", "3310", "3310014", "3310014060", res.approved_ts, 1], separators=(",", ":")).encode()
        self.assertEqual(res.code, hashlib.sha256(raw).hexdigest())
        # one Block resolution per Panchayat: the Block list shows them all, another Panchayat has its own plan
        self.assertEqual([r["unit_code"] for r in b.get(f"{API}/resolutions?level=block").json()["items"]], ["3310014060"])
        other = b.get(f"{API}/plans/block/3310014059/{FY}")
        self.assertEqual((other.status_code, other.json()["works"]), (200, []))
        self.assertEqual(b.put(f"{API}/plans/block/3310014059/{FY}", json.dumps({"works": bw, "annual_order": []}), content_type="application/json", **h).status_code, 400)

    def test_pagination_long_annexure(self):
        many = [dict(WORKS[0], id=f"W{i}", local=f"Work number {i} with a reasonably long local name to wrap") for i in range(40)]
        self.assertEqual(self.call("put", f"/plans/gp/{GP}/{FY}", {"works": many, "annual_order": [w["id"] for w in many[:25]]}).status_code, 200)
        rid = self.call("post", "/resolutions/open", {"level": "gp", "unit": GP, "fy": FY}).json()["resolution"]["id"]
        doc = self.call("get", f"/resolutions/{rid}").json()["document"]
        seen = {"A": [], "B": []}
        for p in doc["pages"][1:]:
            for s in p["sections"]:
                seen[s["annex"]] += list(range(s["start"], s["end"]))
        self.assertEqual(seen["A"], list(range(25))); self.assertEqual(seen["B"], list(range(15)))

    def test_snapshot_keeps_work_geometry_for_maps(self):
        """The approved snapshot carries each work's plotted shape, for the Map tab and the A0 map sheet."""
        res = self.approved()
        rid = res.get("id") or res.get("resolution", {}).get("id")
        doc = self.call("get", f"/resolutions/{rid}").json()["document"]
        geoms = {r["local"]: r["geom"] for r in doc["annex_a"] + doc["annex_b"]}
        self.assertEqual(geoms["Sureli canal"]["type"], "line")
        self.assertEqual(geoms["Sureli canal"]["coords"][0], [20.2551, 81.2987])
        self.assertEqual(geoms["Koliyari shelter"], {"type": "point", "coords": [20.2462, 81.3106]})

    def submitted(self):
        d = self.approved()
        rid = d["id"]
        payloads = Resolution.objects.get(pk=rid).qr_payloads
        self.call("post", f"/resolutions/{rid}/print-closed")
        self.assertEqual(self.call("post", f"/resolutions/{rid}/document", files={"file": make_pdf(payloads)}).json()["status"], "Ready")
        self.assertEqual(self.call("post", f"/resolutions/{rid}/submit").json()["status"], "Submitted")
        return rid

    def login_as(self, user):
        self.c = Client(enforce_csrf_checks=True)
        r = self.c.post(f"{API}/auth/login", json.dumps({"username": user, "password": "demo-password"}), content_type="application/json")
        self.csrf = r.json()["csrf"]

    def test_block_and_district_review_saved_on_server(self):
        # nothing to review before the Panchayat submits
        self.login_as("kanker_block")
        self.assertFalse(self.call("get", f"/reviews/block/{GP}/{FY}").json()["ready"])
        self.login_as("sureli_planner")
        self.submitted()
        # a GP planner cannot review
        self.assertEqual(self.call("get", f"/reviews/block/{GP}/{FY}").status_code, 403)
        # district cannot start before the block finishes
        self.login_as("kanker_district")
        self.assertFalse(self.call("get", f"/reviews/district/{GP}/{FY}").json()["ready"])
        self.login_as("kanker_block")
        r = self.call("get", f"/reviews/block/{GP}/{FY}").json()
        self.assertTrue(r["ready"]); self.assertEqual([w["no"] for w in r["works"]], ["A1", "A2"])
        saved = self.call("put", f"/reviews/block/{GP}/{FY}", {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "ret", "why": ""}, "Z9": {"dec": "acc"}}}).json()["decisions"]
        self.assertEqual({k: (v["dec"], v["why"]) for k, v in saved.items()}, {"A1": ("acc", ""), "A2": ("ret", "")})
        self.assertIn("reason", self.call("post", f"/reviews/block/{GP}/{FY}/finish").json()["detail"])
        self.call("put", f"/reviews/block/{GP}/{FY}", {"decisions": {"A1": {"dec": "acc"}, "A2": {"dec": "ret", "why": "Overlaps an existing shelter"}}})
        f = self.call("post", f"/reviews/block/{GP}/{FY}/finish").json()
        self.assertEqual(f["final"], "Partly accepted (part returned)")
        self.assertEqual(self.call("put", f"/reviews/block/{GP}/{FY}", {"decisions": {}}).status_code, 409)
        # district sees only the accepted work
        self.login_as("kanker_district")
        r = self.call("get", f"/reviews/district/{GP}/{FY}").json()
        self.assertTrue(r["ready"]); self.assertEqual([w["no"] for w in r["works"]], ["A1"])
        self.call("put", f"/reviews/district/{GP}/{FY}", {"decisions": {"A1": {"dec": "acc"}}})
        self.assertEqual(self.call("post", f"/reviews/district/{GP}/{FY}/finish").json()["final"], "Approved by District")
