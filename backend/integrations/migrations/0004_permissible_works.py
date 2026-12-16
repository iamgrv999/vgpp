from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("integrations", "0003_boundaries")]

    operations = [
        migrations.CreateModel(
            name="PermissibleWork",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("state_code", models.CharField(db_index=True, max_length=2)),
                ("category_id", models.CharField(blank=True, max_length=20)),
                ("sub_category_id", models.CharField(blank=True, max_length=20)),
                ("name", models.CharField(max_length=400)),
                ("master_category", models.CharField(blank=True, max_length=200)),
                ("sub_category", models.CharField(blank=True, max_length=400)),
                ("work_type", models.CharField(blank=True, max_length=200)),
                ("activity_type", models.CharField(blank=True, max_length=60)),
                ("beneficiary_type", models.CharField(blank=True, max_length=40)),
                ("shape_type", models.CharField(blank=True, max_length=20)),
                ("unit", models.CharField(blank=True, max_length=40)),
                ("unit_description", models.CharField(blank=True, max_length=120)),
                ("min_unit", models.FloatField(null=True)),
                ("max_unit", models.FloatField(null=True)),
                ("rate", models.FloatField(null=True)),
                ("limit_lakh", models.FloatField(null=True)),
                ("catalogue_id", models.IntegerField(db_index=True, null=True)),
                ("raw", models.JSONField(default=dict)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"indexes": [models.Index(fields=["state_code", "catalogue_id"], name="integration_state_c_91c974_idx")]},
        ),
        migrations.AlterField(
            model_name="syncrun",
            name="source",
            field=models.CharField(choices=[("estimates", "Estimates (Model Sharing)"), ("ejal", "e-Jal recommended works"),
                                            ("egramswaraj", "eGramSwaraj assets"), ("jalshakti", "Jal Shakti water sources"),
                                            ("nris", "NRIS rural assets"), ("nris_ids", "NRIS work IDs"),
                                            ("works", "Permissible works (NREGA)")], max_length=20),
        ),
    ]
