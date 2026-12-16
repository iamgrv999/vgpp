"""Link work names from the APIs to the 375 permissible works (our catalogue)."""
import json
import re
from functools import lru_cache

from django.conf import settings

from workflow import masters

SNO_RE = re.compile(r"S\.?\s*No\.?\s*(\d{1,3})\b", re.I)
PAREN_RE = re.compile(r"\s*\([^)]*\)\s*")
SUFFIXES = (" for community", " for individual")


def norm(s):
    s = PAREN_RE.sub(" ", str(s or "")).replace("&", "and").lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


@lru_cache
def sno_to_cid():
    """S No. (row number in the official '375 permissible works' list) -> catalogue id."""
    m = json.loads((settings.DATA_DIR / "catalogue_sno.json").read_text(encoding="utf-8"))
    return {int(sno): int(cid) for cid, sno in m.items()}


@lru_cache
def _by_norm():
    out = {}
    for c in masters.catalogue_by_id().values():
        out.setdefault(norm(c["name"]), []).append(c["id"])
    return out


def match_template(name):
    """(sno, catalogue_id, how) for an estimate template name such as
    'Construction of Crematorium for Community (S No. 174 in the interim permissible list of 375 works)'."""
    m = SNO_RE.search(name or "")
    if m:
        sno = int(m.group(1))
        cid = sno_to_cid().get(sno)
        if cid:
            return sno, cid, "sno"
    ids = _by_norm().get(norm(name))
    return (None, ids[0], "name") if ids else (None, None, "")


def match_work_name(name):
    """Catalogue ids for a short work name such as 'Construction of Farm Pond' (e-Jal).
    Returns (preferred id, all candidate ids). Community works are preferred over Individual ones."""
    n = norm(name)
    if n in _by_norm():
        ids = _by_norm()[n]
        return ids[0], ids
    cands = [i for suf in SUFFIXES for i in _by_norm().get(n + suf, [])]  # Community first
    return (cands[0] if cands else None), cands
