#!/usr/bin/env python3
"""LGPD Zero-PII local SHA-256 hasher for Meta Customer Lists and CAPI audiences."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import sys
import unicodedata

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _cli import SCHEMA_VERSION, configure_stdout, emit_json

LEGAL_BASES = ("consent", "legitimate_interest", "contract")

# Active ANATEL Brazilian DDD area codes.
BR_VALID_DDDS = frozenset({
    "11", "12", "13", "14", "15", "16", "17", "18", "19",
    "21", "22", "24", "27", "28",
    "31", "32", "33", "34", "35", "37", "38",
    "41", "42", "43", "44", "45", "46", "47", "48", "49",
    "51", "53", "54", "55",
    "61", "62", "63", "64", "65", "66", "67", "68", "69",
    "71", "73", "74", "75", "77", "79",
    "81", "82", "83", "84", "85", "86", "87", "88", "89",
    "91", "92", "93", "94", "95", "96", "97", "98", "99",
})

COUNTRY_CALLING_CODES = {
    "AR": "54",
    "BR": "55",
    "CA": "1",
    "CL": "56",
    "CO": "57",
    "DE": "49",
    "ES": "34",
    "FR": "33",
    "GB": "44",
    "IT": "39",
    "MX": "52",
    "PE": "51",
    "PT": "351",
    "UK": "44",
    "US": "1",
    "UY": "598",
}

# Canonical Meta Custom Audience schema order and EMQ priority tiers.
FIELD_SPEC = (
    ("email", "EMAIL", "high"),
    ("phone", "PHONE", "medium"),
    ("external_id", "EXTERN_ID", "medium"),
    ("fn", "FN", "low"),
    ("ln", "LN", "low"),
    ("ct", "CT", "low"),
    ("st", "ST", "low"),
    ("zp", "ZIP", "low"),
    ("country", "COUNTRY", "medium"),
)

EMQ_SIGNAL_NAMES = {
    "email": "email",
    "phone": "phone",
    "external_id": "external_id",
    "fn": "fn",
    "ln": "ln",
    "ct": "ct",
    "st": "st",
    "zp": "zip",
    "country": "country",
}

HEADER_ALIASES = {
    "email": "email",
    "em": "email",
    "e_mail": "email",
    "email_address": "email",
    "correo": "email",
    "phone": "phone",
    "ph": "phone",
    "telefone": "phone",
    "tel": "phone",
    "celular": "phone",
    "whatsapp": "phone",
    "mobile": "phone",
    "phone_number": "phone",
    "fn": "fn",
    "first_name": "fn",
    "firstname": "fn",
    "primeiro_nome": "fn",
    "nome": "fn",
    "ln": "ln",
    "last_name": "ln",
    "lastname": "ln",
    "sobrenome": "ln",
    "ct": "ct",
    "city": "ct",
    "cidade": "ct",
    "st": "st",
    "state": "st",
    "estado": "st",
    "uf": "st",
    "zp": "zp",
    "zip": "zp",
    "zipcode": "zp",
    "zip_code": "zp",
    "cep": "zp",
    "postal_code": "zp",
    "country": "country",
    "pais": "country",
    "external_id": "external_id",
    "extern_id": "external_id",
    "customer_id": "external_id",
    "user_id": "external_id",
    "crm_id": "external_id",
    "id_cliente": "external_id",
}

_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@.]+\.[^\s@]+$")
_EMAIL_SEARCH_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.IGNORECASE)
_CPF_SEARCH_RE = re.compile(r"(?:^|[^A-Za-z0-9])(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11})(?:$|[^A-Za-z0-9])")
_PHONE_SEARCH_RE = re.compile(
    r"(?:\+\d{1,3}[\s.-]?\(?\d{2,3}\)?[\s.-]?\d{4,5}[\s.-]?\d{4})"
    r"|(?:\(\d{2,3}\)\s*\d{4,5}[\s.-]?\d{4})"
    r"|(?:(?:^|[^A-Za-z0-9])\d{2}\s+9?\d{4}[\s.-]?\d{4}(?:$|[^A-Za-z0-9]))"
)
_ALPHA_ONLY_RE = re.compile(r"[^a-z]+")
_ALNUM_ONLY_RE = re.compile(r"[^a-z0-9]+")
_ASCII_LETTER_RE = re.compile(r"[A-Za-z]")
_NON_DIGIT_RE = re.compile(r"\D+")
_COUNTRY_RE = re.compile(r"^[a-z]{2}$")


class GovernanceError(ValueError):
    """Raised when LGPD/ANPD governance requirements are violated (exit 2)."""


class InputFormatError(ValueError):
    """Raised when local input files cannot be read or parsed safely (exit 2)."""


def strip_accents_ascii(text):
    """Fold Unicode text to lowercase ASCII with combining diacritics removed."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.encode("ascii", "ignore").decode("ascii").lower()


