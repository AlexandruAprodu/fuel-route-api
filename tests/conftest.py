import pytest


@pytest.fixture(autouse=True)
def isolated_cache(settings):
    """Every test gets a fresh in-memory cache: no Redis needed, no state leaks between tests."""
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "tests",
        }
    }
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()
