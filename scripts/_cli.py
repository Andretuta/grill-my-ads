#!/usr/bin/env python3
"""Shared Python 3.9+ stdlib CLI, date/timezone, attribution, host, and JSON helpers."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import ipaddress
import json
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SCHEMA_VERSION = 1

_ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_ISO_DT_RE = re.compile(
    r"^(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})[Tt ]"
    r"(?P<hm>[0-9]{2}:[0-9]{2})(?::(?P<sec>[0-9]{2})(?:\.(?P<frac>[0-9]+))?)?"
    r"(?P<tz>[Zz]|[+-][0-9]{2}:?[0-9]{2})$"
)
_OFFSET_TZ_RE = re.compile(r"^(?P<sign>[+-])(?P<hours>[01][0-9]|2[0-3]):?(?P<minutes>[0-5][0-9])$")
_IANA_TZ_RE = re.compile(r"^[A-Za-z_]+(?:/[A-Za-z0-9_+.-]+)+$")
_IANA_REGIONS = frozenset({
    "Africa", "America", "Antarctica", "Arctic", "Asia", "Atlantic",
    "Australia", "Etc", "Europe", "Indian", "Pacific",
})
_HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.IGNORECASE)
_LOCAL_TLDS = frozenset({"localhost", "local", "internal", "localdomain", "intranet", "corp", "lan"})
_GLOBAL_V6 = ipaddress.ip_network("2000::/3")
_DISALLOWED_V6 = (
    ipaddress.ip_network("2001::/32"),      # Teredo
    ipaddress.ip_network("2002::/16"),      # 6to4
    ipaddress.ip_network("2001:db8::/32"),  # Documentation
)
_CGNAT_V4 = ipaddress.ip_network("100.64.0.0/10")

_VIEW_WINDOW_BREAK_DATE = date(2026, 1, 12)
_ENGAGE_THROUGH_BREAK_DATE = date(2026, 3, 1)


def configure_stdout():
    """Safely switch stdout to UTF-8 when supported by the stream."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def parse_iso_date(value, label="date"):
    """Strictly parse a YYYY-MM-DD calendar date."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a valid YYYY-MM-DD date")
    text = value.strip()
    if _ISO_DATE_RE.fullmatch(text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
    raise ValueError(f"{label} must be a valid YYYY-MM-DD date")


def parse_iso_datetime(value):
    """Parse an offset-aware ISO-8601 datetime safely on Python 3.9+.

    Accepts Z/z, ±HHMM (Meta Graph API style), ±HH:MM, and arbitrary fractional
    second lengths (truncated to microseconds). Rejects naive datetimes.
    """
    if not isinstance(value, str):
        raise ValueError("datetime must be an ISO string with an explicit UTC offset")
    text = value.strip()
    match = _ISO_DT_RE.fullmatch(text)
    if not match:
        raise ValueError("datetime must be an ISO string with an explicit UTC offset")
    date_part = match.group("date")
    hm_part = match.group("hm")
    sec_part = match.group("sec")
    frac_part = match.group("frac")
    tz_part = match.group("tz")

    if sec_part is not None:
        if frac_part is not None:
            micro = (frac_part + "000000")[:6]
            time_part = f"{hm_part}:{sec_part}.{micro}"
        else:
            time_part = f"{hm_part}:{sec_part}"
    else:
        time_part = hm_part

    if tz_part in ("Z", "z"):
        tz_norm = "+00:00"
    elif ":" not in tz_part:
        tz_norm = f"{tz_part[:3]}:{tz_part[3:]}"
    else:
        tz_norm = tz_part

    try:
        parsed = datetime.fromisoformat(f"{date_part}T{time_part}{tz_norm}")
    except ValueError as exc:
        raise ValueError(f"invalid ISO datetime: {value!r}") from exc
    if parsed.utcoffset() is None:
        raise ValueError("datetime must include an explicit UTC offset")
    return parsed


def _tzdata_present():
    try:
        ZoneInfo("America/New_York")
        return True
    except (ZoneInfoNotFoundError, KeyError, OSError):
        return False


def local_date_with_warning(timestamp_str, tz_name):
    """Convert an aware ISO timestamp into `tz_name` and return `(date, warning_or_None)`.

    Supports UTC, ±HH:MM / ±HHMM fixed offsets, and IANA timezone names.
    When running on a system without `tzdata` (common on Windows), valid IANA
    timezones fall back to the timestamp's own offset date with a non-None warning.
    """
    if isinstance(timestamp_str, datetime):
        if timestamp_str.utcoffset() is None:
            raise ValueError("datetime must include an explicit UTC offset")
        dt = timestamp_str
    else:
        dt = parse_iso_datetime(timestamp_str)

    if not isinstance(tz_name, str) or not tz_name.strip():
        raise ValueError("timezone must be UTC, an IANA-style name or a ±HH:MM offset")
    tz_text = tz_name.strip()

    if tz_text in ("UTC", "Etc/UTC", "GMT"):
        return dt.astimezone(timezone.utc).date(), None

    offset_match = _OFFSET_TZ_RE.fullmatch(tz_text)
    if offset_match:
        sign = 1 if offset_match.group("sign") == "+" else -1
        hours = int(offset_match.group("hours"))
        minutes = int(offset_match.group("minutes"))
        tz_obj = timezone(timedelta(hours=sign * hours, minutes=sign * minutes))
        return dt.astimezone(tz_obj).date(), None

    if not _IANA_TZ_RE.fullmatch(tz_text):
        raise ValueError("timezone must be UTC, an IANA-style name or a ±HH:MM offset")

    region = tz_text.split("/", 1)[0]
    if region not in _IANA_REGIONS:
        raise ValueError(f"unknown IANA timezone: {tz_text}")

    try:
        tz_obj = ZoneInfo(tz_text)
        return dt.astimezone(tz_obj).date(), None
    except (ZoneInfoNotFoundError, KeyError, OSError) as exc:
        if _tzdata_present():
            raise ValueError(f"unknown IANA timezone: {tz_text}") from exc
        warning = (
            f"IANA timezone database (tzdata) is unavailable locally; could not convert "
            f"timestamp to {tz_text!r} and fell back to the timestamp's own offset date."
        )
        return dt.date(), warning


def local_date(timestamp_str, tz_name):
    """Convert an aware ISO timestamp into `tz_name` and return its calendar date."""
    converted, _warning = local_date_with_warning(timestamp_str, tz_name)
    return converted


def mature_after(period_end, lag_days):
    """Return the first calendar date after `lag_days` full calendar days past `period_end`."""
    end_date = parse_iso_date(period_end, "period_end")
    if isinstance(lag_days, bool) or not isinstance(lag_days, int) or lag_days < 0:
        raise ValueError("lag_days must be a nonnegative integer")
    return end_date + timedelta(days=lag_days + 1)


def check_attribution_window(window, period_start=None, period_end=None,
                             other_start=None, other_end=None):
    """Return attribution methodology warnings for deprecated windows or 2026 breaks."""
    warnings = []
    normalized = str(window or "").strip().lower()
    if normalized:
        if "7d_view" in normalized or "28d_view" in normalized:
            warnings.append(
                f"Attribution window {window!r} uses a view window deprecated by Meta on "
                "2026-01-12 (7d_view and 28d_view were removed from Insights API; use 1d_view)."
            )

    dates = []
    for label, value in (
        ("period_start", period_start),
        ("period_end", period_end),
        ("other_start", other_start),
        ("other_end", other_end),
    ):
        if value is not None and value != "":
            dates.append(parse_iso_date(value, label))

    if len(dates) >= 2:
        earliest, latest = min(dates), max(dates)
        if earliest < _VIEW_WINDOW_BREAK_DATE <= latest:
            warnings.append(
                "Date range crosses 2026-01-12, when Meta removed 7d_view and 28d_view "
                "attribution windows from Insights API; verify view-through comparability."
            )
        if earliest < _ENGAGE_THROUGH_BREAK_DATE <= latest:
            warnings.append(
                "Date range crosses 2026-03-01, when Meta separated Click-Through (link clicks "
                "only) from Engage-Through 1d (social interactions and video views >= 5s, "
                "reduced from 10s); apparent 15%-40% shifts may reflect methodology changes."
            )

    return list(dict.fromkeys(warnings))


def is_public_host(hostname):
    """Return True only for syntactically valid, publicly routable hosts or public IP literals."""
    if not isinstance(hostname, str):
        return False
    raw = hostname.strip()
    if not raw or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return False

    ip_candidate = raw[1:-1] if raw.startswith("[") and raw.endswith("]") else raw
    try:
        ip = ipaddress.ip_address(ip_candidate)
    except ValueError:
        ip = None

    if ip is not None:
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if (
            not ip.is_global
            or ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return False
        if ip.version == 4 and ip in _CGNAT_V4:
            return False
        if ip.version == 6 and (
            ip not in _GLOBAL_V6 or any(ip in net for net in _DISALLOWED_V6)
        ):
            return False
        return True

    stripped = raw[:-1] if raw.endswith(".") else raw
    if not stripped or stripped.startswith(".") or ".." in stripped:
        return False
    try:
        ascii_host = stripped.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return False
    if len(ascii_host) > 253:
        return False
    labels = ascii_host.split(".")
    if len(labels) < 2:
        return False
    if any(not _HOST_LABEL_RE.fullmatch(label) for label in labels):
        return False
    tld = labels[-1]
    if tld.isdigit():
        return False
    if tld in _LOCAL_TLDS or ascii_host.endswith(".home.arpa"):
        return False
    return True


def _json_default(obj):
    if isinstance(obj, Decimal):
        if not obj.is_finite():
            raise ValueError("JSON numbers must be finite")
        return format(obj, "f")
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, (set, frozenset)):
        return sorted(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def emit_json(data, *, indent=2):
    """Serialize data as UTF-8-friendly strict JSON (no NaN/Infinity)."""
    return json.dumps(data, indent=indent, ensure_ascii=False, allow_nan=False, default=_json_default)
