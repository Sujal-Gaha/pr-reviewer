"""Clock abstraction for injectable time in reviews and metrics."""

from datetime import UTC, datetime


class Clock:
    """UTC clock provider."""

    def now(self) -> datetime:
        return datetime.now(UTC)


_default_clock = Clock()


def get_clock() -> Clock:
    return _default_clock
