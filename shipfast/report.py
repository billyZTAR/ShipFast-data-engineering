"""T8: carrier report."""
from __future__ import annotations

import datetime as dt

import pandas as pd

REPORT_COLUMNS = ["carrier_code", "carrier_name", "shipments", "delivered", "on_time_rate",
                  "avg_transit_hours", "revenue_usd"]


def _to_date(val) -> dt.date:
    if isinstance(val, pd.Timestamp):
        return val.date()
    if isinstance(val, dt.datetime):
        return val.date()
    return val


def carrier_report(clean: pd.DataFrame, metrics: pd.DataFrame, carriers: list[dict], get_rate) -> pd.DataFrame:
    """T8. One row per carrier in carriers.json, sorted by carrier_code. get_rate(date, currency) -> float."""
    carrier_names = {
        c["code"].strip().upper(): c["name"]
        for c in carriers
    }

    if clean.empty:
        active = pd.DataFrame(columns=list(clean.columns) + ["delivered_at", "transit_hours", "on_time"])
    else:
        non_cancelled = clean[clean["status"] != "cancelled"].copy()
        active = non_cancelled.merge(metrics, on="shipment_id", how="left")

    by_carrier: dict[str, list[dict]] = {code: [] for code in carrier_names}
    for rec in active.to_dict("records"):
        code = rec["carrier_code"]
        if code in by_carrier:
            by_carrier[code].append(rec)

    rows: list[dict] = []
    for code in sorted(carrier_names):
        recs = by_carrier[code]
        n_shipments = len(recs)
        if n_shipments == 0:
            rows.append({
                "carrier_code": code,
                "carrier_name": carrier_names[code],
                "shipments": 0,
                "delivered": 0,
                "on_time_rate": None,
                "avg_transit_hours": None,
                "revenue_usd": 0.0,
            })
            continue

        delivered_hours: list[float] = []
        on_time_flags: list[bool] = []
        rev_sum = 0.0

        for r in recs:
            deliv = r.get("delivered_at")
            if deliv is not None and not pd.isna(deliv):
                th = r.get("transit_hours")
                if th is not None and not pd.isna(th):
                    delivered_hours.append(float(th))

            ot = r.get("on_time")
            if ot is not None and not pd.isna(ot):
                on_time_flags.append(bool(ot))

            created_day = _to_date(r["created_at"])
            rate = get_rate(created_day, r["currency"])
            rev_sum += float(r["cost"]) / float(rate)

        n_delivered = sum(1 for r in recs if r.get("delivered_at") is not None and not pd.isna(r.get("delivered_at")))
        on_time_rate = round(sum(on_time_flags) / len(on_time_flags), 4) if on_time_flags else None
        avg_transit = round(sum(delivered_hours) / len(delivered_hours), 2) if delivered_hours else None

        rows.append({
            "carrier_code": code,
            "carrier_name": carrier_names[code],
            "shipments": n_shipments,
            "delivered": n_delivered,
            "on_time_rate": on_time_rate,
            "avg_transit_hours": avg_transit,
            "revenue_usd": round(rev_sum, 2),
        })

    return pd.DataFrame(rows, columns=REPORT_COLUMNS)
