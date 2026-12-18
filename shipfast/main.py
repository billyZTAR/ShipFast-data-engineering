"""T10: the pipeline.

    python -m shipfast.main --data data --out out --api-url http://localhost:8000 --api-key dev-key [--dsn ...]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys

import pandas as pd

from .api import ApiClient
from .cleaning import clean_shipments, load_reference, read_shipments
from .events import delivery_metrics, read_events
from .load import load_shipments
from .report import carrier_report


def _fmt_dt(val) -> str:
    if val is None or pd.isna(val):
        return ""
    if isinstance(val, pd.Timestamp):
        val = val.to_pydatetime()
    return val.strftime("%Y-%m-%d %H:%M:%S")


def _fmt_date(val) -> str:
    if val is None or pd.isna(val):
        return ""
    if isinstance(val, pd.Timestamp):
        val = val.date()
    elif isinstance(val, dt.datetime):
        val = val.date()
    return val.strftime("%Y-%m-%d")


def _fmt_num(val, decimals: int) -> str:
    if val is None or pd.isna(val):
        return ""
    return f"{float(val):.{decimals}f}"


def _fmt_bool(val) -> str:
    if val is None or pd.isna(val):
        return ""
    return "true" if bool(val) else "false"


def _write_clean_csv(clean: pd.DataFrame, path: pathlib.Path) -> None:
    df = clean.copy()
    if not df.empty:
        df["customer_phone"] = df["customer_phone"].apply(lambda v: "" if v is None or pd.isna(v) else str(v))
        df["created_at"] = df["created_at"].apply(_fmt_dt)
        df["promised_date"] = df["promised_date"].apply(_fmt_date)
        df["weight_kg"] = df["weight_kg"].apply(lambda v: _fmt_num(v, 3))
        df["cost"] = df["cost"].apply(lambda v: _fmt_num(v, 2))
        df["updated_at"] = df["updated_at"].apply(_fmt_dt)
    df.to_csv(path, index=False, encoding="utf-8")


def _write_metrics_csv(metrics: pd.DataFrame, path: pathlib.Path) -> None:
    df = metrics.copy()
    if not df.empty:
        df["delivered_at"] = df["delivered_at"].apply(_fmt_dt)
        df["transit_hours"] = df["transit_hours"].apply(lambda v: _fmt_num(v, 2))
        df["on_time"] = df["on_time"].apply(_fmt_bool)
    df.to_csv(path, index=False, encoding="utf-8")


def _write_report_csv(report: pd.DataFrame, path: pathlib.Path) -> None:
    df = report.copy()
    if not df.empty:
        df["on_time_rate"] = df["on_time_rate"].apply(lambda v: _fmt_num(v, 4))
        df["avg_transit_hours"] = df["avg_transit_hours"].apply(lambda v: _fmt_num(v, 2))
        df["revenue_usd"] = df["revenue_usd"].apply(lambda v: _fmt_num(v, 2))
    df.to_csv(path, index=False, encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--api-url", required=True)
    ap.add_argument("--api-key", required=True)
    ap.add_argument("--dsn", help="optional: also load the clean shipments into PostgreSQL")
    a = ap.parse_args(argv)

    data_dir = pathlib.Path(a.data)
    out_dir = pathlib.Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    carriers, cities = load_reference(data_dir)
    raw = read_shipments(data_dir / "shipments.csv")
    clean, rejects = clean_shipments(raw, carriers, cities)

    events, event_stats = read_events(data_dir / "events")
    metrics = delivery_metrics(clean, events)

    client = ApiClient(a.api_url, a.api_key)
    report = carrier_report(clean, metrics, carriers, client.get_rate)
    customers = client.get_all_customers()

    if a.dsn:
        load_shipments(clean, a.dsn)

    _write_clean_csv(clean, out_dir / "clean_shipments.csv")
    rejects.to_csv(out_dir / "rejects.csv", index=False, encoding="utf-8")
    _write_metrics_csv(metrics, out_dir / "delivery_metrics.csv")
    _write_report_csv(report, out_dir / "carrier_report.csv")

    rejects_by_reason = (
        {str(k): int(v) for k, v in rejects["reason"].value_counts().sort_index().items()}
        if not rejects.empty
        else {}
    )
    summary = {
        "rows_read": int(len(raw)),
        "clean": int(len(clean)),
        "rejected": int(len(rejects)),
        "rejects_by_reason": rejects_by_reason,
        "events": event_stats,
        "customers": int(len(customers)),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
