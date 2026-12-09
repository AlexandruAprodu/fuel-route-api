"""Integration tests of the trip cache, on the test settings' caches."""

from django.core.cache import caches

from planner.services.trip_cache import TRIP_CACHE, TripCache

REDIS_DOWN = {
    "BACKEND": "django.core.cache.backends.redis.RedisCache",
    "LOCATION": "redis://127.0.0.1:1/1",  # nothing listens here
}


def test_ids_are_written_and_read():
    """A written trip id is read back; an unknown key gives None."""
    cache = TripCache()

    cache.set("trip:a", 7)

    assert cache.get("trip:a") == 7
    assert cache.get("trip:b") is None


def test_a_failed_cache_is_skipped_then_tried_again(settings):
    """While skipped, the working cache is not read; then it is again."""
    working = settings.CACHES
    settings.CACHES = working | {TRIP_CACHE: REDIS_DOWN}
    skipping = TripCache(retry_after_s=3600)
    retrying = TripCache(retry_after_s=0)
    assert skipping.get("trip:a") is None  # fails
    assert retrying.get("trip:a") is None  # fails

    settings.CACHES = working  # the cache is back
    caches[TRIP_CACHE].set("trip:a", 7)

    assert skipping.get("trip:a") is None  # still left alone
    assert retrying.get("trip:a") == 7
