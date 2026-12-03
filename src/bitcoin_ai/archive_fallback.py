"""Testable fallback for missing Binance monthly candle archives."""
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
from urllib.error import HTTPError


def fetch_month_from_daily(fetch_archive, year: int, month: int, yesterday: date):
    """Fetch a missing month as daily archives; tolerate only the newest two 404s.

    The callback is injected so this policy can be tested without network I/O.
    Older missing daily archives and all non-404 HTTP failures remain fatal.
    Returns ISO dates for recent daily archives that are not yet published.
    """
    if not callable(fetch_archive):
        raise TypeError("fetch_archive must be callable")
    if isinstance(year, bool) or not isinstance(year, int) or year < 1:
        raise ValueError("year must be a positive integer")
    if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
        raise ValueError("month must be an integer from 1 to 12")
    if not isinstance(yesterday, date) or isinstance(yesterday, datetime):
        raise ValueError("yesterday must be a date")

    missing_recent = []
    last_day = monthrange(year, month)[1]
    for day_number in range(1, last_day + 1):
        day = date(year, month, day_number)
        if day > yesterday:
            break
        period = day.isoformat()
        try:
            fetch_archive("daily", period)
        except HTTPError as exc:
            if exc.code != 404 or day < yesterday - timedelta(days=1):
                raise RuntimeError(
                    f"Missing historical daily archive {period}: {exc}"
                ) from exc
            missing_recent.append(period)
    return missing_recent
