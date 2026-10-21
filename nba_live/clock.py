"""ISO-8601 duration → seconds converter for NBA game-clock strings.

The NBA CDN represents the game clock as ISO-8601 durations, e.g.:
  ``"PT05M23.00S"`` → 323 seconds
  ``"PT00M00.00S"`` → 0
  ``"PT12M00.00S"`` → 720  (full quarter remaining)
  ``""``            → None (no clock data)

Only the ``PTxxMxx.xxS`` subset used by the NBA is handled.
"""

from __future__ import annotations

import re

# Matches: PT<minutes>M<seconds>S  (fractional seconds allowed)
_PATTERN = re.compile(
    r"^PT(?P<minutes>\d+)M(?P<seconds>\d+(?:\.\d+)?)S$",
    re.IGNORECASE,
)


def parse_clock(value: str | None) -> int | None:
    """Parse an NBA ISO-8601 game-clock string to total seconds.

    Args:
        value: A string like ``"PT05M23.00S"`` or ``""`` or ``None``.

    Returns:
        Total seconds as an integer, or ``None`` if the value is absent
        or cannot be parsed.

    Examples:
        >>> parse_clock("PT05M23.00S")
        323
        >>> parse_clock("PT00M00.00S")
        0
        >>> parse_clock("PT12M00.00S")
        720
        >>> parse_clock("")
        None
        >>> parse_clock(None)
        None
    """
    if not value:
        return None

    m = _PATTERN.match(value.strip())
    if m is None:
        return None

    minutes = int(m.group("minutes"))
    seconds = float(m.group("seconds"))
    return minutes * 60 + int(seconds)
