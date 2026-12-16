from django.apps import AppConfig


class IntegrationsConfig(AppConfig):
    name = "integrations"
    verbose_name = "External data sources (estimates, e-Jal, eGramSwaraj, Jal Shakti)"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        import sys
        if "runserver" in sys.argv:  # run_local.py (gunicorn starts it from vgpp_api/wsgi.py)
            from .sync import start_daily_refresh
            start_daily_refresh()
