#!/usr/bin/env python3
"""DPA product feed validator and Pixel/CAPI Catalog Match Rate QA (stdlib only)."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qsl, unquote, urlsplit
import xml.etree.ElementTree as ET

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _cli import SCHEMA_VERSION, configure_stdout, emit_json, is_public_host

REQUIRED_FIELDS = (
    "id",
    "title",
    "description",
    "availability",
    "condition",
    "price",
    "link",
    "image_link",
)
IDENTIFIER_FIELDS = ("brand", "gtin", "mpn")

AVAILABILITY_VALUES = frozenset({
    "in stock",
    "out of stock",
    "preorder",
    "available for order",
    "discontinued",
})

CONDITION_VALUES = frozenset({
    "new",
    "refurbished",
    "used",
})

# Active ISO 4217 currency codes.
ISO_4217_CURRENCIES = frozenset({
    "AED", "AFN", "ALL", "AMD", "ANG", "AOA", "ARS", "AUD", "AWG", "AZN",
    "BAM", "BBD", "BDT", "BGN", "BHD", "BIF", "BMD", "BND", "BOB", "BRL",
    "BSD", "BTN", "BWP", "BYN", "BZD", "CAD", "CDF", "CHF", "CLP", "CNY",
    "COP", "CRC", "CUP", "CVE", "CZK", "DJF", "DKK", "DOP", "DZD", "EGP",
    "ERN", "ETB", "EUR", "FJD", "FKP", "GBP", "GEL", "GHS", "GIP", "GMD",
    "GNF", "GTQ", "GYD", "HKD", "HNL", "HTG", "HUF", "IDR", "ILS", "INR",
    "IQD", "IRR", "ISK", "JMD", "JOD", "JPY", "KES", "KGS", "KHR", "KMF",
    "KPW", "KRW", "KWD", "KYD", "KZT", "LAK", "LBP", "LKR", "LRD", "LSL",
    "LYD", "MAD", "MDL", "MGA", "MKD", "MMK", "MNT", "MOP", "MRU", "MUR",
    "MVR", "MWK", "MXN", "MYR", "MZN", "NAD", "NGN", "NIO", "NOK", "NPR",
    "NZD", "OMR", "PAB", "PEN", "PGK", "PHP", "PKR", "PLN", "PYG", "QAR",
    "RON", "RSD", "RUB", "RWF", "SAR", "SBD", "SCR", "SDG", "SEK", "SGD",
    "SHP", "SLE", "SOS", "SRD", "SSP", "STN", "SVC", "SYP", "SZL", "THB",
    "TJS", "TMT", "TND", "TOP", "TRY", "TTD", "TWD", "TZS", "UAH", "UGX",
    "USD", "UYU", "UZS", "VES", "VND", "VUV", "WST", "XAF", "XCD", "XOF",
    "XPF", "YER", "ZAR", "ZMW", "ZWL",
})

FIELD_ALIASES = {
    "id": "id",
    "retailer_id": "id",
    "item_id": "id",
    "sku": "id",
    "title": "title",
    "name": "title",
    "description": "description",
    "availability": "availability",
    "condition": "condition",
    "price": "price",
    "sale_price": "sale_price",
    "link": "link",
    "url": "link",
    "image_link": "image_link",
    "image_url": "image_link",
    "additional_image_link": "additional_image_link",
    "brand": "brand",
    "gtin": "gtin",
    "mpn": "mpn",
    "item_group_id": "item_group_id",
}

SENSITIVE_URL_KEYS = frozenset({
    "access_token", "api_key", "apikey", "auth", "authorization",
    "celular", "cnpj", "cpf", "e-mail", "email", "jwt", "nome",
    "passwd", "password", "phone", "secret", "telefone", "token", "whatsapp",
})

_PRICE_CANONICAL_RE = re.compile(r"^(?P<amount>\d+(?:\.\d{1,2})?)\s+(?P<currency>[A-Z]{3})$")
_PRICE_LOWER_ISO_RE = re.compile(r"^(?P<amount>\d+(?:\.\d{1,2})?)\s+(?P<currency>[A-Za-z]{3})$")
_PRICE_COMMA_ISO_RE = re.compile(r"^(?P<amount>\d+(?:,\d{1,2}))\s+(?P<currency>[A-Za-z]{3})$")
_PRICE_NO_ISO_RE = re.compile(r"^(?:[R$€£¥]+\s*)?-?\d+(?:[.,]\d+)?(?:\s*[R$€£¥]+)?$")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.IGNORECASE)


class FeedFormatError(ValueError):
    """Raised when the product feed or observed IDs file cannot be read or parsed (exit 2)."""


def _local_tag(tag):
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1].strip().lower()
    if ":" in tag:
        return tag.rsplit(":", 1)[1].strip().lower()
    return tag.strip().lower()


def _canonical_field(name):
    cleaned = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")
    return FIELD_ALIASES.get(cleaned)


def _detect_delimiter(header_line, explicit_delimiter=None):
    if explicit_delimiter is not None:
        return explicit_delimiter
    counts = {
        "\t": header_line.count("\t"),
        ";": header_line.count(";"),
        ",": header_line.count(","),
    }
    if counts["\t"] > 0 and counts["\t"] >= max(counts[";"], counts[","]):
        return "\t"
    if counts[";"] > counts[","]:
        return ";"
    return ","


def detect_feed_format(path, text, input_format="auto"):
    if input_format != "auto":
        return input_format
    suffix = Path(path).suffix.lower()
    if suffix == ".xml":
        return "xml"
    stripped = text.lstrip()
    if stripped.startswith("<"):
        return "xml"
    if suffix == ".tsv":
        return "tsv"
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    if "\t" in first_line and first_line.count("\t") >= max(first_line.count(","), first_line.count(";")):
        return "tsv"
    return "csv"


def _parse_delimited_feed(text, feed_format, explicit_delimiter=None):
    lines = text.splitlines()
    first_non_empty = next((line for line in lines if line.strip()), "")
    if not first_non_empty:
        return []
    delimiter = "\t" if (feed_format == "tsv" and explicit_delimiter is None) else _detect_delimiter(
        first_non_empty, explicit_delimiter
    )
    try:
        reader = csv.reader(lines, delimiter=delimiter)
        raw_headers = next(reader, None)
        if not raw_headers:
            return []
        header_map = []
        seen_canonical = set()
        for idx, raw_name in enumerate(raw_headers):
            canonical = _canonical_field(raw_name)
            if canonical and canonical not in seen_canonical:
                header_map.append((idx, canonical))
                seen_canonical.add(canonical)
        items = []
        for line_no, raw_row in enumerate(reader, start=2):
            if not any(cell.strip() for cell in raw_row):
                continue
            record = {}
            row_len = len(raw_row)
            for idx, canonical in header_map:
                record[canonical] = raw_row[idx].strip() if idx < row_len else ""
            items.append((line_no, record))
    except csv.Error as exc:
        raise FeedFormatError(f"Malformed {feed_format.upper()} product feed: {exc}") from exc
    return items


def _extract_xml_item(element):
    record = {}
    atom_link_fallback = ""
    for child in element:
        tag = _local_tag(child.tag)
        canonical = _canonical_field(tag)
        if not canonical:
            continue
        text = (child.text or "").strip()
        if canonical == "link" and not text:
            href = (child.attrib.get("href") or "").strip()
            rel = (child.attrib.get("rel") or "").strip().lower()
            if href:
                if rel in ("", "alternate") and "link" not in record:
                    record["link"] = href
                elif not atom_link_fallback:
                    atom_link_fallback = href
            continue
        if text and canonical not in record:
            record[canonical] = text
    if "link" not in record and atom_link_fallback:
        record["link"] = atom_link_fallback
    return record


def _parse_xml_feed(text):
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise FeedFormatError(f"Malformed XML product feed: {exc}") from exc

    root_tag = _local_tag(root.tag)
    item_elements = []
    if root_tag == "rss":
        for child in root:
            if _local_tag(child.tag) == "channel":
                for node in child:
                    if _local_tag(node.tag) == "item":
                        item_elements.append(node)
    elif root_tag == "channel":
        item_elements = [node for node in root if _local_tag(node.tag) == "item"]
    elif root_tag == "feed":
        item_elements = [node for node in root if _local_tag(node.tag) == "entry"]
    elif root_tag in ("products", "listings", "catalog"):
        item_elements = [
            node for node in root if _local_tag(node.tag) in ("product", "listing", "item", "entry")
        ]
    else:
        item_elements = [
            node for node in root.iter() if _local_tag(node.tag) in ("item", "entry", "product", "listing")
        ]

    return [(idx, _extract_xml_item(elem)) for idx, elem in enumerate(item_elements, start=1)]


def load_feed(feed_path, *, input_format="auto", delimiter=None):
    try:
        text = Path(feed_path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise FeedFormatError(f"Could not read product feed as UTF-8: {exc}") from exc

    detected = detect_feed_format(feed_path, text, input_format=input_format)
    if detected == "xml":
        items = _parse_xml_feed(text)
    elif detected in ("csv", "tsv"):
        items = _parse_delimited_feed(text, detected, explicit_delimiter=delimiter)
    else:
        raise FeedFormatError(f"Unsupported feed format: {detected}")
    return detected, items


def load_observed_content_ids(path):
    """Load Pixel/CAPI observed content_ids from JSON, CSV/TSV, or newline text."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise FeedFormatError(f"Could not read observed content_ids file: {exc}") from exc

    stripped = text.strip()
    if not stripped:
        return []

    suffix = Path(path).suffix.lower()
    if suffix == ".json" or stripped[0] in "[{":
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise FeedFormatError(f"Malformed JSON in observed content_ids file: {exc}") from exc
        if isinstance(parsed, dict):
            for key in ("content_ids", "observed_content_ids", "ids"):
                if isinstance(parsed.get(key), list):
                    parsed = parsed[key]
                    break
            else:
                raise FeedFormatError(
                    "Observed content_ids JSON object must contain a list under 'content_ids', 'observed_content_ids', or 'ids'."
                )
        if not isinstance(parsed, list):
            raise FeedFormatError("Observed content_ids JSON must be a list of product IDs.")
        ids = []
        for entry in parsed:
            if isinstance(entry, dict):
                val = entry.get("content_id") or entry.get("id") or ""
            else:
                val = entry
            sval = str(val).strip()
            if sval:
                ids.append(sval)
        return ids

    lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        return []

    if suffix in (".csv", ".tsv") or any(sep in lines[0] for sep in (",", ";", "\t")):
        delim = _detect_delimiter(lines[0])
        reader = csv.reader(lines, delimiter=delim)
        first_row = next(reader, [])
        lowered = [cell.strip().lower() for cell in first_row]
        id_col = None
        for idx, name in enumerate(lowered):
            if name in ("content_id", "content_ids", "id", "retailer_id", "sku", "item_id"):
                id_col = idx
                break
        ids = []
        if id_col is None:
            id_col = 0
            if first_row and first_row[0].strip():
                ids.append(first_row[0].strip())
        for row in reader:
            if id_col < len(row):
                val = row[id_col].strip()
                if val:
                    ids.append(val)
        return ids

    return [line.strip() for line in lines if line.strip()]


