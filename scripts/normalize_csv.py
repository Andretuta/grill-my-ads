#!/usr/bin/env python3
"""Normalize locally exported Meta spend or business CSV/TSV using an explicit JSON mapping."""

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from decimal import DecimalException
from pathlib import Path

from _cli import (
    SCHEMA_VERSION,
    check_attribution_window,
    configure_stdout,
    emit_json,
    local_date_with_warning,
    parse_iso_date,
    parse_iso_datetime,
)
from budget import currency_code, integer, number

META_FIELDS = ("account_id", "ad_id", "ad_name", "spend", "meta_results", "spend_basis")
BIZ_FIELDS = ("account_id", "ad_id", "results", "revenue", "retained", "attribution_status")
REPORT_FIELDS = ("source", "currency", "period_start", "period_end", "timezone", "event",
                 "attribution_window", "extracted_at")
GRAIN_FIELDS = ("granularity", "row_start", "row_end", "breakdown_dimension", "breakdown_value")
FIELDS = {
    "meta": META_FIELDS + REPORT_FIELDS + GRAIN_FIELDS,
    "biz": BIZ_FIELDS + REPORT_FIELDS + GRAIN_FIELDS,
}
SPEND_BASES = ("media_exclusive", "inclusive")
GRAINS = ("summary", "daily", "breakdown")
ATTRIBUTION_STATUSES = ("attributed", "unattributed", "non_meta")

SCIENTIFIC_ID_RE = re.compile(r"^[0-9]+(?:[.,][0-9]+)?[eE][+-]?[0-9]+$")
CURRENCY_PREFIX_RE = re.compile(r"^(?:R\$|US\$|CA\$|A\$|BRL|USD|EUR|GBP|\$|€|£)\s*", re.IGNORECASE)
CURRENCY_SUFFIX_RE = re.compile(r"\s*(?:BRL|USD|EUR|GBP|R\$|\$|€|£)$", re.IGNORECASE)
DASH_PLACEHOLDERS = frozenset({"-", "--", "—", "–", "N/A", "n/a"})
ROLLUP_LABELS = frozenset({
    "all", "total", "totals", "summary", "overall", "todos", "todas",
    "resultados", "total de resultados", "results", "total results",
})

# Keep backward-compatible name exported for roi.py / audit_score.py / tests.
iso_date = parse_iso_date


def field(row, name):
    value = row.get(name)
    return str(value).strip() if value is not None else ""


def is_scientific_id(value):
    text = str(value or "").strip().removeprefix("act_")
    return bool(text and SCIENTIFIC_ID_RE.fullmatch(text))


def scoped_id(row):
    if any(row.get(key) is not None and not isinstance(row[key], str) for key in ("account_id", "ad_id")):
        raise ValueError("IDs must be read as text")
    account, ad = field(row, "account_id"), field(row, "ad_id")
    if not account and not ad:
        return None
    if is_scientific_id(account) or is_scientific_id(ad):
        raise ValueError(
            "account_id or ad_id appears corrupted by Excel scientific notation (e.g. '1,20215E+17'); "
            "re-export directly without saving in Excel, or format ID columns as Text."
        )
    account = account.removeprefix("act_")
    if not re.fullmatch(r"[0-9]+", account) or not re.fullmatch(r"[0-9]+", ad):
        raise ValueError("account_id and ad_id must both be original digit strings (account may start with act_)")
    return account, ad


def report_metadata(row, *, tz_warnings=None):
    values = {name: field(row, name) for name in REPORT_FIELDS}
    if any(not value for value in values.values()):
        missing = ", ".join(name for name, value in values.items() if not value)
        raise ValueError(f"missing report metadata: {missing}")
    currency_code(values["currency"])
    start = parse_iso_date(values["period_start"], "period_start")
    end = parse_iso_date(values["period_end"], "period_end")
    if start > end:
        raise ValueError("period_start is later than period_end")
    try:
        parse_iso_datetime(values["extracted_at"])
    except ValueError as exc:
        raise ValueError("extracted_at must be an ISO datetime with an explicit offset") from exc
    extracted_local_date, warning = local_date_with_warning(values["extracted_at"], values["timezone"])
    if warning and tz_warnings is not None and warning not in tz_warnings:
        tz_warnings.append(warning)
    if extracted_local_date < start:
        raise ValueError("extracted_at predates period_start")
    return values


