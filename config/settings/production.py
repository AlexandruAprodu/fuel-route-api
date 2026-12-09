"""Settings for production, and for staging, which imports them.

Fails fast when a required value is missing: DJANGO_SECRET_KEY,
DJANGO_ALLOWED_HOSTS, DATABASE_URL, REDIS_URL and TRIP_CACHE_URL have no
default here (base.py's localhost defaults are for a developer's machine
only). DEBUG is always off. HTTPS is assumed
to end at a load balancer or reverse proxy in front of the app, which sets
X-Forwarded-Proto.
"""

from config.settings.base import *  # noqa: F403
from config.settings.base import env

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

# --- Services: no localhost fallback ----------------------------------------
DATABASES["default"].update(env.db("DATABASE_URL"))  # noqa: F405
CACHES["default"]["LOCATION"] = env("REDIS_URL")  # noqa: F405
CACHES["trips"]["LOCATION"] = env("TRIP_CACHE_URL")  # noqa: F405

# --- HTTPS ------------------------------------------------------------------
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env.int("DJANGO_SECURE_HSTS_SECONDS", default=3600)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool(
    "DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False
)
SECURE_HSTS_PRELOAD = env.bool("DJANGO_SECURE_HSTS_PRELOAD", default=False)