def validate_price(raw_price):
    """Validate Meta/Google catalog price format `<positive_amount> <ISO3>`."""
    text = raw_price.strip()
    match = _PRICE_CANONICAL_RE.fullmatch(text)
    if match:
        amount = float(match.group("amount"))
        currency = match.group("currency")
        if amount <= 0:
            return None, None, "invalid_price_non_positive", "Price amount must be greater than zero."
        if currency not in ISO_4217_CURRENCIES:
            return None, None, "invalid_price_currency", f"Unrecognized ISO 4217 currency code '{currency}'."
        return amount, currency, None, None

    if _PRICE_COMMA_ISO_RE.fullmatch(text):
        return (
            None,
            None,
            "invalid_price_decimal_comma",
            "Use dot decimal separator with uppercase ISO currency (e.g. '199.90 BRL').",
        )
    if _PRICE_LOWER_ISO_RE.fullmatch(text):
        return (
            None,
            None,
            "invalid_price_currency_case",
            "Use uppercase 3-letter ISO 4217 currency code (e.g. '199.90 BRL').",
        )
    if _PRICE_NO_ISO_RE.fullmatch(text):
        return (
            None,
            None,
            "invalid_price_missing_iso_currency",
            "Price is missing a 3-letter ISO 4217 currency code (use e.g. '199.90 BRL', not '199,90').",
        )
    return (
        None,
        None,
        "invalid_price_format",
        "Price must match '<amount> <ISO>' with dot decimal (e.g. '199.90 BRL').",
    )


