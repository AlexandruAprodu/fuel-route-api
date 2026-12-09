"""Settings shared by every environment.

Not used directly: DJANGO_SETTINGS_MODULE names one module (develop,
staging, production or test), which imports these and sets what differs,
starting with SECRET_KEY and DEBUG. Values come from the environment (see
.env.example); a local .env file is read when present, and real
environment variables win over it.
"""

from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

# --- Security ---------------------------------------------------------------
DEBUG = False
ALLOWED_HOSTS = env.list(
    "DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"]
)

# --- Applications -----------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "planner",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --- Database ---------------------------------------------------------------
DATABASES = {
    "default": env.db(
        "DATABASE_URL", default="postgres://fuel:fuel@localhost:5432/fuel"
    ),
}
DATABASES["default"]["CONN_MAX_AGE"] = 60
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Cache (Redis, shared by all gunicorn workers) --------------------------
# Trip plans get their own Redis DB: clearing them after a station import
# (FLUSHDB) never touches the caches of other apps.
# A Redis that does not answer fails fast (the planner then works without
# the cache) instead of holding each request for the system's TCP timeout.
REDIS_CACHE = "django.core.cache.backends.redis.RedisCache"
REDIS_OPTIONS = {"socket_connect_timeout": 1, "socket_timeout": 1}  # s
CACHES = {
    "default": {
        "BACKEND": REDIS_CACHE,
        "LOCATION": env("REDIS_URL", default="redis://localhost:6379/0"),
        "KEY_PREFIX": "fuelroute",
        "OPTIONS": REDIS_OPTIONS,
    },
    "trips": {
        "BACKEND": REDIS_CACHE,
        "LOCATION": env("TRIP_CACHE_URL", default="redis://localhost:6379/1"),
        "KEY_PREFIX": "fuelroute",
        "TIMEOUT": env.int("TRIP_CACHE_TIMEOUT", default=86400),
        "OPTIONS": REDIS_OPTIONS,
    },
}

# --- Time -------------------------------------------------------------------
USE_TZ = True
TIME_ZONE = env("TIME_ZONE", default="America/Chicago")
LANGUAGE_CODE = "en-us"
USE_I18N = True

# --- Static files (admin + Swagger UI assets) served by WhiteNoise ----------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

# --- Django REST Framework --------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    # Public API by scope decision: no authentication, so DRF enforces no
    # CSRF on it. The admin keeps Django's CSRF protection.
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "planner.exception_handler.handle_exception",
    # Prices and fuel are JSON numbers (3.1), not strings ("3.100").
    "COERCE_DECIMAL_TO_STRING": False,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Fuel Route API",
    "DESCRIPTION": (
        "Plans the cheapest fuel stops along a driving route in the USA."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# --- Logging (stdout, collected by Docker) ----------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        },
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "root": {
        "handlers": ["console"],
        "level": env("LOG_LEVEL", default="INFO"),
    },
}

# --- Domain: country profile (read only by planner.config) ------------------
COUNTRY = env("COUNTRY", default="US")
CURRENCY = env("CURRENCY", default="USD")
DISTANCE_UNIT = env("DISTANCE_UNIT", default="mi")
FUEL_UNIT = env("FUEL_UNIT", default="gal")
VEHICLE_RANGE = env.float("VEHICLE_RANGE", default=500)
VEHICLE_EFFICIENCY = env.float("VEHICLE_EFFICIENCY", default=10)
STATION_CORRIDOR = env.float("STATION_CORRIDOR", default=10)
DEPARTURE_TOLERANCE_SECONDS = env.int(
    "DEPARTURE_TOLERANCE_SECONDS", default=300
)

# --- Domain: integrations ---------------------------------------------------
ROUTING_PROVIDER = env(
    "ROUTING_PROVIDER", default="integrations.routing.osrm.OSRMProvider"
)
ROUTING_BASE_URL = env(
    "ROUTING_BASE_URL", default="https://router.project-osrm.org"
)
ROUTING_TIMEOUT = env.float("ROUTING_TIMEOUT", default=10)
ROUTING_USER_AGENT = env("ROUTING_USER_AGENT", default="fuel-route-api/1.0")
GEOCODER = env(
    "GEOCODER", default="integrations.geocoding.local.LocalGeocoder"
)

# --- Domain: data -----------------------------------------------------------
# Relative paths start at the project root; absolute paths are kept as is.
STATIONS_CSV_PATH = BASE_DIR / env(
    "STATIONS_CSV_PATH", default="data/fuel-prices-for-be-assessment.csv"
)
# Which reader parses that file (planner.services.station_import.READERS).
STATIONS_SOURCE = env("STATIONS_SOURCE", default="opis")
