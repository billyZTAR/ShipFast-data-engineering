"""Comprehensive tests for T1–T10."""
from __future__ import annotations

import datetime as dt
import json
import threading
from decimal import Decimal

import pandas as pd
import pytest

from mock_api.server import make_server
from shipfast.api import ApiClient, ApiError
from shipfast.cleaning import clean_shipments, load_reference
from shipfast.events import delivery_metrics, read_events
from shipfast.parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight
from shipfast.report import carrier_report


def test_parse_amount_edge_cases():
    assert parse_amount(None) is None
    assert parse_amount("  ") is None
    assert parse_amount("-") is None
    assert parse_amount("n/a") is None
    assert parse_amount("NULL") is None
    assert parse_amount(42) == Decimal("42.00")
    assert parse_amount(Decimal("12.5")) == Decimal("12.50")
    assert parse_amount("125\u00a0000 so'm") == Decimal("125000.00")
    assert parse_amount("-1.250,50 UZS") == Decimal("-1250.50")
    assert parse_amount("1,250.50") == Decimal("1250.50")
    assert parse_amount("12,5") == Decimal("12.50")
    assert parse_amount("1.250.000") == Decimal("1250000.00")
    with pytest.raises(ValueError):
        parse_amount("12.3456")
    with pytest.raises(ValueError):
        parse_amount(Decimal("1.234"))
    with pytest.raises(ValueError):
        parse_amount("12,34,567")
    with pytest.raises(ValueError):
        parse_amount(True)


def test_parse_datetime_and_date_edge_cases():
    assert parse_datetime("") is None
    assert parse_datetime("2026-11-03 14:22:05") == dt.datetime(2026, 11, 3, 14, 22, 5)
    assert parse_datetime("11/05/2026 08:30") == dt.datetime(2026, 11, 5, 8, 30)
    assert parse_datetime("2026-11-03T12:00:00+03:00") == dt.datetime(2026, 11, 3, 14, 0, 0)
    assert parse_datetime("1793697725") == dt.datetime(2026, 11, 3, 14, 22, 5)
    with pytest.raises(ValueError):
        parse_datetime("2026-11-03")
    with pytest.raises(ValueError):
        parse_datetime("31.11.2026 10:00")
    assert parse_date("") is None
    assert parse_date("2026-11-05") == dt.date(2026, 11, 5)
    assert parse_date("05.11.2026") == dt.date(2026, 11, 5)
    with pytest.raises(ValueError):
        parse_date("31.02.2026")


def test_parse_weight_and_phone():
    assert parse_weight("1,5 kg") == 1.5
    assert parse_weight("0.7KG") == 0.7
    assert parse_weight("1500g") == 1.5
    assert parse_weight("  ") is None
    with pytest.raises(ValueError):
        parse_weight("10 lbs")
    assert normalize_phone("+998 90 123 45 67") == "+998901234567"
    assert normalize_phone("8 90 123-45-67") == "+998901234567"
    assert normalize_phone("12345") is None


def test_clean_shipments_dedup_and_reject_order():
    carriers = [{"code": "SWF", "name": "Swift"}]
    cities = {"Tashkent": ["toshkent"], "Bukhara": ["buxoro"]}
    raw = pd.DataFrame([
        {
            "shipment_id": "", "customer_phone": "", "carrier_code": "SWF",
            "origin_city": "Tashkent", "dest_city": "Bukhara",
            "created_at": "2026-11-01 10:00", "promised_date": "",
            "weight_kg": "1", "cost": "10", "currency": "USD",
            "status": "created", "updated_at": "2026-11-01 10:00:00",
        },
        {
            "shipment_id": "SF-1", "customer_phone": "901234567", "carrier_code": "swf",
            "origin_city": "toshkent", "dest_city": "buxoro",
            "created_at": "2026-11-01 10:00", "promised_date": "",
            "weight_kg": "1", "cost": "10", "currency": "usd",
            "status": "Canceled", "updated_at": "2026-11-01 10:00:00",
        },
        {
            "shipment_id": "SF-1", "customer_phone": "901234567", "carrier_code": "swf",
            "origin_city": "toshkent", "dest_city": "buxoro",
            "created_at": "2026-11-01 10:00", "promised_date": "2026-11-03",
            "weight_kg": "2.5", "cost": "20", "currency": "usd",
            "status": "In-Transit", "updated_at": "2026-11-01 10:00:00",
        },
        {
            "shipment_id": "SF-2", "customer_phone": "", "carrier_code": "BAD",
            "origin_city": "Nowhere", "dest_city": "Bukhara",
            "created_at": "2026-11-01 10:00", "promised_date": "",
            "weight_kg": "0", "cost": "-5", "currency": "USD",
            "status": "bad", "updated_at": "2026-11-01 10:00:00",
        },
    ])
    clean, rejects = clean_shipments(raw, carriers, cities)
    assert list(clean["shipment_id"]) == ["SF-1"]
    assert clean.loc[0, "status"] == "in_transit"
    assert clean.loc[0, "carrier_code"] == "SWF"
    assert rejects.to_dict("records") == [
        {"row": 1, "shipment_id": "", "reason": "MISSING_ID"},
        {"row": 4, "shipment_id": "SF-2", "reason": "BAD_WEIGHT"},
    ]


