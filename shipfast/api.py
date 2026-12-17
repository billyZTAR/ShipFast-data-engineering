"""T7: client for the ShipFast partner API (mock_api/server.py)."""
from __future__ import annotations

import datetime as dt
import time

import requests

_RETRY_STATUSES = {429, 500, 502, 503, 504}


class ApiError(Exception):
    """Raised for API failures. `status` is the HTTP status code, or None for a timeout/connection error."""

    def __init__(self, status, message=""):
        super().__init__(f"API error {status}: {message}")
        self.status = status


class ApiClient:
    def __init__(self, base_url, api_key, timeout=2.0, max_retries=4, backoff=0.5, sleep=time.sleep):
        """Keep every argument. Always wait with self.sleep (never time.sleep directly): tests replace it."""
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.sleep = sleep
        self.session = requests.Session()
        self.session.headers.update({"X-API-Key": api_key})
        self._rates_cache: dict[dt.date, dict[str, float]] = {}

    def get_json(self, path, params=None):
        """GET base_url + path with retries. Returns the parsed JSON body."""
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {"X-API-Key": self.api_key}

        for attempt in range(self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt < self.max_retries:
                    self.sleep(self.backoff * (2 ** attempt))
                    continue
                raise ApiError(None, str(exc)) from exc

            if resp.status_code == 200:
                return resp.json()

            if resp.status_code in _RETRY_STATUSES:
                if attempt < self.max_retries:
                    retry_after = resp.headers.get("Retry-After")
                    if retry_after is not None:
                        try:
                            wait_seconds = float(retry_after)
                        except ValueError:
                            wait_seconds = self.backoff * (2 ** attempt)
                    else:
                        wait_seconds = self.backoff * (2 ** attempt)
                    self.sleep(wait_seconds)
                    continue
                raise ApiError(resp.status_code, resp.text)

            raise ApiError(resp.status_code, resp.text)

        raise ApiError(None, "Exhausted retries")

    def get_rates(self, day: dt.date) -> dict:
        """Rates for `day` (or the closest earlier day that has rates, at most 7 days back). Cached."""
        if day in self._rates_cache:
            return self._rates_cache[day]

        for offset in range(8):
            candidate = day - dt.timedelta(days=offset)
            if candidate in self._rates_cache:
                rates = self._rates_cache[candidate]
                self._rates_cache[day] = rates
                return rates
            try:
                data = self.get_json("/rates", params={"date": candidate.isoformat()})
            except ApiError as exc:
                if exc.status == 404:
                    continue
                raise
            rates = data["rates"]
            self._rates_cache[candidate] = rates
            self._rates_cache[day] = rates
            return rates

        raise ApiError(404, f"No rates found for {day} or previous 7 days")

    def get_rate(self, day: dt.date, currency: str) -> float:
        """Units of `currency` per 1 USD on `day`. USD is always 1.0 (no request)."""
        curr = currency.strip().upper()
        if curr == "USD":
            return 1.0
        rates = self.get_rates(day)
        return float(rates[curr])

    def get_all_customers(self) -> list:
        """Every customer, following next_page until it is null."""
        customers: list = []
        page = 1
        while page is not None:
            data = self.get_json("/customers", params={"page": page})
            customers.extend(data.get("items", []))
            page = data.get("next_page")
        return customers