def validate_url(raw_url, host_cache):
    """Validate public HTTP(S) URL with zero PII/credentials (no network calls)."""
    text = raw_url.strip()
    if "\\" in text or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return "error", "invalid_url_syntax", "URL contains whitespace, backslash, or control characters."
    try:
        parts = urlsplit(text)
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        return "error", "invalid_url_syntax", "URL host or port could not be parsed."

    if parts.scheme not in ("http", "https") or not hostname:
        return "error", "invalid_url_scheme", "URL must use http:// or https:// with a valid hostname."
    if parts.username is not None or parts.password is not None:
        return "error", "url_contains_credentials", "Remove embedded username/password credentials from URL."
    if port is not None and not (1 <= port <= 65535):
        return "error", "invalid_url_port", "URL port must be between 1 and 65535."

    is_pub = host_cache.get(hostname)
    if is_pub is None:
        is_pub = is_public_host(hostname)
        host_cache[hostname] = is_pub
    if not is_pub:
        return "error", "non_public_url", "URL host must be a public domain or public IP (no localhost or private IPs)."

    decoded_target = unquote(f"{parts.path}?{parts.query}#{parts.fragment}")
    if _EMAIL_RE.search(decoded_target):
        return "error", "url_contains_pii", "URL appears to contain an email address; remove personal data."

    if parts.query:
        for key, _val in parse_qsl(parts.query, keep_blank_values=True):
            if key.casefold() in SENSITIVE_URL_KEYS:
                return (
                    "error",
                    "url_contains_pii_or_secret",
                    f"URL query parameter '{key}' is a personal data or credential key; remove it.",
                )

    if parts.scheme == "http":
        return "warning", "non_https_url", "Prefer https:// over http:// for product and image URLs."
    return None, None, None


