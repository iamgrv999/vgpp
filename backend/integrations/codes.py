"""NREGA <-> LGD codes.

The MVP uses NREGA codes everywhere. eGramSwaraj and Jal Shakti need LGD codes; they are looked up in
the LocationCode table. Chhattisgarh's LGD state code (22) is known; district, block and Panchayat LGD
codes come from the MoRD master file VBGRAMG_MASTER_DATA_*.csv (load_location_codes command).
"""
from workflow import masters

from .models import LocationCode

KNOWN_LGD = {("state", "33"): "22", ("state", "27"): "8"}  # Chhattisgarh, Rajasthan


def seed():
    """Make sure every place the MVP knows has a row (LGD code left empty until the mapping is loaded)."""
    rows = [("state", masters.STATE["code"], masters.STATE["name"]),
            ("district", masters.DISTRICT["code"], masters.DISTRICT["name"]),
            ("block", masters.BLOCK["code"], masters.BLOCK["name"])]
    import json
    from django.conf import settings
    kanker = json.loads((settings.DATA_DIR / "kanker.json").read_text(encoding="utf-8"))
    rows += [("gp", c, en) for c, en, _hi in kanker["panchayats"]]
    rows += [("state", "27", "RAJASTHAN")]
    have = set(LocationCode.objects.values_list("level", "nrega_code"))
    LocationCode.objects.bulk_create([LocationCode(level=l, nrega_code=c, name=n, lgd_code=KNOWN_LGD.get((l, c), ""))
                                      for l, c, n in rows if (l, c) not in have])


def nrega_chain(gp_code):
    """NREGA codes of a GP and the places above it (codes nest: 33 > 3310 > 3310014 > 3310014060)."""
    return {"state": gp_code[:2], "district": gp_code[:4], "block": gp_code[:7], "gp": gp_code}


def lgd(level, nrega_code):
    row = LocationCode.objects.filter(level=level, nrega_code=nrega_code).first()
    return (row.lgd_code if row else "") or KNOWN_LGD.get((level, nrega_code), "")


def lgd_for_gp(gp_code):
    """(state LGD, GP LGD) or raises LookupError naming what is missing."""
    st, gp = lgd("state", gp_code[:2]), lgd("gp", gp_code)
    missing = [n for n, v in (("state", st), ("Gram Panchayat", gp)) if not v]
    if missing:
        raise LookupError(f"LGD code not loaded for {' and '.join(missing)} {gp_code}. "
                          "Load the NREGA-LGD mapping with: python manage.py load_location_codes VBGRAMG_MASTER_DATA_repaired_utf8.csv")
    return st, gp
