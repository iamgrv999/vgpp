"""NREGA Permissible Works API: SHA-512 headers, reply parsing, sync into PermissibleWork and the state values."""
import hashlib
import os
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from integrations import clients, sync
from integrations.models import LocationCode, PermissibleWork, SyncRun

PILOT = [("state", "27", "Rajasthan"), ("district", "2726", "Udaipur"), ("block", "2726009", "Sarada"),
         ("gp", "2726009034", "Palasarada"), ("gp", "2726009069", "Khori Mahuri"), ("state", "33", "Chhattisgarh"),
         ("district", "3310", "Kanker"), ("block", "3310014", "Kanker"), ("gp", "3310014060", "Sureli")]


class WorksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for level, code, name in PILOT:  # the pilot places (the full list of India is not loaded in tests)
            LocationCode.objects.get_or_create(level=level, nrega_code=code, defaults={"name": name})
        call_command("seed_demo", verbosity=0)

    def test_headers_are_sha512(self):
        cfg = dict(clients.config(), works_username="GRAMG", works_password="secret")
        h = clients.works_headers(cfg)
        self.assertEqual(h["username"], hashlib.sha512(b"GRAMG").hexdigest())
        self.assertEqual(h["password"], hashlib.sha512(b"secret").hexdigest())
        already = hashlib.sha512(b"x").hexdigest().upper()  # a value already hashed is sent as it is
        self.assertEqual(clients.sha512(already), already.lower())

    def test_missing_login_is_an_error(self):
        with self.assertRaises(clients.ApiError):
            clients.works_headers(dict(clients.config(), works_username="", works_password=""))

    def test_error_codes(self):
        with self.assertRaisesRegex(clients.ApiError, "username or password is wrong"):
            clients.parse_works({"value": [], "status": "false", "statusCode": "ERR007"})
        with self.assertRaisesRegex(clients.ApiError, "Some error"):
            clients.parse_works({"Data": [], "status": "False", "message": "Some error Occurred"})

    def test_sync_sample_and_state_values(self):
        with mock.patch.dict(os.environ, {"VGPP_API_MODE": "sample"}):
            run = sync.sync_works("33")
        self.assertTrue(run.ok, run.message)
        w = PermissibleWork.objects.get(state_code="33")
        self.assertEqual(w.catalogue_id, 504)  # matched by name to the 375-work catalogue
        vals = sync.state_catalogue("33")[504]
        self.assertEqual((vals["max"], vals["limit"], vals["shape"]), (375.0, 7.5, "Line"))
        self.assertEqual(sync.state_catalogue("27"), {})

    def test_no_login_does_not_load_sample(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("VGPP_API_MODE", "VGPP_WORKS_"))}
        with mock.patch.dict(os.environ, env, clear=True):
            run = sync.sync_works("33")
        self.assertFalse(run.ok)
        self.assertIn("VGPP_WORKS_USERNAME", run.message)
        self.assertFalse(PermissibleWork.objects.exists())

    def test_failed_refresh_keeps_saved_rows(self):
        with mock.patch.dict(os.environ, {"VGPP_API_MODE": "sample"}):
            sync.sync_works("33")
        with mock.patch.dict(os.environ, {"VGPP_API_MODE": "live", "VGPP_WORKS_USERNAME": "u", "VGPP_WORKS_PASSWORD": "p"}), \
                mock.patch.object(clients, "_post_json", side_effect=clients.ApiError("HTTP 500 from host: Some error Occurred")):
            run = sync.sync_works("33")
        self.assertFalse(run.ok)
        self.assertIn("API's side", run.message)
        self.assertEqual(PermissibleWork.objects.filter(state_code="33").count(), 1)

    def test_api_route(self):
        with mock.patch.dict(os.environ, {"VGPP_API_MODE": "sample"}):
            sync.sync_works("33")
        self.client.force_login(get_user_model().objects.get(username="plannerdemomse_3310014060"))
        r = self.client.get("/vbgramg/vgpp/api/data/works/33")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["works"]["504"]["limit"], 7.5)
        self.assertEqual(self.client.get("/vbgramg/vgpp/api/data/works/3x").status_code, 404)

    def test_pilot_block_and_district_logins(self):
        U = get_user_model()
        for name, role, block in (("blockdemomse_2726009", "block", "2726009"), ("districtdemomse_2726", "district", ""),
                                  ("blockdemomse_3310014", "block", "3310014"), ("districtdemomse_3310", "district", "")):
            u = U.objects.get(username=name)
            self.assertTrue(u.check_password(os.environ.get("DEMO_PASSWORD", "change-me")))
            self.assertEqual((u.profile.role, u.profile.block_code), (role, block))
        self.assertEqual(SyncRun.objects.filter(source="works").count(), 0)
