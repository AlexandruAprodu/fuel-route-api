"""Settings for pytest, locally and in CI.

Needs nothing but a database: the secret is fixed, caches live in memory
(no Redis), and passwords use a fast hasher.
"""

from config.settings.base import *  # noqa: F403

SECRET_KEY = "test-only-not-a-secret"
DEBUG = False

LOCMEM_CACHE = "django.core.cache.backends.locmem.LocMemCache"
CACHES = {
    "default": {"BACKEND": LOCMEM_CACHE, "LOCATION": "default"},
    "trips": {"BACKEND": LOCMEM_CACHE, "LOCATION": "trips"},
}

# Hashing passwords properly is slow on purpose; tests do not need it.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
