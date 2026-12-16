"""District plans are now one per Panchayat (unit_code = the Panchayat's code). Split the earlier district-wide
plans by the Panchayat of each work. A district-wide plan that already has a resolution is kept, for the record."""
from django.db import migrations


def split(apps, schema_editor):
    Plan = apps.get_model("workflow", "Plan")
    Resolution = apps.get_model("workflow", "Resolution")
    for old in list(Plan.objects.filter(level="district")):
        if len(old.unit_code) != 4:
            continue
        by_gp = {}
        for w in old.works or []:
            gp = str(w.get("gp") or "")
            if len(gp) == 10:
                by_gp.setdefault(gp, []).append(w)
        for gp, works in by_gp.items():
            ids = {w.get("id") for w in works}
            Plan.objects.get_or_create(level="district", unit_code=gp, fy=old.fy, defaults={
                "works": works, "annual_order": [i for i in old.annual_order or [] if i in ids]})
        if not Resolution.objects.filter(plan_id=old.pk).exists() and len(sum(by_gp.values(), [])) == len(old.works or []):
            old.delete()


class Migration(migrations.Migration):
    dependencies = [("workflow", "0005_block_plan_per_panchayat")]
    operations = [migrations.RunPython(split, migrations.RunPython.noop)]
