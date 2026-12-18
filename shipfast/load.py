"""T9: idempotent load into PostgreSQL."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pandas as pd
import psycopg

DDL = """
CREATE SCHEMA IF NOT EXISTS shipfast;
CREATE TABLE IF NOT EXISTS shipfast.shipments (
    shipment_id    text PRIMARY KEY,
    customer_phone text,
    carrier_code   text NOT NULL,
    origin_city    text NOT NULL,
    dest_city      text NOT NULL,
    created_at     timestamp NOT NULL,
    promised_date  date,
    weight_kg      numeric(10,3) NOT NULL,
    cost           numeric(14,2) NOT NULL,
    currency       char(3) NOT NULL,
    status         text NOT NULL,
    updated_at     timestamp NOT NULL
);
"""

_UPSERT_SQL = """
INSERT INTO shipfast.shipments (
    shipment_id, customer_phone, carrier_code, origin_city, dest_city,
    created_at, promised_date, weight_kg, cost, currency, status, updated_at
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (shipment_id) DO UPDATE SET
    customer_phone = EXCLUDED.customer_phone,
    carrier_code   = EXCLUDED.carrier_code,
    origin_city    = EXCLUDED.origin_city,
    dest_city      = EXCLUDED.dest_city,
    created_at     = EXCLUDED.created_at,
    promised_date  = EXCLUDED.promised_date,
    weight_kg      = EXCLUDED.weight_kg,
    cost           = EXCLUDED.cost,
    currency       = EXCLUDED.currency,
    status         = EXCLUDED.status,
    updated_at     = EXCLUDED.updated_at
WHERE EXCLUDED.updated_at > shipfast.shipments.updated_at;
"""


def _py_dt(val) -> dt.datetime:
    if isinstance(val, pd.Timestamp):
        return val.to_pydatetime()
    return val


def _py_date(val) -> dt.date | None:
    if val is None or pd.isna(val):
        return None
    if isinstance(val, pd.Timestamp):
        return val.date()
    if isinstance(val, dt.datetime):
        return val.date()
    return val


def _py_str(val) -> str | None:
    if val is None or pd.isna(val):
        return None
    return str(val)


def load_shipments(clean, dsn: str) -> None:
    """T9. Create the table if needed and upsert `clean` (re-running must not duplicate; older data never wins)."""
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(DDL)
            if clean is not None and len(clean) > 0:
                rows = [
                    (
                        str(r["shipment_id"]),
                        _py_str(r["customer_phone"]),
                        str(r["carrier_code"]),
                        str(r["origin_city"]),
                        str(r["dest_city"]),
                        _py_dt(r["created_at"]),
                        _py_date(r["promised_date"]),
                        float(r["weight_kg"]),
                        r["cost"] if isinstance(r["cost"], Decimal) else Decimal(str(r["cost"])),
                        str(r["currency"]),
                        str(r["status"]),
                        _py_dt(r["updated_at"]),
                    )
                    for r in clean.to_dict("records")
                ]
                cur.executemany(_UPSERT_SQL, rows)
        conn.commit()