def inspect_catalog(
    feed_path,
    *,
    input_format="auto",
    delimiter=None,
    observed_content_ids_path=None,
    max_out_of_stock_rate=0.20,
    min_match_rate=0.90,
    max_issues=200,
):
    """Inspect a DPA product feed and compute optional Pixel/CAPI catalog match rate."""
    if not (0.0 <= max_out_of_stock_rate <= 1.0):
        raise FeedFormatError("--max-out-of-stock-rate must be between 0.0 and 1.0.")
    if not (0.0 <= min_match_rate <= 1.0):
        raise FeedFormatError("--min-match-rate must be between 0.0 and 1.0.")
    if max_issues < 0:
        raise FeedFormatError("--max-issues must be >= 0.")

    feed_format, items = load_feed(feed_path, input_format=input_format, delimiter=delimiter)

    observed_ids = None
    if observed_content_ids_path is not None:
        observed_ids = load_observed_content_ids(observed_content_ids_path)

    issues = []
    issue_counts = Counter()
    error_count = 0
    warning_count = 0
    items_with_errors = 0

    availability_counts = Counter()
    currency_counts = Counter()
    seen_ids = set()
    duplicate_ids = []
    duplicate_id_set = set()
    catalog_availability_by_id = {}
    host_cache = {}

    def record_issue(severity, item_ref, item_id, field, code, detail):
        nonlocal error_count, warning_count
        if severity == "error":
            error_count += 1
        else:
            warning_count += 1
        issue_counts[code] += 1
        if len(issues) < max_issues:
            issues.append({
                "severity": severity,
                "location": item_ref,
                "id": item_id or None,
                "field": field,
                "code": code,
                "detail": detail,
            })

    for loc, rec in items:
        item_had_error = False
        item_id = rec.get("id", "").strip()

        for req_field in REQUIRED_FIELDS:
            if not rec.get(req_field, "").strip():
                record_issue("error", loc, item_id, req_field, "missing_required_field", f"Required field '{req_field}' is missing or empty.")
                item_had_error = True

        if not any(rec.get(f, "").strip() for f in IDENTIFIER_FIELDS):
            record_issue(
                "error",
                loc,
                item_id,
                "brand/gtin/mpn",
                "missing_brand_or_gtin_mpn",
                "Provide at least one product identifier: 'brand', 'gtin', or 'mpn'.",
            )
            item_had_error = True

        if item_id:
            if item_id in seen_ids:
                record_issue("error", loc, item_id, "id", "duplicate_id", f"Duplicate product id '{item_id}'.")
                item_had_error = True
                if item_id not in duplicate_id_set:
                    duplicate_id_set.add(item_id)
                    duplicate_ids.append(item_id)
            else:
                seen_ids.add(item_id)

        avail_raw = rec.get("availability", "").strip()
        avail_norm = avail_raw.lower()
        if avail_raw:
            if avail_norm in AVAILABILITY_VALUES:
                availability_counts[avail_norm] += 1
                if item_id and item_id not in catalog_availability_by_id:
                    catalog_availability_by_id[item_id] = avail_norm
            else:
                hint = ""
                if avail_norm.replace("_", " ") in AVAILABILITY_VALUES:
                    hint = f" Use '{avail_norm.replace('_', ' ')}' with spaces."
                record_issue(
                    "error",
                    loc,
                    item_id,
                    "availability",
                    "invalid_availability",
                    f"Availability '{avail_raw}' is not in {sorted(AVAILABILITY_VALUES)}.{hint}",
                )
                availability_counts["invalid"] += 1
                item_had_error = True
        else:
            availability_counts["missing"] += 1

        cond_raw = rec.get("condition", "").strip()
        if cond_raw and cond_raw.lower() not in CONDITION_VALUES:
            record_issue(
                "error",
                loc,
                item_id,
                "condition",
                "invalid_condition",
                f"Condition '{cond_raw}' must be one of {sorted(CONDITION_VALUES)}.",
            )
            item_had_error = True

        price_raw = rec.get("price", "").strip()
        price_amount = None
        price_currency = None
        if price_raw:
            price_amount, price_currency, p_code, p_detail = validate_price(price_raw)
            if p_code:
                record_issue("error", loc, item_id, "price", p_code, p_detail)
                item_had_error = True
            else:
                currency_counts[price_currency] += 1

        sale_price_raw = rec.get("sale_price", "").strip()
        if sale_price_raw:
            sp_amount, sp_currency, sp_code, sp_detail = validate_price(sale_price_raw)
            if sp_code:
                record_issue("error", loc, item_id, "sale_price", sp_code, sp_detail)
                item_had_error = True
            elif price_amount is not None:
                if sp_currency != price_currency:
                    record_issue(
                        "error",
                        loc,
                        item_id,
                        "sale_price",
                        "sale_price_currency_mismatch",
                        "sale_price currency does not match price currency.",
                    )
                    item_had_error = True
                elif sp_amount >= price_amount:
                    record_issue(
                        "warning",
                        loc,
                        item_id,
                        "sale_price",
                        "sale_price_not_lower",
                        "sale_price should be strictly lower than price.",
                    )

        for url_field in ("link", "image_link"):
            url_val = rec.get(url_field, "").strip()
            if url_val:
                u_sev, u_code, u_detail = validate_url(url_val, host_cache)
                if u_code:
                    record_issue(u_sev, loc, item_id, url_field, u_code, u_detail)
                    if u_sev == "error":
                        item_had_error = True

        title_raw = rec.get("title", "").strip()
        if len(title_raw) > 200:
            record_issue(
                "warning",
                loc,
                item_id,
                "title",
                "title_too_long",
                f"Title length ({len(title_raw)} chars) exceeds Meta's 200-character catalog limit.",
            )

        if item_had_error:
            items_with_errors += 1

    total_items = len(items)
    out_of_stock_count = availability_counts.get("out of stock", 0)
    out_of_stock_rate = round(out_of_stock_count / total_items, 4) if total_items else 0.0

    alerts = []
    if total_items == 0:
        alerts.append({
            "severity": "high",
            "code": "empty_feed",
            "message": "Product feed contains 0 items.",
        })
    elif out_of_stock_rate > max_out_of_stock_rate:
        alerts.append({
            "severity": "high",
            "code": "high_out_of_stock_rate",
            "message": (
                f"Out-of-stock rate is {out_of_stock_rate * 100:.1f}% "
                f"({out_of_stock_count}/{total_items}), exceeding the {max_out_of_stock_rate * 100:.1f}% threshold."
            ),
            "value": out_of_stock_rate,
            "threshold": max_out_of_stock_rate,
        })

    if len(currency_counts) > 1:
        alerts.append({
            "severity": "medium",
            "code": "mixed_currencies",
            "message": f"Multiple ISO currencies found in feed: {', '.join(sorted(currency_counts))}.",
        })

    catalog_match = None
    if observed_ids is not None:
        total_observed = len(observed_ids)
        unique_observed_list = list(dict.fromkeys(observed_ids))
        matched_observed = sum(1 for cid in observed_ids if cid in seen_ids)
        unique_matched = sum(1 for cid in unique_observed_list if cid in seen_ids)
        unmatched_ids = sorted(cid for cid in unique_observed_list if cid not in seen_ids)
        matched_oos_ids = sorted(
            cid for cid in unique_observed_list if catalog_availability_by_id.get(cid) == "out of stock"
        )
        match_rate = round(matched_observed / total_observed, 4) if total_observed else None
        unique_match_rate = round(unique_matched / len(unique_observed_list), 4) if unique_observed_list else None

        catalog_match = {
            "total_observed": total_observed,
            "matched_observed": matched_observed,
            "match_rate": match_rate,
            "unique_observed": len(unique_observed_list),
            "unique_matched": unique_matched,
            "unique_match_rate": unique_match_rate,
            "min_match_rate_threshold": min_match_rate,
            "unmatched_count": len(unmatched_ids),
            "unmatched_ids": unmatched_ids,
            "matched_out_of_stock_ids": matched_oos_ids,
        }

        if total_observed == 0:
            alerts.append({
                "severity": "medium",
                "code": "no_observed_content_ids",
                "message": "Observed content_ids file contained 0 IDs; catalog match rate could not be computed.",
            })
        elif match_rate < min_match_rate:
            alerts.append({
                "severity": "high",
                "code": "low_catalog_match_rate",
                "message": (
                    f"Catalog Match Rate is {match_rate * 100:.1f}% "
                    f"({matched_observed}/{total_observed}), below the {min_match_rate * 100:.1f}% threshold."
                ),
                "value": match_rate,
                "threshold": min_match_rate,
                "unmatched_ids": unmatched_ids,
            })
        if matched_oos_ids:
            alerts.append({
                "severity": "medium",
                "code": "matched_ids_out_of_stock",
                "message": (
                    f"{len(matched_oos_ids)} observed Pixel/CAPI content_id(s) map to 'out of stock' SKUs."
                ),
                "ids": matched_oos_ids,
            })

    has_high_alert = any(a["severity"] == "high" for a in alerts)
    has_medium_alert = any(a["severity"] == "medium" for a in alerts)
    if error_count > 0 or has_high_alert:
        status = "fail"
    elif warning_count > 0 or has_medium_alert:
        status = "warn"
    else:
        status = "pass"

    total_issues = error_count + warning_count
    return {
        "version": SCHEMA_VERSION,
        "schema_version": SCHEMA_VERSION,
        "tool": "catalog_qa.py",
        "status": status,
        "feed_format": feed_format,
        "summary": {
            "total_items": total_items,
            "unique_ids": len(seen_ids),
            "duplicate_id_count": issue_counts.get("duplicate_id", 0),
            "duplicate_ids": duplicate_ids[:25],
            "valid_items": total_items - items_with_errors,
            "items_with_errors": items_with_errors,
            "error_count": error_count,
            "warning_count": warning_count,
            "out_of_stock_count": out_of_stock_count,
            "out_of_stock_rate": out_of_stock_rate,
            "max_out_of_stock_rate": max_out_of_stock_rate,
            "currencies": dict(sorted(currency_counts.items())),
        },
        "availability_breakdown": dict(sorted(availability_counts.items())),
        "catalog_match": catalog_match,
        "alerts": alerts,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issues_truncated": total_issues > len(issues),
        "issues": issues,
    }


