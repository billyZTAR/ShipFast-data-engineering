"""T1–T3: parsing helpers. Rules: TASKS.md and DATASET.md."""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation

TASHKENT_TZ = dt.timezone(dt.timedelta(hours=5))
_EMPTY_TOKENS = {"", "-", "n/a", "na", "null", "none"}
_CURRENCY_RE = re.compile(r"(?i)(?:so'm|som|uzs|usd|kzt|\$)")
_WHITESPACE_RE = re.compile(r"[\s\u00a0\u202f\u2009]+")
_THOUSANDS_DOT_RE = re.compile(r"^\d{1,3}(?:\.\d{3})*$")
_THOUSANDS_COMMA_RE = re.compile(r"^\d{1,3}(?:,\d{3})*$")


def _is_empty(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().casefold() in _EMPTY_TOKENS
    return False


def parse_amount(value) -> Decimal | None:
    """T1. A money string (or int/Decimal) -> Decimal with exactly 2 decimals, None if empty, ValueError if invalid."""
    if _is_empty(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"Invalid amount: {value!r}")
    if isinstance(value, int):
        return Decimal(value).quantize(Decimal("0.01"))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Invalid amount: {value!r}")
        norm = value.normalize()
        if isinstance(norm.as_tuple().exponent, int) and norm.as_tuple().exponent < -2:
            raise ValueError(f"More than 2 decimal places: {value!r}")
        return value.quantize(Decimal("0.01"))
    if not isinstance(value, str):
        raise ValueError(f"Invalid amount type: {type(value).__name__}")

    s = _CURRENCY_RE.sub("", value)
    s = _WHITESPACE_RE.sub("", s)
    if not s:
        raise ValueError(f"Invalid amount: {value!r}")

    sign = ""
    if s[0] == "-":
        sign = "-"
        s = s[1:]
    if not s:
        raise ValueError(f"Invalid amount: {value!r}")

    has_dot = "." in s
    has_comma = "," in s

    if has_dot and has_comma:
        last_dot = s.rfind(".")
        last_comma = s.rfind(",")
        if last_dot > last_comma:
            dec_sep, thou_sep = ".", ","
        else:
            dec_sep, thou_sep = ",", "."
        int_part, dec_part = s.rsplit(dec_sep, 1)
        if dec_sep in int_part or not re.fullmatch(r"\d{1,2}", dec_part):
            raise ValueError(f"Invalid amount: {value!r}")
        thou_re = _THOUSANDS_COMMA_RE if thou_sep == "," else _THOUSANDS_DOT_RE
        if not thou_re.fullmatch(int_part):
            raise ValueError(f"Invalid amount grouping: {value!r}")
        normalized = sign + int_part.replace(thou_sep, "") + "." + dec_part
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        count = s.count(sep)
        if count == 1:
            int_part, frac_part = s.split(sep)
            if re.fullmatch(r"\d+", int_part) and re.fullmatch(r"\d{1,2}", frac_part):
                normalized = sign + int_part + "." + frac_part
            elif re.fullmatch(r"\d{1,3}", int_part) and re.fullmatch(r"\d{3}", frac_part):
                normalized = sign + int_part + frac_part
            else:
                raise ValueError(f"Invalid amount: {value!r}")
        else:
            thou_re = _THOUSANDS_COMMA_RE if sep == "," else _THOUSANDS_DOT_RE
            if not thou_re.fullmatch(s):
                raise ValueError(f"Invalid amount grouping: {value!r}")
            normalized = sign + s.replace(sep, "")
    else:
        if not re.fullmatch(r"\d+", s):
            raise ValueError(f"Invalid amount: {value!r}")
        normalized = sign + s

    try:
        return Decimal(normalized).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid amount: {value!r}") from exc


_LOCAL_DT_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
)

_TZ_SUFFIX_RE = re.compile(r"(?:Z|[+-]\d{2}:?\d{2})$")


def parse_datetime(value) -> dt.datetime | None:
    """T2. Any supported timestamp -> NAIVE datetime in Tashkent local time (UTC+5). None if empty."""
    if _is_empty(value):
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            return value.astimezone(TASHKENT_TZ).replace(tzinfo=None)
        return value
    if not isinstance(value, str):
        raise ValueError(f"Invalid datetime: {value!r}")

    s = value.strip()
    if re.fullmatch(r"\d{9,11}", s):
        return dt.datetime.fromtimestamp(int(s), tz=dt.timezone.utc).astimezone(TASHKENT_TZ).replace(tzinfo=None)

    if _TZ_SUFFIX_RE.search(s):
        try:
            parsed = dt.datetime.fromisoformat(s)
        except ValueError as exc:
            raise ValueError(f"Invalid datetime: {value!r}") from exc
        if parsed.tzinfo is None:
            raise ValueError(f"Invalid datetime: {value!r}")
        return parsed.astimezone(TASHKENT_TZ).replace(tzinfo=None)

    for fmt in _LOCAL_DT_FORMATS:
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            continue

    raise ValueError(f"Invalid datetime: {value!r}")


_DATE_FORMATS = ("%Y-%m-%d", "%d.%m.%Y", "%m/%d/%Y")


def parse_date(value) -> dt.date | None:
    """T2. YYYY-MM-DD, DD.MM.YYYY or MM/DD/YYYY -> date. None if empty."""
    if _is_empty(value):
        return None
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return value
    if not isinstance(value, str):
        raise ValueError(f"Invalid date: {value!r}")

    s = value.strip()
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date: {value!r}")


_WEIGHT_RE = re.compile(r"^\s*([+-]?\d+(?:[.,]\d+)?)\s*(kg|g)?\s*$", re.IGNORECASE)


def parse_weight(value) -> float | None:
    """T3. '1.5', '1,5', '2.25 kg', '1500g' -> kilograms rounded to 3 decimals. None if empty."""
    if _is_empty(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"Invalid weight: {value!r}")
    if isinstance(value, (int, float, Decimal)):
        return round(float(value), 3)
    if not isinstance(value, str):
        raise ValueError(f"Invalid weight: {value!r}")

    m = _WEIGHT_RE.fullmatch(value)
    if not m:
        raise ValueError(f"Invalid weight: {value!r}")
    num = float(m.group(1).replace(",", "."))
    unit = (m.group(2) or "kg").lower()
    kg = num / 1000.0 if unit == "g" else num
    return round(kg, 3)


def normalize_phone(value) -> str | None:
    """T3. Any Uzbek phone spelling -> '+998XXXXXXXXX', or None if it isn't a valid Uzbek number."""
    if _is_empty(value):
        return None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) == 12 and digits.startswith("998"):
        return f"+{digits}"
    if len(digits) == 9:
        return f"+998{digits}"
    if len(digits) == 10 and digits.startswith("8"):
        return f"+998{digits[1:]}"
    return None
