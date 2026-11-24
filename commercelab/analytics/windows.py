"""The comparison windows behind the dashboard's range picker.

Days are Europe/London days. A window is half-open, [start, end): the previous
window ends where the current one starts only for ``ytd``; for the others it is
the current window moved back whole London days, keeping its wall-clock times.
All results are UTC datetimes.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Literal, NamedTuple
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")

Range = Literal["today", "7d", "30d", "90d", "ytd"]

_DAYS: dict[str, int] = {"today": 1, "7d": 7, "30d": 30, "90d": 90}


class Window(NamedTuple):
    start: datetime
    end: datetime


def windows_for(range_: Range, now: datetime) -> tuple[Window, Window]:
    """The current and the previous window for a range, as of ``now`` (timezone-aware)."""
    local_now = now.astimezone(LONDON)
    today = local_now.date()

    if range_ == "ytd":
        start = datetime.combine(today.replace(month=1, day=1), time(), tzinfo=LONDON).astimezone(UTC)
        end = now.astimezone(UTC)
        return Window(start, end), Window(start - (end - start), start)

    days = _DAYS[range_]
    start_day = today - timedelta(days=days - 1)
    current = Window(
        datetime.combine(start_day, time(), tzinfo=LONDON).astimezone(UTC), now.astimezone(UTC)
    )
    previous = Window(
        datetime.combine(start_day - timedelta(days=days), time(), tzinfo=LONDON).astimezone(UTC),
        datetime.combine(
            today - timedelta(days=days), local_now.timetz().replace(tzinfo=None), tzinfo=LONDON
        ).astimezone(UTC),
    )
    return current, previous