def _canonical_header(raw_header):
    folded = strip_accents_ascii(str(raw_header or "").strip())
    key = re.sub(r"[^a-z0-9]+", "_", folded).strip("_")
    return HEADER_ALIASES.get(key)


def sha256_hex(normalized_value):
    """Return lowercase SHA-256 hex digest of a normalized UTF-8 string."""
    return hashlib.sha256(normalized_value.encode("utf-8")).hexdigest()


def normalize_email(raw):
    """Normalize an email per Meta spec (`strip().lower()`). Never returns raw value in errors."""
    if raw is None:
        return None, None
    cleaned = raw.strip().lower()
    if not cleaned:
        return None, None
    if len(cleaned) > 254 or ".." in cleaned or not _EMAIL_RE.fullmatch(cleaned):
        return None, "invalid_email"
    return cleaned, None


def _validate_br_phone(digits_with_55):
    if not digits_with_55.startswith("55") or len(digits_with_55) not in (12, 13):
        return None, "invalid_phone_br"
    ddd = digits_with_55[2:4]
    local = digits_with_55[4:]
    if ddd not in BR_VALID_DDDS:
        return None, "invalid_phone_br_ddd"
    if len(local) == 9:
        if local[0] != "9":
            return None, "invalid_phone_br_mobile_prefix"
        return digits_with_55, None
    if len(local) == 8:
        if local[0] in "2345":
            return digits_with_55, None
        return None, "invalid_phone_br_missing_9th_digit"
    return None, "invalid_phone_br"


def normalize_phone(raw, default_country="BR"):
    """Normalize a phone number to digits-only E.164 (no '+') per Meta spec."""
    if raw is None:
        return None, None
    text = raw.strip()
    if not text:
        return None, None
    if _ASCII_LETTER_RE.search(text):
        return None, "invalid_phone"

    has_plus = text.startswith("+")
    digits = _NON_DIGIT_RE.sub("", text)
    if not digits:
        return None, "invalid_phone"

    country = (default_country or "").strip().upper()

    if country == "BR":
        if has_plus:
            if digits.startswith("55"):
                if len(digits) in (13, 14) and digits[2] == "0":
                    digits = "55" + digits[3:]
                return _validate_br_phone(digits)
            if 8 <= len(digits) <= 15 and digits[0] != "0":
                return digits, None
            return None, "invalid_phone_e164"

        if digits.startswith("00") and len(digits) > 11:
            intl = digits[2:]
            if intl.startswith("55"):
                if len(intl) in (13, 14) and intl[2] == "0":
                    intl = "55" + intl[3:]
                return _validate_br_phone(intl)
            if 8 <= len(intl) <= 15 and intl[0] != "0":
                return intl, None
            return None, "invalid_phone_e164"

        if digits.startswith("55"):
            if len(digits) in (13, 14) and digits[2] == "0":
                return _validate_br_phone("55" + digits[3:])
            if len(digits) in (12, 13):
                return _validate_br_phone(digits)

        national = digits
        if len(digits) in (11, 12) and digits[0] == "0" and digits[1] != "0":
            national = digits[1:]
        if len(national) in (10, 11):
            return _validate_br_phone("55" + national)
        return None, "invalid_phone_br"

    # Generic ISO country or explicit E.164 mode.
    if has_plus:
        if 8 <= len(digits) <= 15 and digits[0] != "0":
            return digits, None
        return None, "invalid_phone_e164"

    if digits.startswith("00") and len(digits) >= 10:
        intl = digits[2:]
        if 8 <= len(intl) <= 15 and intl[0] != "0":
            return intl, None
        return None, "invalid_phone_e164"

    calling_code = COUNTRY_CALLING_CODES.get(country)
    if calling_code:
        if digits.startswith(calling_code) and 8 <= len(digits) <= 15:
            return digits, None
        national = digits.lstrip("0")
        combined = calling_code + national
        if 8 <= len(combined) <= 15:
            return combined, None
        return None, "invalid_phone"

    if 8 <= len(digits) <= 15 and digits[0] != "0":
        return digits, None
    return None, "invalid_phone_e164"


