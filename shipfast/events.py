"""T5–T6: tracking events and delivery metrics."""
from __future__ import annotations

import datetime as dt
import json
import pathlib

import pandas as pd

from .parsing import parse_datetime

EVENT_COLUMNS = ["event_id", "shipment_id", "type", "ts"]
METRICS_COLUMNS = ["shipment_id", "delivered_at", "transit_hours", "on_time"]


def read_events(folder) -> tuple[pd.DataFrame, dict]:
    """T5. Read every *.jsonl file in folder -> (events DataFrame, stats dict)."""
    folder_path = pathlib.Path(folder)
    files = sorted(p for p in folder_path.iterdir() if p.is_file() and p.suffix == ".jsonl")

    lines = 0
    bad_lines = 0
    duplicates = 0
    seen_ids: set[str] = set()
    rows: list[dict] = []

    for fpath in files:
        with fpath.open("r", encoding="utf-8") as fh:
            for raw_line in fh:
                if not raw_line.strip():
                    continue
                lines += 1
                try:
                    obj = json.loads(raw_line)
                except json.JSONDecodeError:
                    bad_lines += 1
                    continue
                if not isinstance(obj, dict):
                    bad_lines += 1
                    continue

                event_id = obj.get("event_id")
                shipment_id = obj.get("shipment_id")
                ev_type = obj.get("type")
                ts_raw = obj.get("ts")

                if not (
                    isinstance(event_id, str) and event_id.strip()
                    and isinstance(shipment_id, str) and shipment_id.strip()
                    and isinstance(ev_type, str) and ev_type.strip()
                    and ts_raw is not None and (not isinstance(ts_raw, str) or ts_raw.strip())
                ):
                    bad_lines += 1
                    continue

                try:
                    ts = parse_datetime(ts_raw)
                except ValueError:
                    bad_lines += 1
                    continue
                if ts is None:
                    bad_lines += 1
                    continue

                event_id = event_id.strip()
                if event_id in seen_ids:
                    duplicates += 1
                    continue
                seen_ids.add(event_id)

                rows.append({
                    "event_id": event_id,
                    "shipment_id": shipment_id.strip(),
                    "type": ev_type.strip(),
                    "ts": ts,
                })

    events_df = pd.DataFrame(rows, columns=EVENT_COLUMNS)
    if not events_df.empty:
        events_df = events_df.sort_values(["ts", "event_id"], kind="mergesort").reset_index(drop=True)

    stats = {
        "files": len(files),
        "lines": lines,
        "bad_lines": bad_lines,
        "duplicates": duplicates,
        "events": len(events_df),
    }
    return events_df, stats


def _to_py_datetime(val) -> dt.datetime | None:
    if val is None or pd.isna(val):
        return None
    if isinstance(val, pd.Timestamp):
        return val.to_pydatetime()
    return val


def _to_py_date(val) -> dt.date | None:
    if val is None or pd.isna(val):
        return None
    if isinstance(val, pd.Timestamp):
        return val.date()
    if isinstance(val, dt.datetime):
        return val.date()
    return val


def delivery_metrics(clean: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """T6. One row per clean shipment: shipment_id, delivered_at, transit_hours, on_time."""
    if clean.empty:
        return pd.DataFrame(columns=METRICS_COLUMNS)

    # Index earliest valid delivered event per shipment_id after created_at
    delivered_by_sid: dict[str, list[dt.datetime]] = {}
    if not events.empty:
        deliv = events[events["type"] == "delivered"]
        for sid, ts in zip(deliv["shipment_id"], deliv["ts"]):
            ts_py = _to_py_datetime(ts)
            if ts_py is not None:
                delivered_by_sid.setdefault(sid, []).append(ts_py)

    rows: list[dict] = []
    for rec in clean.sort_values("shipment_id", kind="mergesort").to_dict("records"):
        sid = rec["shipment_id"]
        created_at = _to_py_datetime(rec["created_at"])
        promised_date = _to_py_date(rec["promised_date"])
        status = rec["status"]

        delivered_at: dt.datetime | None = None
        if status != "cancelled" and created_at is not None:
            candidates = [ts for ts in delivered_by_sid.get(sid, []) if ts >= created_at]
            if candidates:
                delivered_at = min(candidates)

        if delivered_at is not None and created_at is not None:
            transit_hours: float | None = round((delivered_at - created_at).total_seconds() / 3600.0, 2)
        else:
            transit_hours = None

        if delivered_at is not None and promised_date is not None:
            on_time: bool | None = delivered_at.date() <= promised_date
        else:
            on_time = None

        rows.append({
            "shipment_id": sid,
            "delivered_at": delivered_at,
            "transit_hours": transit_hours,
            "on_time": on_time,
        })

    return pd.DataFrame(rows, columns=METRICS_COLUMNS)
