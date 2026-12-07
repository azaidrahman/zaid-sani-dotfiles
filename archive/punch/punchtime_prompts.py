"""The time helpers of the old HUD prompts. Only archive/punch/prompts.py used them."""
from __future__ import annotations

from datetime import datetime


def round_down_quarter(now: datetime) -> datetime:
    """Round down to the nearest 15 minutes, for the time field prefill."""
    return now.replace(minute=now.minute - now.minute % 15,
                       second=0, microsecond=0)


def to_12h(dt: datetime) -> tuple:
    """Return (hour12, minute, am|pm) for the three HUD fields."""
    hour = dt.hour % 12 or 12
    return hour, dt.minute, "pm" if dt.hour >= 12 else "am"