def row_scope(row, metadata):
    grain = field(row, "granularity")
    start_raw, end_raw = field(row, "row_start"), field(row, "row_end")
    dimension, value = field(row, "breakdown_dimension"), field(row, "breakdown_value")
    if grain not in GRAINS:
        raise ValueError("granularity must be summary, daily or breakdown")
    start = parse_iso_date(metadata["period_start"], "period_start")
    end = parse_iso_date(metadata["period_end"], "period_end")
    if grain == "summary":
        if any((start_raw, end_raw, dimension, value)):
            raise ValueError("summary cannot include row dates or breakdown fields")
        return grain, start, end, "", ""
    row_start = parse_iso_date(start_raw, "row_start")
    row_end = parse_iso_date(end_raw, "row_end")
    if not start <= row_start <= row_end <= end:
        raise ValueError("row dates must be ordered and within the report period")
    if grain == "daily" and (row_start != row_end or dimension or value):
        raise ValueError("daily requires a single date and empty breakdown fields")
    if grain == "breakdown" and (not dimension or not value or value.lower() in {"all", "total", "todos", "overall"}):
        raise ValueError("breakdown requires a dimension and a specific slice value")
    return grain, row_start, row_end, dimension, value


def scope_issues(records):
    """Yield overlapping or ambiguous (line, first seen line, message) per identity."""
    groups = defaultdict(list)
    for identity, scope, line in records:
        if identity is not None:
            groups[identity].append((scope, line))
    for identity, entries in groups.items():
        first_scope, first_line = entries[0]
        compatible = defaultdict(list)
        for scope, line in entries:
            grain, start, end, dimension, value = scope
            if grain != first_scope[0]:
                yield line, first_line, f"mixed summary/daily/breakdown rows for {identity}"
            elif dimension != first_scope[3]:
                yield line, first_line, f"mixed breakdown dimensions for {identity}"
            else:
                compatible[value].append((start, end, line))
        for ranges in compatible.values():
            previous_end = previous_line = None
            for start, end, line in sorted(ranges):
                if previous_end is not None and start <= previous_end:
                    yield line, previous_line, f"duplicate or overlapping row for {identity}"
                if previous_end is None or end > previous_end:
                    previous_end, previous_line = end, line


def strip_currency_symbols(value):
    text = str(value).strip()
    text = CURRENCY_PREFIX_RE.sub("", text).strip()
    text = CURRENCY_SUFFIX_RE.sub("", text).strip()
    return text


def localized_number(value, decimal, label, *, allow_currency=False):
    text = strip_currency_symbols(value) if allow_currency else str(value).strip()
    grouping = r"\." if decimal == "," else ","
    fraction = "," if decimal == "," else r"\."
    pattern = rf"\+?(?:[0-9]+|[0-9]{{1,3}}(?:{grouping}[0-9]{{3}})+)(?:{fraction}[0-9]+)?"
    if not re.fullmatch(pattern, text):
        raise ValueError(f"{label} must be nonnegative with correctly placed separators ({decimal!r} decimal)")
    normalized = text.replace("." if decimal == "," else ",", "").replace(decimal, ".")
    return number(normalized, label)


def is_rollup_row(mapped, raw, kind):
    if kind != "meta":
        return False
    ad_id = field(mapped, "ad_id")
    account_id = field(mapped, "account_id")
    ad_name = field(mapped, "ad_name").lower()
    if ad_id:
        return False
    if not account_id or ad_name in ROLLUP_LABELS or ad_name == "":
        return True
    raw_labels = {str(v).strip().lower() for v in raw.values() if v is not None}
    return bool(raw_labels.intersection(ROLLUP_LABELS))


def normalize_row(raw, kind, decimal, *, dash_as_zero=False, tz_warnings=None, row_warnings=None):
    row = {name: field(raw, name) for name in FIELDS[kind]}
    identity = scoped_id(row)
    if kind == "meta" and identity is None:
        raise ValueError("Meta spend rows require account_id and ad_id")
    if identity is not None:
        row["account_id"], row["ad_id"] = identity
    metadata = report_metadata(row, tz_warnings=tz_warnings)
    scope = row_scope(row, metadata)
    if kind == "meta":
        if row["spend"] in DASH_PLACEHOLDERS:
            row["spend"] = "0"
            if row_warnings is not None:
                row_warnings.append("dash placeholder in spend normalized to 0")
        if not row["spend"]:
            raise ValueError("spend is required")
        if row["spend_basis"] and row["spend_basis"] not in SPEND_BASES:
            raise ValueError("spend_basis must be media_exclusive or inclusive")
        numeric_fields = ("spend", "meta_results")
        money_fields = {"spend"}
    else:
        status = row["attribution_status"] or ("attributed" if identity else "unattributed")
        if status not in ATTRIBUTION_STATUSES or (status == "attributed") != (identity is not None):
            raise ValueError("attribution_status must agree with whether both stable IDs are present")
        row["attribution_status"] = status
        numeric_fields = ("results", "revenue", "retained")
        money_fields = {"revenue"}
    for key in numeric_fields:
        if row[key] in DASH_PLACEHOLDERS:
            row[key] = "0" if dash_as_zero else ""
            if row_warnings is not None:
                target = "0" if dash_as_zero else "empty"
                row_warnings.append(f"dash placeholder in {key} normalized to {target}")
        if row[key]:
            amount = localized_number(row[key], decimal, key, allow_currency=(key in money_fields))
            if key in ("results", "retained"):
                row[key] = str(integer(amount, key))
            else:
                row[key] = format(amount, "f")
    if kind == "biz" and row["results"] and row["retained"] and int(row["retained"]) > int(row["results"]):
        raise ValueError("retained cannot exceed results")
    return row, identity, metadata, scope