def render_markdown(report):
    s = report["summary"]
    lines = [
        "# DPA Product Feed & Catalog QA",
        "",
        f"- **Status:** `{report['status'].upper()}`",
        f"- **Feed format:** `{report['feed_format']}`",
        f"- **Total items:** `{s['total_items']}` (unique IDs: `{s['unique_ids']}`, valid items: `{s['valid_items']}`)",
        f"- **Errors / Warnings:** `{s['error_count']}` error(s), `{s['warning_count']}` warning(s)",
        f"- **Out-of-stock rate:** `{s['out_of_stock_rate'] * 100:.1f}%` ({s['out_of_stock_count']}/{s['total_items']}; alert > `{s['max_out_of_stock_rate'] * 100:.1f}%`)",
    ]
    if s["currencies"]:
        cur_str = ", ".join(f"{code} ({cnt})" for code, cnt in s["currencies"].items())
        lines.append(f"- **Currencies observed:** {cur_str}")

    if report["availability_breakdown"]:
        lines.extend(["", "## Availability Breakdown", "| Availability | Count |", "|---|---:|"])
        for state, cnt in report["availability_breakdown"].items():
            lines.append(f"| `{state}` | {cnt} |")

    cm = report["catalog_match"]
    if cm is not None:
        rate_str = f"{cm['match_rate'] * 100:.1f}%" if cm["match_rate"] is not None else "n/a"
        lines.extend([
            "",
            "## Pixel/CAPI Catalog Match Rate",
            f"- **Match rate:** `{rate_str}` ({cm['matched_observed']}/{cm['total_observed']}; alert < `{cm['min_match_rate_threshold'] * 100:.1f}%`)",
            f"- **Unique observed IDs matched:** `{cm['unique_matched']}/{cm['unique_observed']}`",
        ])
        if cm["unmatched_ids"]:
            lines.append(f"- **Unmatched `content_ids` ({len(cm['unmatched_ids'])}):** " + ", ".join(f"`{cid}`" for cid in cm["unmatched_ids"][:25]))
        if cm["matched_out_of_stock_ids"]:
            lines.append(
                f"- **Observed IDs currently out of stock ({len(cm['matched_out_of_stock_ids'])}):** "
                + ", ".join(f"`{cid}`" for cid in cm["matched_out_of_stock_ids"][:25])
            )

    if report["alerts"]:
        lines.extend(["", "## Alerts"])
        for alert in report["alerts"]:
            lines.append(f"- **[{alert['severity'].upper()}]** `{alert['code']}`: {alert['message']}")

    if report["issues"]:
        lines.extend([
            "",
            "## Item Issues",
            "| Severity | Location | ID | Field | Code | Detail |",
            "|---|---|---|---|---|---|",
        ])
        for item in report["issues"]:
            lines.append(
                f"| `{item['severity']}` | {item['location']} | `{item['id'] or '—'}` | `{item['field']}` | `{item['code']}` | {item['detail']} |"
            )
        if report["issues_truncated"]:
            lines.append("")
            lines.append(f"_Issues output truncated to {len(report['issues'])} entries; see `issue_counts` in JSON for full totals._")

    return "\n".join(lines)


