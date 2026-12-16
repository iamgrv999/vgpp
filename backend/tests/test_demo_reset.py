from django.core.management import call_command
from django.test import TestCase

from tests.test_phase3 import Phase3Tests
from workflow.models import Plan, Resolution


class DemoResetTests(TestCase):
    setUp, call, put_plan, approved = Phase3Tests.setUp, Phase3Tests.call, Phase3Tests.put_plan, Phase3Tests.approved
    submitted, login_as = Phase3Tests.submitted, Phase3Tests.login_as
    setUpTestData = Phase3Tests.setUpTestData

    def test_reset_keeps_plan_and_unlocks(self):
        self.submitted()
        call_command("demo_reset_gp", "3310014060", verbosity=0)
        self.assertFalse(Resolution.objects.filter(unit_code="3310014060", deleted_at__isnull=True).exists())
        self.assertTrue(Plan.objects.get(level="gp", unit_code="3310014060").works)
        self.login_as("sureli_planner")
        st = self.call("get", "/plans/gp/3310014060/2027-28").json()
        self.assertFalse((st.get("lock") or {}).get("locked"))

    def test_demo_view_logins(self):
        from django.contrib.auth import get_user_model
        from workflow import masters
        if masters.place("state", "33"):  # only when the state is in the masters
            self.assertEqual(get_user_model().objects.get(username="statedemomse_33").profile.role, "state")
        self.assertEqual(get_user_model().objects.get(username="ministrydemomse").profile.role, "ministry")
