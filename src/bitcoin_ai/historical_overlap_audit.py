"""Cross-check long Binance archive history against recent independent venues.

The audit compares a local completed daily CSV with the overlapping recent
history independently fetched from Binance, Kraken, and Coinbase. It is a
data-integrity check only; it never evaluates a strategy or touches holdouts.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path

from .research_market_ingestion import PublicResearchMarketIngestor


class HistoricalOverlapAuditError(ValueError):
    """The long-history archive could not be independently corroborated."""


def _timestamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise HistoricalOverlapAuditError("CSV timestamp must be text")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HistoricalOverlapAuditError("CSV timestamp is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise HistoricalOverlapAuditError("CSV timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def audit_public_history_overlap(
    csv_path: str | Path,
    *,
    ingestor: PublicResearchMarketIngestor | None = None,
    now: datetime | None = None,
    min_overlap: int = 20,
    max_price_deviation: float = 0.01,
) -> dict:
    """Audit local BTC-USDT daily closes against all three recent public venues."""
    if isinstance(min_overlap, bool) or not isinstance(min_overlap, int) or min_overlap < 1:
        raise ValueError("min_overlap must be a positive integer")
    if (isinstance(max_price_deviation, bool)
            or not isinstance(max_price_deviation, (int, float))
            or not math.isfinite(max_price_deviation)
            or not 0 < max_price_deviation < 1):
        raise ValueError("max_price_deviation must be between 0 and 1")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    local: dict[str, float] = {}
    try:
        with Path(csv_path).open("r", newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not {"timestamp", "close"}.issubset(reader.fieldnames):
                raise HistoricalOverlapAuditError("CSV requires timestamp and close columns")
            for row_number, row in enumerate(reader, start=2):
                stamp = _timestamp(row.get("timestamp"))
                try:
                    close = float(row.get("close"))
                except (TypeError, ValueError) as exc:
                    raise HistoricalOverlapAuditError(
                        f"CSV close is invalid on row {row_number}"
                    ) from exc
                if not math.isfinite(close) or close <= 0:
                    raise HistoricalOverlapAuditError(
                        f"CSV close must be finite and positive on row {row_number}"
                    )
                key = stamp.isoformat()
                if key in local:
                    raise HistoricalOverlapAuditError("CSV contains duplicate timestamps")
                local[key] = close
    except OSError as exc:
        raise HistoricalOverlapAuditError(f"cannot read historical CSV: {exc}") from exc

    if len(local) < min_overlap:
        raise HistoricalOverlapAuditError("CSV contains fewer rows than the required overlap")

    report = (ingestor or PublicResearchMarketIngestor()).fetch_and_prepare(
        interval="1d", limit=300, now=current
    )
    dataset = report.get("dataset", {})
    sources = dataset.get("sources")
    if not isinstance(sources, list) or len(sources) != 3:
        raise HistoricalOverlapAuditError("three independently validated source histories are required")

    summaries = []
    for source in sources:
        name = source.get("source")
        bars = source.get("bars")
        if not isinstance(name, str) or not isinstance(bars, list):
            raise HistoricalOverlapAuditError("public source history is malformed")
        overlap = [(bar.get("timestamp"), bar.get("close")) for bar in bars
                   if bar.get("timestamp") in local]
        if len(overlap) < min_overlap:
            raise HistoricalOverlapAuditError(
                f"{name}: only {len(overlap)} overlapping daily candles; "
                f"{min_overlap} required"
            )
        if len(overlap) != len(bars):
            missing = len(bars) - len(overlap)
            raise HistoricalOverlapAuditError(
                f"{name}: local archive is missing {missing} candles from the "
                "provider's recent validation window"
            )
        deviations = []
        for stamp, source_close in overlap:
            try:
                close = float(source_close)
            except (TypeError, ValueError) as exc:
                raise HistoricalOverlapAuditError(f"{name}: invalid source close") from exc
            if not math.isfinite(close) or close <= 0:
                raise HistoricalOverlapAuditError(f"{name}: source close must be finite and positive")
            deviations.append(abs(close - local[stamp]) / local[stamp])
        maximum = max(deviations)
        if maximum > max_price_deviation:
            raise HistoricalOverlapAuditError(
                f"{name}: archive close divergence {maximum:.6f} exceeds "
                f"tolerance {max_price_deviation:.6f}"
            )
        latest = max(stamp for stamp, _ in overlap)
        latest_dt = _timestamp(latest)
        age_days = (current.astimezone(timezone.utc) - latest_dt).total_seconds() / 86400
        if age_days < 0 or age_days > 3:
            raise HistoricalOverlapAuditError(f"{name}: latest overlapping candle is stale")
        summaries.append({
            "source": name,
            "overlap_candles": len(overlap),
            "latest_overlap": latest,
            "maximum_close_deviation": maximum,
            "status": "pass",
        })

    return {
        "status": "overlap_validated",
        "symbol": "BTC-USDT",
        "interval": "1d",
        "local_history_rows": len(local),
        "local_history_start": min(local),
        "local_history_end": max(local),
        "source_count": len(summaries),
        "sources": summaries,
        "max_price_deviation_tolerance": float(max_price_deviation),
        "strategy_evaluation": "not_run",
        "holdout_status": "not_assessed",
        "execution_authority": "none",
        "limitations": [
            "Only the recent overlapping window is independently cross-checked; older archive history remains single-source.",
            "Independent venue agreement is not proof against shared upstream faults or manipulation.",
            "This audit does not establish holdout freshness, strategy quality, or profitability.",
        ],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Cross-check a long BTC-USDT daily archive against three public venues."
    )
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("historical-overlap-audit.json"))
    args = parser.parse_args(argv)
    try:
        result = audit_public_history_overlap(args.csv)
        serialized = json.dumps(result, indent=2, sort_keys=True) + "\n"
        args.output.write_text(serialized, encoding="utf-8")
        print(serialized, end="")
        return 0
    except Exception as exc:
        parser.exit(1, f"Historical overlap audit failed closed: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