def test_events_and_delivery_metrics(tmp_path):
    (tmp_path / "2026-11-01.jsonl").write_text(
        '\n'
        '{"event_id": "E1", "shipment_id": "SF-1", "type": "delivered", "ts": "2026-11-01T04:00:00+05:00"}\n'
        '{"event_id": "E2", "shipment_id": "SF-1", "type": "delivered", "ts": "2026-11-02T12:00:00+05:00"}\n'
        'not json\n'
        '{"event_id": "E1", "shipment_id": "SF-1", "type": "delivered", "ts": "2026-11-02T12:00:00+05:00"}\n',
        encoding="utf-8",
    )
    events, stats = read_events(tmp_path)
    assert stats == {"files": 1, "lines": 4, "bad_lines": 1, "duplicates": 1, "events": 2}

    clean = pd.DataFrame([
        {
            "shipment_id": "SF-1", "customer_phone": None, "carrier_code": "SWF",
            "origin_city": "Tashkent", "dest_city": "Bukhara",
            "created_at": dt.datetime(2026, 11, 1, 10, 0),
            "promised_date": dt.date(2026, 11, 2),
            "weight_kg": 1.0, "cost": Decimal("10.00"), "currency": "USD",
            "status": "in_transit", "updated_at": dt.datetime(2026, 11, 1, 10, 0),
        },
        {
            "shipment_id": "SF-2", "customer_phone": None, "carrier_code": "SWF",
            "origin_city": "Tashkent", "dest_city": "Bukhara",
            "created_at": dt.datetime(2026, 11, 1, 10, 0),
            "promised_date": dt.date(2026, 11, 2),
            "weight_kg": 1.0, "cost": Decimal("10.00"), "currency": "USD",
            "status": "cancelled", "updated_at": dt.datetime(2026, 11, 1, 10, 0),
        },
    ])
    metrics = delivery_metrics(clean, events)
    assert metrics.loc[0, "delivered_at"] == dt.datetime(2026, 11, 2, 12, 0)
    assert metrics.loc[0, "transit_hours"] == 26.0
    assert bool(metrics.loc[0, "on_time"]) is True
    assert pd.isna(metrics.loc[1, "delivered_at"])


def test_api_client_against_mock_server():
    srv = make_server(port=0, key="test-key", flaky=True, slow_seconds=0.3)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        sleeps: list[float] = []
        client = ApiClient(f"http://127.0.0.1:{port}", "test-key", timeout=0.15, max_retries=4, backoff=0.05, sleep=sleeps.append)
        # 2026-11-18 is a holiday (404), falls back to 2026-11-17
        rates = client.get_rates(dt.date(2026, 11, 18))
        assert "UZS" in rates
        # Cached: no new requests
        log_len = len(srv.state.log)
        assert client.get_rate(dt.date(2026, 11, 18), "USD") == 1.0
        assert client.get_rate(dt.date(2026, 11, 18), "UZS") == rates["UZS"]
        assert len(srv.state.log) == log_len

        customers = client.get_all_customers()
        assert len(customers) == 2500
        assert len(sleeps) > 0  # retries happened on 500/timeout

        with pytest.raises(ApiError) as exc_info:
            ApiClient(f"http://127.0.0.1:{port}", "wrong-key").get_json("/rates", {"date": "2026-11-03"})
        assert exc_info.value.status == 401
    finally:
        srv.shutdown()
        srv.server_close()


def test_carrier_report_excludes_cancelled():
    carriers = [{"code": "SWF", "name": "Swift"}, {"code": "EMPTY", "name": "Empty"}]
    clean = pd.DataFrame([
        {
            "shipment_id": "SF-1", "customer_phone": None, "carrier_code": "SWF",
            "origin_city": "Tashkent", "dest_city": "Bukhara",
            "created_at": dt.datetime(2026, 11, 1, 10, 0),
            "promised_date": dt.date(2026, 11, 2),
            "weight_kg": 1.0, "cost": Decimal("10.00"), "currency": "USD",
            "status": "delivered", "updated_at": dt.datetime(2026, 11, 1, 10, 0),
        },
        {
            "shipment_id": "SF-2", "customer_phone": None, "carrier_code": "SWF",
            "origin_city": "Tashkent", "dest_city": "Bukhara",
            "created_at": dt.datetime(2026, 11, 1, 10, 0),
            "promised_date": dt.date(2026, 11, 2),
            "weight_kg": 1.0, "cost": Decimal("999.00"), "currency": "USD",
            "status": "cancelled", "updated_at": dt.datetime(2026, 11, 1, 10, 0),
        },
    ])
    metrics = pd.DataFrame([
        {"shipment_id": "SF-1", "delivered_at": dt.datetime(2026, 11, 2, 10, 0), "transit_hours": 24.0, "on_time": True},
        {"shipment_id": "SF-2", "delivered_at": None, "transit_hours": None, "on_time": None},
    ])
    rep = carrier_report(clean, metrics, carriers, lambda d, c: 1.0)
    assert list(rep["carrier_code"]) == ["EMPTY", "SWF"]
    assert rep.loc[0, "revenue_usd"] == 0.0
    assert pd.isna(rep.loc[0, "on_time_rate"])
    assert rep.loc[1, "shipments"] == 1
    assert rep.loc[1, "revenue_usd"] == 10.0
