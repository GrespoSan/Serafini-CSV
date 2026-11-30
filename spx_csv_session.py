"""Shared, timezone-aware session selection for SPX CSV analysis.

XNYS is a cash-session proxy, not a statement about Cboe extended hours.
Source timestamp remains immutable; selecting a future expiry never refreshes quotes.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import pandas as pd

from volatility_levels import weekly_expiry

NY = ZoneInfo("America/New_York")


def cash_calendar(day):
    return xcals.get_calendar("XNYS", start=day - timedelta(days=20),
                              end=day + timedelta(days=30))


def spx_csv_session(captured):
    if captured.tzinfo is None:
        raise ValueError("Timestamp CSV senza fuso orario.")
    photo_day = captured.astimezone(NY).date()
    calendar = cash_calendar(photo_day)
    schedule = calendar.schedule
    candidates = schedule[(schedule.index.date >= photo_day)
                          & (schedule["close"] > pd.Timestamp(captured))]
    if candidates.empty:
        raise ValueError("Nessuna prossima seduta cash XNYS verificabile.")
    day = candidates.index[0].date()
    return photo_day, day, weekly_expiry(day)
