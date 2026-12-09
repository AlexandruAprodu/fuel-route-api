"""The cache of planned trips: a request's key -> the id of its trip.

Best effort: the cache only saves work. When it fails (e.g. Redis is
down), the caller plans without it, and it is left alone for a while, so
the next requests do not each wait for it to fail again.
"""

import logging
import time
from functools import lru_cache

from django.core.cache import caches

logger = logging.getLogger(__name__)

TRIP_CACHE = "trips"  # the cache alias of planned trips
RETRY_AFTER_S = 30.0  # how long a cache that failed is left alone


class TripCache:
    """Reads and writes trip ids, and skips the cache after a failure.

    One per process (get_trip_cache): each gunicorn worker finds out on
    its own that the cache is down, once per RETRY_AFTER_S at most.
    """

    def __init__(self, retry_after_s: float = RETRY_AFTER_S) -> None:
        """Start with the cache in use.

        Args:
            retry_after_s: How long to leave the cache alone after it
                fails, in seconds.
        """
        self.retry_after_s = retry_after_s
        self._skip_until = 0.0  # a time.monotonic() value

    def get(self, key: str) -> int | None:
        """Read the trip id of a request.

        Args:
            key: The request's cache key.

        Returns:
            The trip id, or None if there is none, or the cache failed or
            is being skipped.
        """
        if self._skipping():
            return None
        try:
            return caches[TRIP_CACHE].get(key)
        except Exception as error:  # any cache backend's failure
            self._failed(error)
            return None

    def set(self, key: str, trip_id: int) -> None:
        """Write the trip id of a request; nothing if the cache fails.

        Args:
            key: The request's cache key.
            trip_id: The id of the saved trip.
        """
        if self._skipping():
            return
        try:
            caches[TRIP_CACHE].set(key, trip_id)
        except Exception as error:  # any cache backend's failure
            self._failed(error)

    def _skipping(self) -> bool:
        """Tell whether the cache is being left alone after a failure.

        Returns:
            True until RETRY_AFTER_S after the last failure.
        """
        return time.monotonic() < self._skip_until

    def _failed(self, error: Exception) -> None:
        """Leave the cache alone for a while, and say so in the log.

        Args:
            error: What the cache raised.
        """
        self._skip_until = time.monotonic() + self.retry_after_s
        logger.warning(
            "Trip cache unavailable, planning without it for %g s: %s",
            self.retry_after_s,
            error,
        )


@lru_cache
def get_trip_cache() -> TripCache:
    """Give this process's trip cache.

    Returns:
        The trip cache, built once per process.
    """
    return TripCache()
