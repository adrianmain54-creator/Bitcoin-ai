from datetime import datetime, timedelta, timezone
import csv

import pytest

from bitcoin_ai.historical_overlap_audit import (
    HistoricalOverlapAuditError,
    audit_public_history_overlap,
)


NOW = datetime(2026, 11, 18, 12, tzinfo=timezone.utc)


def fixture_csv(path, count=30):
    rows = []
    for index in range(count):
        stamp = NOW - timedelta(days=count - index)
        rows.append((stamp.isoformat(), 100.0 + index))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["timestamp", "close"])
        writer.writerows(rows)
    return rows


class FakeIngestor:
    def __init__(self, *, rows=None, source_count=3):
        self.rows = rows
        self.source_count = source_count

    def fetch_and_prepare(self, *, interval, limit, now):
        assert interval == "1d"
        assert limit == 300
        sources = []
        for name in ("binance", "coinbase", "kraken")[:self.source_count]:
            bars = self.rows or []
            sources.append({"source": name, "bars": bars})
        return {"dataset": {"sources": sources}}


def bars_from_rows(rows, *, change_at=None, change_by=0):
    result = []
    for index, (stamp, close) in enumerate(rows):
        result.append({
            "timestamp": stamp,
            "close": close + (change_by if index == change_at else 0),
        })
    return result


def test_three_venues_confirm_recent_overlap(tmp_path):
    rows = fixture_csv(tmp_path / "btc.csv")
    report = audit_public_history_overlap(
        tmp_path / "btc.csv",
        ingestor=FakeIngestor(rows=bars_from_rows(rows)),
        now=NOW,
    )
    assert report["status"] == "overlap_validated"
    assert report["source_count"] == 3
    assert all(item["status"] == "pass" for item in report["sources"])
    assert report["strategy_evaluation"] == "not_run"
    assert report["holdout_status"] == "not_assessed"


def test_missing_recent_archive_candles_fails_even_with_minimum_overlap(tmp_path):
    local_rows = fixture_csv(tmp_path / "btc.csv", count=25)
    provider_rows = [
        ((NOW - timedelta(days=30 - index)).isoformat(), 100.0 + index)
        for index in range(30)
    ]
    with pytest.raises(HistoricalOverlapAuditError, match="missing 5 candles"):
        audit_public_history_overlap(
            tmp_path / "btc.csv",
            ingestor=FakeIngestor(rows=bars_from_rows(provider_rows)),
            now=NOW,
            min_overlap=20,
        )


def test_divergent_venue_fails_closed(tmp_path):
    rows = fixture_csv(tmp_path / "btc.csv")
    bad = bars_from_rows(rows, change_at=12, change_by=5)
    with pytest.raises(HistoricalOverlapAuditError, match="divergence"):
        audit_public_history_overlap(
            tmp_path / "btc.csv",
            ingestor=FakeIngestor(rows=bad),
            now=NOW,
        )


def test_missing_third_venue_fails_closed(tmp_path):
    rows = fixture_csv(tmp_path / "btc.csv")
    with pytest.raises(HistoricalOverlapAuditError, match="three independently"):
        audit_public_history_overlap(
            tmp_path / "btc.csv",
            ingestor=FakeIngestor(rows=bars_from_rows(rows), source_count=2),
            now=NOW,
        )


def test_insufficient_overlap_fails_closed(tmp_path):
    rows = fixture_csv(tmp_path / "btc.csv", count=10)
    with pytest.raises(HistoricalOverlapAuditError, match="fewer rows"):
        audit_public_history_overlap(
            tmp_path / "btc.csv",
            ingestor=FakeIngestor(rows=bars_from_rows(rows)),
            now=NOW,
            min_overlap=20,
        )


def test_duplicate_timestamps_in_local_archive_fail_closed(tmp_path):
    path = tmp_path / "btc.csv"
    rows = fixture_csv(path)
    with path.open("a", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerow(rows[-1])
    with pytest.raises(HistoricalOverlapAuditError, match="duplicate"):
        audit_public_history_overlap(
            path,
            ingestor=FakeIngestor(rows=bars_from_rows(rows)),
            now=NOW,
        )


def test_timezone_naive_local_timestamp_is_rejected(tmp_path):
    path = tmp_path / "btc.csv"
    path.write_text("timestamp,close\n2026-11-18T00:00:00,100\n", encoding="utf-8")
    with pytest.raises(HistoricalOverlapAuditError, match="timezone"):
        audit_public_history_overlap(
            path,
            ingestor=FakeIngestor(),
            now=NOW,
        )


def test_stale_overlap_fails_closed(tmp_path):
    rows = fixture_csv(tmp_path / "btc.csv")
    old_rows = [
        ((NOW - timedelta(days=40 - index)).isoformat(), 100.0 + index)
        for index in range(30)
    ]
    stale_path = tmp_path / "stale-btc.csv"
    with stale_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["timestamp", "close"])
        writer.writerows(old_rows)
    with pytest.raises(HistoricalOverlapAuditError, match="stale"):
        audit_public_history_overlap(
            stale_path,
            ingestor=FakeIngestor(rows=bars_from_rows(old_rows)),
            now=NOW,
        )