def mapping_config(config, kind):
    allowed_keys = {"columns", "constants", "delimiter", "decimal", "dash_as_zero"}
    if not isinstance(config, dict) or set(config) - allowed_keys:
        raise ValueError("mapping keys are columns, constants, delimiter, decimal and dash_as_zero")
    columns, constants = config.get("columns"), config.get("constants", {})
    if not isinstance(columns, dict) or not isinstance(constants, dict):
        raise ValueError("mapping columns and constants must be objects")
    if set(columns).intersection(constants) or (set(columns) | set(constants)) - set(FIELDS[kind]):
        raise ValueError("mapping fields must be canonical for this kind and defined in only one section")
    if any(not isinstance(header, str) or not header.strip() for header in columns.values()):
        raise ValueError("source header mappings must be nonempty strings")
    if len(set(columns.values())) != len(columns):
        raise ValueError("each source header may be mapped only once")
    if any(not isinstance(value, str) for value in constants.values()):
        raise ValueError("mapping constants must be strings")
    required = set(REPORT_FIELDS) | {"granularity"}
    required.update(("account_id", "ad_id", "spend") if kind == "meta" else ("results",))
    if required.difference(columns, constants):
        raise ValueError(f"mapping must define: {', '.join(sorted(required.difference(columns, constants)))}")
    delimiter, decimal = config.get("delimiter"), config.get("decimal")
    if delimiter not in (None, ";", ",", "\t") or decimal not in (None, ".", ","):
        raise ValueError("delimiter (',', ';', '\\t') and decimal ('.', ',') must be supported separators")
    dash_as_zero = config.get("dash_as_zero", False)
    if not isinstance(dash_as_zero, bool):
        raise ValueError("dash_as_zero must be a boolean")
    return columns, constants, delimiter, decimal, dash_as_zero


def choose_dialect(handle, required_headers):
    matches = []
    for delimiter in (",", ";", "\t"):
        handle.seek(0)
        reader = csv.reader(handle, delimiter=delimiter)
        header = next(reader, [])
        if required_headers.issubset(header):
            matches.append(delimiter)
    handle.seek(0)
    if len(matches) != 1:
        raise ValueError("delimiter is ambiguous or source headers are missing; set delimiter and verify the mapping")
    return matches[0]


def _infer_tsv_decimal(handle, columns):
    handle.seek(0)
    reader = csv.DictReader(handle, delimiter="\t")
    numeric_cols = [
        columns[key] for key in ("spend", "revenue", "meta_results", "results") if key in columns
    ]
    comma_hits = dot_hits = 0
    for idx, row in enumerate(reader):
        if idx >= 50:
            break
        for col in numeric_cols:
            val = strip_currency_symbols(row.get(col) or "")
            if re.search(r",[0-9]{1,2}$", val):
                comma_hits += 1
            elif re.search(r"\.[0-9]{1,2}$", val):
                dot_hits += 1
    handle.seek(0)
    return "," if comma_hits > dot_hits else "."


