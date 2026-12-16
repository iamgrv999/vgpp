import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
# Persistent state (SQLite database and uploaded signed resolutions). Mounted as Docker volumes.
VAR_DIR = Path(os.environ.get("VGPP_VAR_DIR", BASE_DIR / "var"))
MEDIA_ROOT = VAR_DIR / "media"

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-not-secret")
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "ninja",
    "workflow",
    "integrations",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]
ROOT_URLCONF = "vgpp_api.urls"
WSGI_APPLICATION = "vgpp_api.wsgi.application"
# SQLite by default (laptop / MVP). For the server, set VGPP_DB_ENGINE=postgresql and the VGPP_DB_* values
# below, and install the driver (pip install "psycopg[binary]"). No code change is needed.
if os.environ.get("VGPP_DB_ENGINE", "sqlite").lower() in ("postgres", "postgresql"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("VGPP_DB_NAME", "vgpp"),
            "USER": os.environ.get("VGPP_DB_USER", "vgpp"),
            "PASSWORD": os.environ.get("VGPP_DB_PASSWORD", ""),
            "HOST": os.environ.get("VGPP_DB_HOST", "localhost"),
            "PORT": os.environ.get("VGPP_DB_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": VAR_DIR / "db" / "vgpp.sqlite3",
            # IMMEDIATE: a transaction takes the write lock when it starts, so a second writer (a background
            # refresh, another worker) waits up to "timeout" seconds instead of failing with "database is locked".
            "OPTIONS": {"timeout": 30, "transaction_mode": "IMMEDIATE"},
        }
    }
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "Asia/Kolkata"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Cookies are scoped to the application path and named so they do not clash with other apps on the host.
COOKIE_PATH = "/vbgramg/vgpp/"
SESSION_COOKIE_NAME = "vgpp_sessionid"
SESSION_COOKIE_PATH = COOKIE_PATH
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 8 * 3600
CSRF_COOKIE_NAME = "vgpp_csrftoken"
CSRF_COOKIE_PATH = COOKIE_PATH
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = os.environ.get("DJANGO_SECURE_COOKIES", "0") == "1"

# Signed resolution upload limit (spec M-6: 20 MB = 20,000,000 bytes). Django keeps larger uploads on disk.
VGPP_MAX_UPLOAD_BYTES = 20_000_000
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

AUTH_PASSWORD_VALIDATORS = []
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [], "APP_DIRS": True, "OPTIONS": {}}]
LOGGING = {"version": 1, "disable_existing_loggers": False,
           "handlers": {"console": {"class": "logging.StreamHandler"}},
           "root": {"handlers": ["console"], "level": "INFO"}}
