"""seed_demo_flow: demo Panchayats at every stage, made through the API, with sample NRIS IDs only."""
import os
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from integrations.models import NrisWork
from workflow.management.commands.seed_demo_flow import STAGE
from workflow.models import LocalAsset, Plan, Resolution, Review


class DemoFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0, stdout=StringIO())

    def test_every_stage_and_no_real_nris_ids(self):
        out = StringIO()
        # in a test the NRIS requests wait for the commit, so they run here, still in sample mode and in this thread
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_NRIS": "sample", "VGPP_SYNC_INLINE": "1"}), \
                self.captureOnCommitCallbacks(execute=True):
            call_command("seed_demo_flow", stdout=out)
        text = out.getvalue()
        status = {gp: Resolution.objects.filter(unit_code=gp, deleted_at__isnull=True).values_list("status", flat=True).first()
                  for gp in STAGE}
        self.assertEqual(status["3310014026"], None)  # works chosen, nothing plotted
        self.assertFalse(any(w.get("lat") or w.get("line") or w.get("area") for w in Plan.objects.get(unit_code="3310014026").works))
        self.assertEqual(status["3310014013"], "Pending")
        for gp in ("3310014045", "3310014062", "3310014002", "3310014039"):
            self.assertEqual(status[gp], "Submitted")
        finals = {r.resolution.unit_code + r.level: r.final for r in Review.objects.all()}
        self.assertEqual(finals["3310014062block"], "Partly accepted (part returned)")
        self.assertEqual(finals["3310014002block"], "Forwarded to District")
        self.assertTrue(finals["3310014039district"].startswith("Approved"), finals)
        self.assertEqual(LocalAsset.objects.filter(gp_code="3310014045").count(), 4)
        ids = list(NrisWork.objects.values_list("temp_id", "approved_id"))
        self.assertTrue(ids)
        self.assertTrue(all(t.startswith("T-SAMPLE") for t, _ in ids), ids)
        self.assertTrue(all(not a or a.startswith("NRIS-SAMPLE") for _, a in ids))
        self.assertFalse(Plan.objects.filter(unit_code="3310014060").exists())  # Sureli untouched
        # run again: nothing changes; --replace starts them again
        call_command("seed_demo_flow", stdout=out)
        self.assertIn("skipped", out.getvalue())
        call_command("seed_demo_flow", replace=True, stdout=StringIO())
        self.assertEqual(Resolution.objects.filter(unit_code="3310014045", deleted_at__isnull=True).count(), 1)
        self.assertIn("Login plannerdemomse_3310014045", text)

    def test_sample_ids_never_go_to_live_nris(self):
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_NRIS": "sample", "VGPP_SYNC_INLINE": "1"}), \
                self.captureOnCommitCallbacks(execute=True):
            call_command("seed_demo_flow", stdout=StringIO())
        from integrations import clients, sync
        row = NrisWork.objects.filter(unit_code="3310014002").first()  # waiting for the District: sample temporary ID
        row.want_approved = True
        row.save()
        live = mock.patch.object(clients, "_nris_call", side_effect=AssertionError("live NRIS called"))
        with mock.patch.dict(os.environ, {"VGPP_API_MODE_NRIS": "live"}), live:
            sync.nris_work_ids(f"res:{row.resolution_id}")
        row.refresh_from_db()
        self.assertTrue(row.approved_id.startswith("NRIS-SAMPLE"), row.error)
        self.assertEqual(row.mode, "sample")