def normalize_field(field, raw, default_country="BR"):
    """Normalize a single Meta customer-list field. Returns `(value_or_None, error_code_or_None)`."""
    if raw is None:
        return None, None
    if field == "email":
        return normalize_email(raw)
    if field == "phone":
        return normalize_phone(raw, default_country=default_country)

    text = raw.strip()
    if not text:
        return None, None

    folded = strip_accents_ascii(text)
    if field in ("fn", "ln", "ct", "st"):
        norm = _ALPHA_ONLY_RE.sub("", folded)
        if not norm:
            return None, f"invalid_{field}"
        return norm, None
    if field == "zp":
        norm = _ALNUM_ONLY_RE.sub("", folded)
        if len(norm) < 3 or len(norm) > 12:
            return None, "invalid_zip"
        return norm, None
    if field == "country":
        norm = _ALPHA_ONLY_RE.sub("", folded)
        if not _COUNTRY_RE.fullmatch(norm):
            return None, "invalid_country"
        return norm, None
    if field == "external_id":
        norm = _ALNUM_ONLY_RE.sub("", folded)
        if not norm:
            return None, "invalid_external_id"
        return norm, None
    return None, "unsupported_field"


def _validate_sanitized_ref(value, flag_name):
    if not isinstance(value, str) or not value.strip():
        raise GovernanceError(f"{flag_name} must be a non-empty sanitized reference.")
    cleaned = value.strip()
    if (
        _EMAIL_SEARCH_RE.search(cleaned)
        or _CPF_SEARCH_RE.search(cleaned)
        or _PHONE_SEARCH_RE.search(cleaned)
    ):
        raise GovernanceError(
            f"{flag_name} appears to contain personal data; pass only a sanitized policy/ticket reference."
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned) or len(cleaned) > 200:
        raise GovernanceError(f"{flag_name} must be a single-line sanitized reference (<= 200 chars).")
    return cleaned


def validate_governance(legal_basis, consent_source, retention_days, *, sensitive_data=False, lia_ref=None):
    """Enforce LGPD / ANPD governance gate before touching customer rows."""
    if legal_basis not in LEGAL_BASES:
        raise GovernanceError(
            f"--legal-basis must be one of: {', '.join(LEGAL_BASES)}."
        )
    clean_source = _validate_sanitized_ref(consent_source, "--consent-source")

    if isinstance(retention_days, bool) or not isinstance(retention_days, int) or retention_days <= 0:
        raise GovernanceError("--retention-days must be a positive integer.")

    if sensitive_data and legal_basis == "legitimate_interest":
        raise GovernanceError(
            "BLOCKED (LGPD/ANPD): sensitive personal data (LGPD Art. 5 II / Art. 11) cannot rely on "
            "legitimate_interest per ANPD Guia Orientativo de Legitimo Interesse. "
            "Use explicit consent (Art. 11) or remove sensitive criteria."
        )

    clean_lia = None
    if legal_basis == "legitimate_interest":
        if not lia_ref or not str(lia_ref).strip():
            raise GovernanceError(
                "BLOCKED (LGPD/ANPD): legal_basis='legitimate_interest' requires --lia-ref referencing "
                "a documented 3-step ANPD LIA balancing test (legitimate purpose, necessity/minimization, "
                "safeguards and opt-out)."
            )
        clean_lia = _validate_sanitized_ref(lia_ref, "--lia-ref")
    elif lia_ref is not None and str(lia_ref).strip():
        clean_lia = _validate_sanitized_ref(lia_ref, "--lia-ref")

    warnings = []
    if sensitive_data:
        warnings.append(
            "Sensitive data flag is enabled: verify LGPD Art. 11 specific/highlighted consent and note "
            "that Meta Advertising Standards restrict health and sensitive data as Custom Audience sources."
        )
    if retention_days > 365:
        warnings.append(
            "retention_days exceeds 365 days; verify that your privacy policy and retention schedule justify this window."
        )

    return {
        "legal_basis": legal_basis,
        "consent_source": clean_source,
        "retention_days": retention_days,
        "sensitive_data": bool(sensitive_data),
        "lia_ref": clean_lia,
    }, warnings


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


