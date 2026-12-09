"""Measuring how long the code takes."""

import time
from types import TracebackType


class Stopwatch:
    """Measures elapsed time from its start, in milliseconds.

    It starts when created, and again on entering a ``with`` block, which
    stops it on exit::

        with Stopwatch() as stopwatch:
            ...
        stopwatch.elapsed_ms
    """

    def __init__(self) -> None:
        """Start measuring."""
        self._started = time.perf_counter()
        self._stopped: float | None = None

    def __enter__(self) -> "Stopwatch":
        """Start measuring again, at the start of the block.

        Returns:
            The stopwatch itself.
        """
        self._started = time.perf_counter()
        self._stopped = None
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Stop measuring, at the end of the block.

        Args:
            exc_type: The type of the exception raised in the block, if any.
            exc: That exception, if any.
            traceback: Its traceback, if any.
        """
        self._stopped = time.perf_counter()

    @property
    def elapsed_ms(self) -> float:
        """Milliseconds from the start to the stop, or to now if running."""
        end = time.perf_counter() if self._stopped is None else self._stopped
        return (end - self._started) * 1000
