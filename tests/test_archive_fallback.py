from datetime import date, datetime
from urllib.error import HTTPError

import pytest

from bitcoin_ai.archive_fallback import fetch_month_from_daily


def _http_error(code):
    return HTTPError("https://data.binance.vision/test.zip", code, "missing", {}, None)


def test_month_fallback_fetches_every_completed_day():
    fetched = []
    missing = fetch_month_from_daily(
        lambda kind, period: fetched.append((kind, period)),
        2026, 10, date(2026, 10, 31),
    )
    assert len(fetched) == 31
    assert fetched[0] == ("daily", "2026-10-01")
    assert fetched[-1] == ("daily", "2026-10-31")
    assert missing == []


def test_month_fallback_tolerates_only_the_newest_two_missing_days():
    fetched = []
    def fetch(kind, period):
        fetched.append(period)
        if period in {"2026-11-29", "2026-11-30"}:
            raise _http_error(404)
    missing = fetch_month_from_daily(fetch, 2026, 11, date(2026, 11, 30))
    assert missing == ["2026-11-29", "2026-11-30"]
    assert len(fetched) == 30


def test_month_fallback_fails_closed_for_older_missing_day():
    def fetch(kind, period):
        if period == "2026-11-28":
            raise _http_error(404)
    with pytest.raises(RuntimeError, match="Missing historical daily archive 2026-11-28"):
        fetch_month_from_daily(fetch, 2026, 11, date(2026, 11, 30))


def test_month_fallback_does_not_hide_non_404_http_errors():
    def fetch(kind, period):
        if period == "2026-11-30":
            raise _http_error(503)
    with pytest.raises(RuntimeError, match="Missing historical daily archive 2026-11-30"):
        fetch_month_from_daily(fetch, 2026, 11, date(2026, 11, 30))


@pytest.mark.parametrize("year,month,yesterday", [
    (0, 11, date(2026, 11, 30)),
    (2026, 13, date(2026, 11, 30)),
    (2026, 11, datetime(2026, 11, 30)),
])
def test_month_fallback_rejects_invalid_calendar_arguments(year, month, yesterday):
    with pytest.raises(ValueError):
        fetch_month_from_daily(lambda *_: None, year, month, yesterday)


def test_month_fallback_stops_at_yesterday_and_does_not_request_future_days():
    fetched = []
    missing = fetch_month_from_daily(
        lambda kind, period: fetched.append(period),
        2026, 12, date(2026, 12, 3),
    )
    assert fetched == ["2026-12-01", "2026-12-02", "2026-12-03"]
    assert missing == []


def test_month_fallback_handles_leap_february():
    fetched = []
    fetch_month_from_daily(
        lambda kind, period: fetched.append(period),
        2028, 2, date(2028, 2, 29),
    )
    assert len(fetched) == 29
    assert fetched[-1] == "2028-02-29"
