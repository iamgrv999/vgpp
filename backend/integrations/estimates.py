"""Estimated cost and persondays of a planned work, from the DoRD model estimate templates.

Scaling rule (to be confirmed with DoRD): a template with a unit size (e.g. 0.4 Hectare) is the cost of
that size, so a quantity q costs total x q / unit size. A template without a unit size is the cost of
one work, so q works cost total x q.
"""
from workflow import masters
from workflow.documents import fmt_inr

from .models import EstimateTemplate

UNIT_ALIAS = {"hectare": "hectare", "hectares": "hectare", "ha": "hectare", "meters": "metre", "meter": "metre",
              "metres": "metre", "m": "metre", "kilometers": "km", "km": "km", "cum": "cum", "no.": "no", "no": "no",
              "plants": "plant", "plant": "plant"}
TO_BASE = {("km", "metre"): 1000.0, ("metre", "km"): 0.001}


def _unit(u):
    return UNIT_ALIAS.get(str(u or "").strip().lower(), str(u or "").strip().lower())


def templates_for(cid, state_code=None):
    """All active DoRD model estimates matched to one permissible work, newest first."""
    if not cid:
        return []
    return list(EstimateTemplate.objects.filter(state_code=state_code or masters.STATE["code"], catalogue_id=cid, active=True)
                .order_by("-template_id"))


def template_for(cid, state_code=None, template_id=None):
    """The model estimate chosen for a work (template_id), or the newest one when none was chosen
    or the chosen one is no longer offered for this work."""
    ts = templates_for(cid, state_code)
    if template_id:
        for t in ts:
            if str(t.template_id) == str(template_id):
                return t
    return ts[0] if ts else None


def per_unit(t):
    """What the browser needs to work out the estimate for any quantity (same rule as for_work)."""
    return {"template_id": t.template_id, "name": t.name, "unit_value": t.unit_value, "unit": t.unit,
            "total": t.total, "unskilled": t.unskilled, "semi_skilled": t.semi_skilled, "skilled": t.skilled,
            "material": t.material, "persondays": t.persondays, "labour_pct": t.labour_pct,
            "material_pct": t.material_pct, "shape_type": t.shape_type, "match": t.match, "as_of": t.fetched_at.date().isoformat()}


def factor(t, qty, work_unit):
    """How many 'template units' the planned quantity is."""
    try:
        q = float(qty)
    except (TypeError, ValueError):
        return None
    if q <= 0:
        return None
    if not t.unit_value:
        return q
    wu, tu = _unit(work_unit), _unit(t.unit)
    q *= TO_BASE.get((wu, tu), 1.0)
    return q / float(t.unit_value)


def for_work(cid, qty, work_unit=None, state_code=None, template_id=None):
    """Estimate of one planned work, or None when no template covers this work."""
    t = template_for(cid, state_code, template_id)
    if not t:
        return None
    f = factor(t, qty, work_unit or masters.catalogue_by_id().get(cid, {}).get("unit"))
    if f is None:
        return None
    r = lambda v: round((v or 0) * f, 2)  # noqa: E731
    return {"source": "DoRD model estimate", "template_id": t.template_id, "as_of": t.fetched_at.date().isoformat(),
            "name": t.name,
            "basis": (f"{fmt_inr(t.total)} per {t.unit_value:g} {t.unit}" if t.unit_value else f"{fmt_inr(t.total)} per work"),
            "total": r(t.total), "unskilled": r(t.unskilled), "semi_skilled": r(t.semi_skilled), "skilled": r(t.skilled),
            "material": r(t.material), "labour": r((t.unskilled or 0) + (t.semi_skilled or 0) + (t.skilled or 0)),
            "persondays": round((t.persondays or 0) * f), "labour_pct": t.labour_pct, "material_pct": t.material_pct}


def attach(works, state_code=None):
    """Add or refresh the 'est' field of each planned work (called when a plan is saved)."""
    for w in works:
        est = for_work(w.get("cid"), w.get("qty"), w.get("unit"), state_code, w.get("tid"))
        if est:
            w["est"] = est
        else:
            w.pop("est", None)
    return works
