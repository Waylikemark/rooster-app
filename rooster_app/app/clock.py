"""The current time in the Netherlands, in one place so that tests can set it."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

AMSTERDAM = ZoneInfo("Europe/Amsterdam")


def now() -> datetime:
    return datetime.now(AMSTERDAM)


def today() -> date:
    return now().date()