def _open_delimited_rows(path, explicit_delimiter=None):
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except UnicodeError as exc:
        raise InputFormatError("Failed to decode CSV/TSV file as UTF-8.") from exc
    except OSError as exc:
        raise InputFormatError("Could not read local CSV/TSV file.") from exc

    lines = text.splitlines()
    first_non_empty = next((line for line in lines if line.strip()), "")
    if not first_non_empty:
        raise InputFormatError("Input CSV/TSV file is empty.")

    delimiter = _detect_delimiter(first_non_empty, explicit_delimiter)
    try:
        reader = csv.reader(lines, delimiter=delimiter)
        raw_headers = next(reader, None)
        if not raw_headers:
            raise InputFormatError("Input CSV/TSV file is missing a header row.")
        mapped_headers = []
        seen_fields = set()
        ignored_columns = 0
        for idx, raw_name in enumerate(raw_headers):
            canonical = _canonical_header(raw_name)
            if canonical and canonical not in seen_fields:
                mapped_headers.append((idx, canonical))
                seen_fields.add(canonical)
            else:
                ignored_columns += 1
        rows = []
        for line_no, raw_row in enumerate(reader, start=2):
            if not any(cell.strip() for cell in raw_row):
                continue
            rows.append((line_no, raw_row))
    except csv.Error as exc:
        raise InputFormatError("Malformed CSV/TSV syntax detected while reading local file.") from exc

    return delimiter, mapped_headers, ignored_columns, rows


def _load_opt_out(opt_out_path, default_country, explicit_delimiter=None):
    suppressed_sets = {
        "email": set(),
        "phone": set(),
        "external_id": set(),
    }
    diagnostics = []
    _delim, mapped_headers, _ignored, rows = _open_delimited_rows(opt_out_path, explicit_delimiter)
    relevant = [(idx, field) for idx, field in mapped_headers if field in suppressed_sets]
    if not relevant:
        raise InputFormatError(
            "Opt-out CSV/TSV must include at least one recognized suppression column: email, phone, or external_id."
        )
    for line_no, raw_row in rows:
        for idx, field in relevant:
            cell = raw_row[idx] if idx < len(raw_row) else ""
            norm, err = normalize_field(field, cell, default_country=default_country)
            if err:
                diagnostics.append({"source": "opt_out", "line": line_no, "field": field, "code": err})
            elif norm is not None:
                suppressed_sets[field].add(norm)
    return suppressed_sets, diagnostics, len(rows)


