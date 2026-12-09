"""Unit tests of the stopwatch."""

import time

from planner.timing import Stopwatch


def test_measures_while_running():
    """Created means started; the reading grows until stopped."""
    stopwatch = Stopwatch()
    time.sleep(0.01)

    assert stopwatch.elapsed_ms >= 10


def test_a_block_is_measured_from_its_start_to_its_end():
    """Time before the block does not count; time after it neither."""
    stopwatch = Stopwatch()
    time.sleep(0.1)

    with stopwatch:
        time.sleep(0.01)
    stopped_at = stopwatch.elapsed_ms
    time.sleep(0.01)

    assert 10 <= stopped_at < 100  # the 100 ms before are not counted
    assert stopwatch.elapsed_ms == stopped_at