def normalize(path, kind, config, *, skip_rollup_rows=False):
    rows, diagnostics, records = [], [], []
    tz_warnings = []

    def issue(line, message, *, related_line=None, severity="error", reason=None):
        entry = {"file": str(path), "line": line, "severity": severity, "message": message}
        if reason is not None:
            entry["reason"] = reason
        if related_line is not None:
            entry["related_line"] = related_line
        diagnostics.append(entry)

    columns, constants, delimiter, decimal, dash_as_zero = mapping_config(config, kind)
    common, first_line, first_basis, basis_line = None, None, None, None
    line = 1
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            actual_delimiter = delimiter or choose_dialect(handle, set(columns.values()))
            if decimal is not None:
                actual_decimal = decimal
            elif actual_delimiter == ";":
                actual_decimal = ","
            elif actual_delimiter == "\t":
                actual_decimal = _infer_tsv_decimal(handle, columns)
            else:
                actual_decimal = "."
            reader = csv.DictReader(handle, delimiter=actual_delimiter, strict=True)
            header = reader.fieldnames or []
            if not header or "" in header or len(set(header)) != len(header):
                raise ValueError("CSV must have unique, nonempty source headers")
            missing = set(columns.values()) - set(header)
            if missing:
                raise ValueError(f"missing mapped source headers: {', '.join(sorted(missing))}")
            while True:
                line = reader.reader.line_num + 1
                raw = next(reader, None)
                if raw is None:
                    break
                line = reader.line_num
                if None in raw or any(value is None for value in raw.values()):
                    issue(line, "wrong number of columns")
                    continue
                mapped = {name: raw[old] for name, old in columns.items()}
                mapped.update(constants)
                if skip_rollup_rows and is_rollup_row(mapped, raw, kind):
                    issue(
                        line,
                        "skipped Meta summary/rollup row (--skip-rollup-rows)",
                        severity="info",
                        reason="meta_summary_row",
                    )
                    continue
                row_warnings = []
                try:
                    row, identity, metadata, scope = normalize_row(
                        mapped,
                        kind,
                        actual_decimal,
                        dash_as_zero=dash_as_zero,
                        tz_warnings=tz_warnings,
                        row_warnings=row_warnings,
                    )
                    if common is None:
                        common, first_line = metadata, line
                    conflicts = [name for name in REPORT_FIELDS if common[name] != metadata[name]]
                    if conflicts:
                        issue(line, f"conflicting report metadata: {', '.join(conflicts)}", related_line=first_line)
                        continue
                    if kind == "meta":
                        basis = row["spend_basis"]
                        if first_basis is None:
                            first_basis, basis_line = basis, line
                        if basis != first_basis:
                            issue(line, "conflicting spend_basis", related_line=basis_line)
                            continue
                except (ValueError, DecimalException) as exc:
                    issue(line, str(exc))
                    continue
                for msg in row_warnings:
                    issue(line, msg, severity="warning")
                if kind == "biz" and not row["results"]:
                    issue(line, "missing result count; coverage excludes this row", severity="warning")
                if kind == "biz" and row["attribution_status"] == "unattributed":
                    issue(line, "business row has no scoped attribution key", severity="warning")
                rows.append((line, row))
                records.append((identity, scope, line))
    except (ValueError, UnicodeError, csv.Error, OSError) as exc:
        if isinstance(exc, csv.Error):
            line = max(line, reader.reader.line_num)
        issue(line, str(exc))
    for line, other, message in scope_issues(records):
        issue(line, message, related_line=other)
    if common is not None:
        for attr_warning in check_attribution_window(
            common["attribution_window"], common["period_start"], common["period_end"]
        ):
            issue(1, attr_warning, severity="warning", reason="attribution_window")
    rejected = {diagnostic["line"] for diagnostic in diagnostics if diagnostic["severity"] == "error"}
    clean = [row for line, row in rows if line not in rejected]
    report = {
        "schema_version": SCHEMA_VERSION,
        "accepted_rows": len(clean),
        "rejected_lines": sorted(rejected),
        "diagnostics": diagnostics,
    }
    if tz_warnings:
        report["timezone_warnings"] = tz_warnings
    return clean, report


def main(argv=None):
    configure_stdout()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kind", choices=("meta", "biz", "business"), required=True)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--map", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--diagnostics", type=Path, required=True)
    p.add_argument("--skip-rollup-rows", action="store_true",
                   help="Skip Meta Ads Manager summary/total rows and log each skipped line in diagnostics")
    a = p.parse_args(argv)
    if len({path.resolve() for path in (a.input, a.map, a.output, a.diagnostics)}) != 4:
        p.error("input, mapping, output and diagnostics must refer to distinct paths")
    kind = "biz" if a.kind == "business" else a.kind
    try:
        config = json.loads(a.map.read_text(encoding="utf-8-sig"))
        rows, diagnostic = normalize(a.input, kind, config, skip_rollup_rows=a.skip_rollup_rows)
        with a.diagnostics.open("w", encoding="utf-8", newline="\n") as file:
            file.write(emit_json(diagnostic))
            file.write("\n")
        if diagnostic["rejected_lines"]:
            print(f"Normalization rejected lines; see {a.diagnostics}", file=sys.stderr)
            return 2
        with a.output.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=FIELDS[kind], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