def process_audience(
    input_path,
    *,
    legal_basis,
    consent_source,
    retention_days,
    default_country="BR",
    opt_out_path=None,
    sensitive_data=False,
    lia_ref=None,
    delimiter=None,
    strict_rows=False,
):
    """Run governance gate, suppression, normalization, deduplication, and SHA-256 hashing locally."""
    country_norm = (default_country or "").strip().upper()
    if country_norm not in ("", "NONE") and not re.fullmatch(r"[A-Z]{2}", country_norm):
        raise GovernanceError("--default-country must be a 2-letter ISO country code (e.g. BR, US) or NONE.")

    governance, warnings = validate_governance(
        legal_basis,
        consent_source,
        retention_days,
        sensitive_data=sensitive_data,
        lia_ref=lia_ref,
    )
    governance["default_country"] = country_norm or "NONE"
    governance["opt_out_applied"] = opt_out_path is not None

    row_diagnostics = []
    opt_out_sets = {"email": set(), "phone": set(), "external_id": set()}
    opt_out_rows_loaded = 0
    if opt_out_path is not None:
        opt_out_sets, opt_out_diags, opt_out_rows_loaded = _load_opt_out(
            opt_out_path,
            default_country=country_norm,
            explicit_delimiter=delimiter,
        )
        row_diagnostics.extend(opt_out_diags)

    _delim, mapped_headers, ignored_columns, rows = _open_delimited_rows(input_path, delimiter)
    if not mapped_headers:
        raise InputFormatError(
            "Input CSV/TSV contains no recognized Meta customer-list columns "
            "(email, phone, external_id, fn, ln, ct, st, zp, country)."
        )

    present_fields = {field for _, field in mapped_headers}
    active_spec = [spec for spec in FIELD_SPEC if spec[0] in present_fields]
    schema_columns = [meta_col for _, meta_col, _ in active_spec]
    field_to_idx = {field: idx for idx, field in mapped_headers}

    if ignored_columns > 0:
        warnings.append(
            f"{ignored_columns} unrecognized column(s) were ignored for LGPD data minimization."
        )

    suppressed_rows = 0
    suppressed_by_signal = {"email": 0, "phone": 0, "external_id": 0}
    duplicate_rows_removed = 0
    invalid_rows_skipped = 0
    field_errors_count = 0

    seen_hashed_tuples = set()
    hashed_data = []
    signal_present_counts = {field: 0 for field, _, _ in FIELD_SPEC}
    multi_signal_records = 0

    for line_no, raw_row in rows:
        normalized = {}
        row_had_error = False
        for field, _meta_col, _priority in active_spec:
            idx = field_to_idx[field]
            cell = raw_row[idx] if idx < len(raw_row) else ""
            norm_val, err_code = normalize_field(field, cell, default_country=country_norm)
            if err_code:
                row_had_error = True
                field_errors_count += 1
                row_diagnostics.append({
                    "source": "input",
                    "line": line_no,
                    "field": field,
                    "code": err_code,
                })
            elif norm_val is not None:
                normalized[field] = norm_val

        # Suppression MUST run before hashing.
        matched_suppression = None
        for key_field in ("email", "phone", "external_id"):
            candidate = normalized.get(key_field)
            if candidate is not None and candidate in opt_out_sets[key_field]:
                matched_suppression = key_field
                break

        if matched_suppression is not None:
            suppressed_rows += 1
            suppressed_by_signal[matched_suppression] += 1
            normalized.clear()
            continue

        if strict_rows and row_had_error:
            invalid_rows_skipped += 1
            normalized.clear()
            continue

        if not normalized:
            invalid_rows_skipped += 1
            row_diagnostics.append({
                "source": "input",
                "line": line_no,
                "field": "row",
                "code": "no_valid_identifiers",
            })
            continue

        hashed_record = tuple(
            sha256_hex(normalized[field]) if field in normalized else ""
            for field, _meta_col, _priority in active_spec
        )
        # Immediately drop normalized PII dictionary after hashing.
        normalized.clear()

        if hashed_record in seen_hashed_tuples:
            duplicate_rows_removed += 1
            continue
        seen_hashed_tuples.add(hashed_record)
        hashed_data.append(list(hashed_record))

        populated = 0
        for pos, (field, _meta_col, _priority) in enumerate(active_spec):
            if hashed_record[pos]:
                signal_present_counts[field] += 1
                populated += 1
        if populated >= 2:
            multi_signal_records += 1

    output_records = len(hashed_data)
    emq_signal_fill_rates = {}
    for field, _meta_col, priority in FIELD_SPEC:
        sig_name = EMQ_SIGNAL_NAMES[field]
        present = signal_present_counts[field]
        rate = round(present / output_records, 4) if output_records else 0.0
        emq_signal_fill_rates[sig_name] = {
            "present": present,
            "total": output_records,
            "rate": rate,
            "priority": priority,
        }

    multi_signal_rate = round(multi_signal_records / output_records, 4) if output_records else 0.0

    if output_records == 0:
        warnings.append("No valid customer records remained after suppression and validation.")
    else:
        if emq_signal_fill_rates["email"]["rate"] < 0.5 and emq_signal_fill_rates["phone"]["rate"] < 0.5:
            warnings.append(
                "Low high/medium-priority EMQ coverage: both email and phone fill rates are below 50%."
            )
        if multi_signal_rate < 0.5:
            warnings.append(
                "Less than 50% of records carry 2+ matching identifiers; adding phone, email, or external_id improves match rates."
            )

    summary = {
        "input_rows": len(rows),
        "opt_out_rows_loaded": opt_out_rows_loaded,
        "suppressed_rows": suppressed_rows,
        "suppressed_by_signal": suppressed_by_signal,
        "duplicate_rows_removed": duplicate_rows_removed,
        "invalid_rows_skipped": invalid_rows_skipped,
        "field_errors_count": field_errors_count,
        "ignored_columns_count": ignored_columns,
        "output_records": output_records,
        "multi_signal_records": multi_signal_records,
        "multi_signal_rate": multi_signal_rate,
        "emq_signal_fill_rates": emq_signal_fill_rates,
    }

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    full_payload = {
        "version": SCHEMA_VERSION,
        "schema_version": SCHEMA_VERSION,
        "tool": "audience_hash.py",
        "generated_at": generated_at,
        "zero_pii_verified": True,
        "governance": governance,
        "payload": {
            "schema": schema_columns,
            "is_raw": False,
            "data": hashed_data,
        },
        "summary": summary,
        "row_diagnostics": row_diagnostics,
        "warnings": warnings,
    }
    return full_payload


