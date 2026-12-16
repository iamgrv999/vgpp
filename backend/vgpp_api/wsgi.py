import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vgpp_api.settings")
application = get_wsgi_application()

from integrations.sync import start_daily_refresh  # noqa: E402  keeps saved API data at most a day old

start_daily_refresh()