def _build_parser():
    parser = argparse.ArgumentParser(
        description="Validate Meta/Google Merchant DPA product feeds (CSV/TSV/XML) and compute Pixel/CAPI Catalog Match Rate."
    )
    parser.add_argument("--feed", required=True, type=Path, help="Local product feed file (.csv, .tsv, or .xml).")
    parser.add_argument("--input-format", choices=("auto", "csv", "tsv", "xml"), default="auto", help="Feed format (default: auto).")
    parser.add_argument("--delimiter", choices=(",", ";", "\t"), default=None, help="Explicit delimiter for CSV/TSV feeds.")
    parser.add_argument("--observed-content-ids", type=Path, default=None, help="Optional JSON, CSV, or newline file of Pixel/CAPI observed content_ids.")
    parser.add_argument("--max-out-of-stock-rate", type=float, default=0.20, help="Alert threshold for out-of-stock ratio (default: 0.20).")
    parser.add_argument("--min-match-rate", type=float, default=0.90, help="Alert threshold for Catalog Match Rate (default: 0.90).")
    parser.add_argument("--max-issues", type=int, default=200, help="Max detailed per-item issues to include (default: 200).")
    parser.add_argument("--format", choices=("md", "json"), default="md", help="Output format (default: md).")
    return parser


def main(argv=None):
    configure_stdout()
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        report = inspect_catalog(
            args.feed,
            input_format=args.input_format,
            delimiter=args.delimiter,
            observed_content_ids_path=args.observed_content_ids,
            max_out_of_stock_rate=args.max_out_of_stock_rate,
            min_match_rate=args.min_match_rate,
            max_issues=args.max_issues,
        )
    except FeedFormatError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(emit_json(report))
    else:
        print(render_markdown(report))
    return 1 if report["status"] == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