def render_markdown(report, output_path=None):
    """Render a strict zero-PII Markdown summary for stdout."""
    gov = report["governance"]
    summary = report["summary"]
    lines = [
        "# LGPD Zero-PII Audience Hash Summary",
        "",
        "## Governance Gate",
        f"- **Legal basis:** `{gov['legal_basis']}`",
        f"- **Consent / notice source:** `{gov['consent_source']}`",
        f"- **Retention window:** `{gov['retention_days']}` day(s)",
        f"- **Sensitive data (LGPD Art. 5 II / Art. 11):** `{'yes' if gov['sensitive_data'] else 'no'}`",
        f"- **ANPD 3-step LIA reference:** `{gov['lia_ref'] or 'n/a'}`",
        f"- **Default phone country:** `{gov['default_country']}`",
        f"- **Opt-out suppression applied:** `{'yes' if gov['opt_out_applied'] else 'no'}`",
        f"- **Hashed payload output:** `{output_path if output_path else 'dry-run (pass --output <path> to write)'}`",
        "",
        "## Processing Counts",
        "| Metric | Count |",
        "|---|---:|",
        f"| Input rows | {summary['input_rows']} |",
        f"| Suppressed via opt-out (pre-hash) | {summary['suppressed_rows']} |",
        f"| Duplicate hashed records removed | {summary['duplicate_rows_removed']} |",
        f"| Invalid / empty rows skipped | {summary['invalid_rows_skipped']} |",
        f"| Field-level normalization errors | {summary['field_errors_count']} |",
        f"| Unrecognized columns ignored | {summary['ignored_columns_count']} |",
        f"| **Hashed records ready for upload** | **{summary['output_records']}** |",
        f"| Multi-signal records (>=2 signals) | {summary['multi_signal_records']} ({summary['multi_signal_rate'] * 100:.1f}%) |",
        "",
        "## EMQ Signal Fill Rates",
        "| Signal | Priority | Present | Total | Fill Rate |",
        "|---|---|---:|---:|---:|",
    ]
    for sig_name, info in summary["emq_signal_fill_rates"].items():
        lines.append(
            f"| `{sig_name}` | {info['priority']} | {info['present']} | {info['total']} | {info['rate'] * 100:.1f}% |"
        )

    if report["row_diagnostics"]:
        lines.extend([
            "",
            "## Row Diagnostics (Zero-PII: line number & error code only)",
            "| Source | Line | Field | Error Code |",
            "|---|---:|---|---|",
        ])
        for item in report["row_diagnostics"]:
            lines.append(
                f"| `{item['source']}` | {item['line']} | `{item['field']}` | `{item['code']}` |"
            )

    if report["warnings"]:
        lines.extend(["", "## Warnings"])
        for warn in report["warnings"]:
            lines.append(f"- {warn}")

    lines.extend([
        "",
        "Zero-PII contract: raw identifiers were normalized and SHA-256 hashed locally; no raw PII was written or printed.",
    ])
    return "\n".join(lines)


