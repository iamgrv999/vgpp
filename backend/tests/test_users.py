import csv
import os
import tempfile

from django.contrib.auth import authenticate, get_user_model
from django.core.management import call_command
from django.test import TestCase

from workflow.management.commands.create_users import slug
from workflow.models import Profile

HEAD = ("STATE_CODE|STATE_NAME|DISTRICT_CODE|DISTRICT_NAME|BLOCK_CODE|BLOCK_NAME|PANCHAYAT_CODE|PANCHAYAT_NAME|VILLAGE_CODE|VILLAGE_NAME|"
        "LGD_ST_Code|LGD_ST_Name|LGD_Dist_Code|LGD_Dist_Name|LGD_Block_Code|LGD_Block_Name|LGD_Panch_Code|LGD_Panch_Name|LGD_Village_Code|LGD_Village_Name")
ROWS = [  # two Panchayats named Sureli in different blocks; a block named like its district
    "33|CHHATTISGARH|3310|KANKER|3310014|Kanker|3310014060|SURELI|1|v|22|CG|381|Kanker|3662|Kanker|1001|Sureli|1|v",
    "33|CHHATTISGARH|3310|KANKER|3310014|Kanker|3310014060|SURELI|2|v2|22|CG|381|Kanker|3662|Kanker|1001|Sureli|2|v2",
    "33|CHHATTISGARH|3310|KANKER|3310015|Charama|3310015001|Sureli|3|v|22|CG|381|Kanker|3663|Charama|1002|Sureli|3|v",
    "33|CHHATTISGARH|3311|NARAYANPUR|3311001|Orchha|3311001001|Gram A-1|4|v|22|CG|382|Nar|3700|Orchha|1003|A|4|v",
    "11|GUJARAT|1114|PANCH MAHALS|1114002|KALOL|1114002052|Sureli|5|v|24|GJ|454|PM|4189|KALOL|162538|SURELI|5|v",
]


class CreateUsersTest(TestCase):
    def test_logins_and_csv(self):
        d = tempfile.mkdtemp()
        src, out = os.path.join(d, "m.csv"), os.path.join(d, "users.csv")
        with open(src, "w", encoding="utf-8") as f:
            f.write("\n".join([HEAD] + ROWS) + "\n")
        call_command("create_users", src, "--out", out, "--password", "Test-pass-1")
        rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
        names = [r["username"] for r in rows]
        self.assertEqual(len(rows), 2 + 3 + 3)  # Chhattisgarh only: 2 districts, 3 blocks, 3 Panchayats
        self.assertEqual(len(set(names)), len(names))
        self.assertIn("district_kanker", names)
        self.assertIn("block_kanker", names)
        self.assertIn("grampanchayat_sureli_kanker", names)
        self.assertIn("grampanchayat_sureli_charama", names)
        self.assertIn("grampanchayat_gram_a_1", names)
        p = Profile.objects.get(user__username="grampanchayat_sureli_kanker")
        self.assertEqual((p.role, p.gp_code, p.block_code, p.district_code), ("gp", "3310014060", "3310014", "3310"))
        self.assertEqual(Profile.objects.get(user__username="block_kanker").gp_code, "")
        self.assertIsNotNone(authenticate(username="district_kanker", password="Test-pass-1"))
        r = next(r for r in rows if r["username"] == "grampanchayat_sureli_charama")
        self.assertEqual((r["lgd_gp_code"], r["nrega_gp_code"], r["password"]), ("1002", "3310015001", "Test-pass-1"))
        call_command("create_users", src, "--out", out, "--password", "Other-pass-2")  # again: updates, no duplicates
        self.assertEqual(get_user_model().objects.filter(username__startswith="grampanchayat_").count(), 3)
        self.assertIsNotNone(authenticate(username="block_charama", password="Other-pass-2"))
        self.assertEqual(slug(" Gram  A-1 "), "gram_a_1")