def build_stdout_summary(full_payload, output_path=None):
    """Build compact zero-PII JSON summary for stdout (omits bulk hash matrix)."""
    return {
        "version": full_payload["version"],
        "schema_version": full_payload["schema_version"],
        "tool": full_payload["tool"],
        "generated_at": full_payload["generated_at"],
        "zero_pii_verified": True,
        "output_path": str(output_path) if output_path else None,
        "schema": full_payload["payload"]["schema"],
        "governance": full_payload["governance"],
        "summary": full_payload["summary"],
        "row_diagnostics": full_payload["row_diagnostics"],
        "warnings": full_payload["warnings"],
    }


def _build_parser():
    parser = argparse.ArgumentParser(
        description="Normalize, suppress, deduplicate, and SHA-256 hash customer lists locally with strict LGPD zero-PII guarantees."
    )
    parser.add_argument("--input", required=True, type=Path, help="Local customer CSV/TSV file (UTF-8 / UTF-8-SIG).")
    parser.add_argument("--output", type=Path, help="Output path for hashed Meta ads_update_custom_audience_users JSON payload.")
    parser.add_argument("--opt-out", type=Path, dest="opt_out", help="Optional opt-out suppression CSV/TSV (email, phone, external_id).")
    parser.add_argument("--default-country", default="BR", help="Default 2-letter ISO country code for phone normalization (default: BR; use NONE for E.164-only).")
    parser.add_argument("--delimiter", choices=(",", ";", "\t"), default=None, help="Explicit CSV/TSV delimiter (default: auto-detect).")
    parser.add_argument("--legal-basis", required=True, choices=LEGAL_BASES, help="Documented LGPD legal basis.")
    parser.add_argument("--consent-source", required=True, help="Sanitized reference to consent/notice/contract capture source (no PII).")
    parser.add_argument("--retention-days", required=True, type=int, help="Positive integer retention window in days.")
    parser.add_argument("--sensitive-data", action="store_true", help="Flag if audience criteria involve LGPD Art. 5 II / Art. 11 sensitive personal data.")
    parser.add_argument("--lia-ref", default=None, help="Sanitized reference to 3-step ANPD LIA balancing test (required when --legal-basis legitimate_interest).")
    parser.add_argument("--strict-rows", action="store_true", help="Skip an entire row if any supplied field fails normalization.")
    parser.add_argument("--format", choices=("md", "json"), default="md", help="Stdout summary format (default: md).")
    return parser


def main(argv=None):
    configure_stdout()
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        full_payload = process_audience(
            args.input,
            legal_basis=args.legal_basis,
            consent_source=args.consent_source,
            retention_days=args.retention_days,
            default_country=args.default_country,
            opt_out_path=args.opt_out,
            sensitive_data=args.sensitive_data,
            lia_ref=args.lia_ref,
            delimiter=args.delimiter,
            strict_rows=args.strict_rows,
        )
    except (GovernanceError, InputFormatError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.output is not None:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(emit_json(full_payload) + "\n", encoding="utf-8")
        except OSError:
            print("ERROR: Failed to write hashed payload output file.", file=sys.stderr)
            return 2

    if args.format == "json":
        print(emit_json(build_stdout_summary(full_payload, args.output)))
    else:
        print(render_markdown(full_payload, args.output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
