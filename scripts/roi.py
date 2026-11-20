#!/usr/bin/env python3
"""Join Meta spend and business results by scoped ad ID and report evidence for decisions."""

import argparse
import csv
import sys
from collections import Counter, defaultdict
from decimal import Decimal, DecimalException
from pathlib import Path

from _cli import (
    SCHEMA_VERSION,
    check_attribution_window,
    configure_stdout,
    emit_json,
    local_date_with_warning,
    mature_after,
    parse_iso_date,
)
from budget import billing_values, currency_code, integer, number, rounded
from normalize_csv import (
    ATTRIBUTION_STATUSES, GRAIN_FIELDS, REPORT_FIELDS, SPEND_BASES, field,
    localized_number, report_metadata, row_scope, scope_issues, scoped_id,
)


SCALE_MULTIPLIER = Decimal("1.25")
CPA_WATCH_MULTIPLIER = Decimal("1.5")
ZERO = Decimal(0)


def legacy_decimal(value, label):
    text = str(value).strip()
    if text.startswith("R$"):
        text = text[2:].strip()
    decimal = "," if text.rfind(",") > text.rfind(".") else "."
    return localized_number(text, decimal, label, allow_currency=True)


def num(s):
    return float(legacy_decimal(s, "value")) if s is not None and str(s).strip() else 0.0


def breakeven(margin):
    return float(1 / number(margin, "margin", positive=True, maximum=1))


def verdict(roas, be, cpa, target_cpa):
    if roas is not None and be is not None:
        roas, be = number(roas, "ROAS"), number(be, "breakeven ROAS", positive=True)
        if roas >= SCALE_MULTIPLIER * be:
            return "SCALE"
        return "KEEP" if roas >= be else "CUT/FIX"
    if cpa is not None and target_cpa is not None:
        cpa, target = number(cpa, "CPA"), number(target_cpa, "target CPA", positive=True)
        if cpa <= target:
            return "KEEP"
        return "CUT/FIX" if cpa > CPA_WATCH_MULTIPLIER * target else "WATCH"
    return "HOLD (no economic basis)"


def ad_key(key):
    if isinstance(key, tuple):
        return "/".join(key)
    return key


def compatible_reports(meta, biz):
    matching = ("currency", "period_start", "period_end", "timezone", "event", "attribution_window")
    if meta and biz:
        disagreement = [name for name in matching if meta[name] != biz[name]]
        if disagreement:
            raise ValueError(f"Meta and business reports disagree on: {', '.join(disagreement)}")


def prepared_rows(rows, kind, source_name, *, tz_warnings=None):
    out = []
    common = None
    for offset, raw in enumerate(rows, 2):
        line = raw.get("_line", offset)
        try:
            identity = scoped_id(raw)
            has_metadata = any(field(raw, name) for name in REPORT_FIELDS + GRAIN_FIELDS)
            metadata = report_metadata(raw, tz_warnings=tz_warnings) if has_metadata else None
            if out and metadata != common:
                raise ValueError("inconsistent report metadata within one source")
            common = metadata
            scope = row_scope(raw, metadata) if metadata else None
            if kind == "Meta":
                name = field(raw, "ad_name")
                if not identity and (not name or metadata):
                    raise ValueError("Meta requires a scoped ad ID or a legacy ad_name")
                key = identity or name
                basis = field(raw, "spend_basis")
                if basis and basis not in SPEND_BASES:
                    raise ValueError("spend_basis must be media_exclusive or inclusive")
                spend = field(raw, "spend")
                if not spend:
                    raise ValueError("spend is required")
                data = {"name": name, "spend": row_decimal(spend, metadata, "spend"),
                        "meta_results": row_decimal(field(raw, "meta_results"), metadata, "meta_results"),
                        "spend_basis": basis}
            else:
                name = field(raw, "key")
                if metadata and name:
                    raise ValueError("normalized business reports require scoped IDs for attributed rows")
                key = identity or name or None
                status = field(raw, "attribution_status")
                if status and (status not in ATTRIBUTION_STATUSES
                               or (status == "attributed") != bool(key)):
                    raise ValueError("attribution_status must agree with whether an attribution key is present")
                data = {"attribution_status": status or ("attributed" if key else "unattributed")}
                for column in ("results", "retained", "revenue"):
                    value = row_decimal(field(raw, column), metadata, column)
                    data[column] = integer(value, column) if value is not None and column != "revenue" else value
                if (data["results"] is not None and data["retained"] is not None
                        and data["retained"] > data["results"]):
                    raise ValueError("retained cannot exceed results")
            data["scope"] = scope
            out.append((key, scope, line, data))
        except (ValueError, DecimalException) as exc:
            raise ValueError(f"{source_name}:{line}: {exc}") from exc
    seen = {}
    for key, scope, line, _ in out:
        if key is None:
            continue
        if key in seen and (scope is None or isinstance(key, str)):
            raise ValueError(f"{source_name}:{line}: repeated or ambiguous key {ad_key(key)} "
                             f"(also line {seen[key]}); supply scoped ID rows with declared disjoint granularity")
        seen[key] = line
    for line, other, message in scope_issues((key, scope, line) for key, scope, line, _ in out if scope):
        raise ValueError(f"{source_name}:{line}: {message} (also line {other})")
    return out, common


def row_decimal(value, metadata, label):
    if not value:
        return None
    return localized_number(value, ".", label) if metadata else legacy_decimal(value, label)


def full_sum(rows, name):
    values = [row[name] for row in rows]
    return sum(values) if values and all(value is not None for value in values) else None


def divide(numerator, denominator):
    return Decimal(numerator) / denominator if numerator is not None and denominator else None


def result_coverage(matches, count, spend, total_spend):
    by_count = divide(matches, count)
    return by_count, divide(spend, total_spend)


def complete_business_scope(rows, meta_rows, metadata):
    if not rows:
        return False
    first_scope = rows[0]["scope"]
    if not first_scope or first_scope[0] == "summary":
        return True
    if first_scope[0] == "breakdown":
        return {row["scope"] for row in rows} == {row["scope"] for row in meta_rows}
    start = parse_iso_date(metadata["period_start"], "period_start")
    end = parse_iso_date(metadata["period_end"], "period_end")
    return len(rows) == (end - start).days + 1


def _group_meta(meta_records):
    groups = defaultdict(list)
    named_ads = defaultdict(set)
    for key, _, _, row in meta_records:
        groups[key].append(row)
        if row["name"]:
            named_ads[row["name"]].add(key)
    return groups, named_ads


def _join_business(biz_records, groups, named_ads, biz_source):
    matched = defaultdict(list)
    matches = {}
    gaps = []
    for key, _, line, row in biz_records:
        status = row["attribution_status"]
        candidates = {key} if isinstance(key, tuple) and key in groups else set()
        if isinstance(key, str):
            candidates = named_ads.get(key, set())
        if len(candidates) == 1:
            match = next(iter(candidates))
            if match in matches and key != matches[match]:
                raise ValueError(f"{biz_source}:{line}: multiple attribution keys for {ad_key(match)}; "
                                 "export one scoped identity")
            matched[match].append(row)
            matches[match] = key
        else:
            reason = ("ambiguous_name" if candidates else "unmatched_key") if key else status
            gaps.append({"key": ad_key(key), "line": line, "results": row["results"], "reason": reason})
    return matched, gaps


def _cost_params(groups, tax, billing):
    declared_bases = {row["spend_basis"] for rows in groups.values() for row in rows}
    if len(declared_bases) > 1:
        raise ValueError("Meta rows disagree on spend_basis")
    declared_basis = next(iter(declared_bases), "")
    if billing is not None and (billing not in SPEND_BASES or declared_basis and declared_basis != billing):
        raise ValueError("billing must be media_exclusive or inclusive and agree with the Meta spend_basis")
    basis = billing or declared_basis
    known = basis == "inclusive" or bool(basis and tax is not None)
    return basis or "media_exclusive", known


def _period(meta_info, biz_info, as_of, lag_days, min_days, tz_warnings):
    reference = meta_info or biz_info
    if as_of is not None:
        as_of = parse_iso_date(str(as_of), "as_of")
    extracts = []
    for info in (meta_info, biz_info):
        if info:
            local_day, warning = local_date_with_warning(info["extracted_at"], info["timezone"])
            if warning and warning not in tz_warnings:
                tz_warnings.append(warning)
            extracts.append(local_day)
    if as_of and any(extracted > as_of for extracted in extracts):
        raise ValueError("as_of precedes a source extraction; use a snapshot from that date")
    cutoff = min(extracts) if extracts else as_of
    if not reference:
        return cutoff, "missing period metadata"
    end = parse_iso_date(reference["period_end"], "period_end")
    if cutoff is not None and (cutoff < end or lag_days is not None and cutoff < mature_after(end, lag_days)):
        return cutoff, "conversion lag"
    if lag_days is None or min_days is None:
        return cutoff, "decision window unspecified"
    start = parse_iso_date(reference["period_start"], "period_start")
    if (end - start).days + 1 < min_days:
        return cutoff, "short period"
    if not meta_info or not biz_info:
        return cutoff, "missing period metadata"
    return cutoff, None


def _decision(row, *, period_issue, coverage_ok, known_cost, min_results, min_zero_spend, be, target):
    if row["results"] is None:
        return "HOLD (missing business data)"
    if period_issue:
        return f"HOLD ({period_issue})"
    if not coverage_ok:
        return "HOLD (unverified join coverage)"
    if not known_cost:
        return "HOLD (billing unverified)"
    if not row["cost"]:
        return "HOLD (no spend)"
    if row["results"] == 0:
        if min_zero_spend is None or row["cost"] < min_zero_spend:
            return "HOLD (confirmed zero; low or unspecified spend)"
        return "CUT/FIX (confirmed zero)"
    if min_results is None or row["results"] < min_results:
        return "HOLD (small or unspecified sample)"
    return verdict(row["roas"], be, row["cpa"], target)


def measure(meta_rows, biz_rows, margin=None, tax=None, target_cpa=None, *, billing=None,
            tax_base="media", currency=None, as_of=None, lag_days=None, min_days=None,
            min_results=None, min_coverage=None, min_zero_spend=None, total_revenue=None,
            total_marketing_spend=None, meta_path="Meta", biz_path="Business"):
    margin = number(margin, "margin", positive=True, maximum=1) if margin is not None else None
    target = number(target_cpa, "target CPA", positive=True) if target_cpa is not None else None
    rate = number(tax, "tax", maximum=1) if tax is not None else None
    billing_values(0, rate or 0, amount_basis="media", tax_base=tax_base)
    min_results = integer(min_results, "min_results", positive=True) if min_results is not None else None
    lag_days = integer(lag_days, "lag_days") if lag_days is not None else None
    min_days = integer(min_days, "min_days", positive=True) if min_days is not None else None
    min_coverage = number(min_coverage, "min_coverage", positive=True, maximum=1) if min_coverage is not None else None
    min_zero_spend = number(min_zero_spend, "min_zero_spend", positive=True) if min_zero_spend is not None else None
    total_revenue = number(total_revenue, "total revenue") if total_revenue is not None else None
    total_marketing_spend = (number(total_marketing_spend, "total marketing spend", positive=True)
                             if total_marketing_spend is not None else None)
    if currency is not None:
        currency_code(currency)
    tz_warnings = []
    meta, meta_info = prepared_rows(meta_rows, "Meta", meta_path, tz_warnings=tz_warnings)
    biz, biz_info = prepared_rows(biz_rows, "Business", biz_path, tz_warnings=tz_warnings)
    compatible_reports(meta_info, biz_info)
    declared_currency = (meta_info or biz_info or {}).get("currency")
    if currency and declared_currency and currency != declared_currency:
        raise ValueError("--currency disagrees with the report currency")
    currency = declared_currency or currency
    if total_revenue is not None and total_marketing_spend is not None and not currency:
        raise ValueError("MER inputs require a report currency or --currency")
    cutoff, period_issue = _period(meta_info, biz_info, as_of, lag_days, min_days, tz_warnings)
    warnings = []
    reference = meta_info or biz_info
    if reference:
        warnings.extend(check_attribution_window(
            reference["attribution_window"], reference["period_start"], reference["period_end"]
        ))
    groups, labels = _group_meta(meta)
    matched, gaps = _join_business(biz, groups, labels, biz_path)
    basis, cost_known = _cost_params(groups, rate, billing)
    be = 1 / margin if margin else None
    rows = []
    for key, meta_entries in groups.items():
        spend = sum(entry["spend"] for entry in meta_entries)
        if basis == "inclusive" and rate is None:
            media, cost = None, spend
        else:
            media, cost = billing_values(spend, rate or ZERO,
                                         amount_basis="paid" if basis == "inclusive" else "media",
                                         tax_base=tax_base)
        observed = matched[key]
        if not complete_business_scope(observed, meta_entries, biz_info):
            observed = []
        results, revenue, retained = (full_sum(observed, name) for name in ("results", "revenue", "retained"))
        platform_results = full_sum(meta_entries, "meta_results")
        names = list(dict.fromkeys(entry["name"] for entry in meta_entries if entry["name"]))
        rows.append({"key": key, "ad": " / ".join(names) or ad_key(key), "spend": spend, "media": media,
                     "cost": cost, "results": results, "revenue": revenue, "meta_results": platform_results,
                     "cpa": divide(cost, results), "retained_cost": divide(cost, retained),
                     "roas": divide(revenue, cost),
                     "profit": revenue * margin - cost if revenue is not None and margin else None,
                     "over_report": divide(platform_results, results) if meta_info and biz_info else None})
    coverage_rows = [row for row in rows if row["results"] is not None]
    total_spend = sum(row["spend"] for row in rows)
    covered_spend = sum(row["spend"] for row in coverage_rows)
    ad_share, spend_share = result_coverage(len(coverage_rows), len(rows), covered_spend, total_spend)

    # Bidirectional coverage: account for business rows outside the join (excluding confirmed non_meta).
    matched_results = sum(row["results"] for row in coverage_rows)
    attributable_gaps = [gap for gap in gaps if gap["reason"] != "non_meta"]
    unknown_gap_count = any(gap["results"] is None for gap in attributable_gaps)
    unattributed_results = (
        None if unknown_gap_count else sum(gap["results"] for gap in attributable_gaps)
    )
    if unknown_gap_count:
        biz_result_share = None
        total_attributable_results = None
    else:
        total_attributable_results = matched_results + unattributed_results
        if total_attributable_results > 0:
            biz_result_share = Decimal(matched_results) / Decimal(total_attributable_results)
        else:
            biz_result_share = Decimal("1") if coverage_rows else None

    coverage_ok = (
        min_coverage is not None
        and ad_share is not None
        and spend_share is not None
        and biz_result_share is not None
        and min(ad_share, spend_share, biz_result_share) >= min_coverage
    )
    for row in rows:
        row["state"] = (
            "missing" if row["results"] is None else
            "delayed" if period_issue == "conversion lag" else
            "zero" if row["results"] == 0 else
            "small_sample" if min_results is not None and row["results"] < min_results else
            "observed"
        )
        row["verdict"] = _decision(row, period_issue=period_issue, coverage_ok=coverage_ok,
                                   known_cost=cost_known, min_results=min_results, min_zero_spend=min_zero_spend,
                                   be=be, target=target)
    complete = (
        bool(rows)
        and len(coverage_rows) == len(rows)
        and biz_result_share is not None
        and (biz_result_share == Decimal("1") or coverage_ok)
    )
    revenue_total = full_sum(rows, "revenue")
    results_total = full_sum(rows, "results")
    cost_total = sum(row["cost"] for row in rows)
    totals = {
        "spend": total_spend, "media": full_sum(rows, "media"), "cost": cost_total,
        "results": sum(row["results"] for row in coverage_rows) if coverage_rows else None,
        "revenue": (sum(row["revenue"] for row in rows if row["revenue"] is not None)
                    if any(row["revenue"] is not None for row in rows) else None),
        "meta": full_sum(rows, "meta_results"),
        "cpa": divide(cost_total, results_total) if complete else None,
        "roas": divide(revenue_total, cost_total) if complete else None,
        "profit": revenue_total * margin - cost_total if complete and revenue_total is not None and margin else None,
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "rows": rows, "totals": totals, "breakeven": be, "currency": currency,
        "basis": basis, "billing_verified": cost_known, "tax": rate, "tax_base": tax_base,
        "cutoff": cutoff, "period_issue": period_issue, "meta": meta_info, "business": biz_info,
        "coverage": {
            "ads": len(coverage_rows),
            "total_ads": len(rows),
            "matched_spend": covered_spend,
            "ad_share": ad_share,
            "spend_share": spend_share,
            "meta_ad_share": ad_share,
            "meta_spend_share": spend_share,
            "matched_results": matched_results,
            "unattributed_results": unattributed_results,
            "total_attributable_results": total_attributable_results,
            "biz_result_share": biz_result_share,
        },
        "business_gaps": gaps,
        "meta_gaps": [ad_key(row["key"]) for row in rows if row["results"] is None],
        "mer": divide(total_revenue, total_marketing_spend),
        "warnings": warnings,
        "timezone_warnings": tz_warnings,
    }


def build(meta_rows, biz_rows, margin=None, tax=None, target_cpa=None, **options):
    """Compatibility wrapper for callers using the original (rows, totals, breakeven, gaps) tuple."""
    report = measure(meta_rows, biz_rows, margin, tax, target_cpa, **options)
    def numeric(mapping):
        return {key: float(value) if isinstance(value, Decimal) else value for key, value in mapping.items()}
    be = report["breakeven"]
    return ([numeric(row) for row in report["rows"]], numeric(report["totals"]),
            float(be) if be is not None else None,
            sorted({gap["key"] for gap in report["business_gaps"] if gap["key"] is not None}))


def fmt(value, pct=False, x=False):
    if value is None:
        return "—"
    if pct:
        return f"{value:.1%}"
    value = rounded(Decimal(str(value)))
    return f"{value:.2f}x" if x else f"{value:,.2f}"


def count(value):
    return "—" if value is None else str(value) if isinstance(value, int) else format(value, "f")


def markdown(text):
    return str(text).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def json_payload(report):
    def serialize_row(row):
        out = dict(row)
        out["key"] = ad_key(row["key"])
        return out
    payload = dict(report)
    payload["rows"] = [serialize_row(row) for row in report["rows"]]
    return payload


def print_report(report):
    unit = report["currency"] or "currency unspecified"
    print(f"# ROI report ({unit})\n")
    basis = report["basis"]
    fee = f"{report['tax']:.2%} of {report['tax_base']}" if report["tax"] is not None else "rate unspecified"
    billing = "confirmed input basis" if report["billing_verified"] else "estimated cost; confirm billing"
    print(f"- Spend basis: {basis}. Fee: {fee}. {billing.capitalize()}.")
    for label, metadata in (("Meta", report["meta"]), ("Business", report["business"])):
        if metadata:
            print(f"- {label}: {markdown(metadata['source'])}, {metadata['period_start']} to "
                  f"{metadata['period_end']} ({metadata['timezone']}), {markdown(metadata['event'])}, "
                  f"{markdown(metadata['attribution_window'])}, extracted {metadata['extracted_at']}.")
    print(f"- Cutoff: {report['cutoff'] or 'unspecified'}.")
    coverage = report["coverage"]
    biz_cov = (
        f"; {coverage['matched_results']}/{coverage['total_attributable_results']} business results "
        f"({fmt(coverage['biz_result_share'], pct=True)})"
        if coverage["total_attributable_results"] is not None
        else "; business result coverage unknown"
    )
    print(f"- Join coverage: {coverage['ads']}/{coverage['total_ads']} ads ({fmt(coverage['ad_share'], pct=True)}); "
          f"{fmt(coverage['matched_spend'])}/{fmt(report['totals']['spend'])} spend "
          f"({fmt(coverage['spend_share'], pct=True)}){biz_cov}.")
    if report["breakeven"] is not None:
        print(f"- Breakeven ROAS: {fmt(report['breakeven'], x=True)}.")
    print("\n| Scoped ID | Ad | Source spend | Media | Billed cost | Meta results | Business results | CPA | "
          "Cost/retained | Revenue | ROAS | Contribution after ads | Meta/business | Evidence | Verdict |")
    print("|---" * 15 + "|")
    for row in report["rows"]:
        values = [ad_key(row["key"]) if isinstance(row["key"], tuple) else "legacy name", row["ad"],
                  fmt(row["spend"]), fmt(row["media"]), fmt(row["cost"]), count(row["meta_results"]),
                  count(row["results"]), fmt(row["cpa"]), fmt(row["retained_cost"]), fmt(row["revenue"]),
                  fmt(row["roas"], x=True), fmt(row["profit"]), fmt(row["over_report"], x=True),
                  row["state"], row["verdict"]]
        print("| " + " | ".join(markdown(value) for value in values) + " |")
    total = report["totals"]
    print(f"| | **Totals (observed business data)** | {fmt(total['spend'])} | {fmt(total['media'])} | "
          f"{fmt(total['cost'])} | {count(total['meta'])} | {count(total['results'])} | {fmt(total['cpa'])} | "
          f"| {fmt(total['revenue'])} | {fmt(total['roas'], x=True)} | {fmt(total['profit'])} | | | |")
    if report["meta_gaps"]:
        print("\nMeta keys without complete business results: "
              + ", ".join(markdown(key) for key in report["meta_gaps"]))
    if report["business_gaps"]:
        print("\nBusiness records outside the join:")
        counts = Counter(gap["reason"] for gap in report["business_gaps"])
        for reason, quantity in sorted(counts.items()):
            relevant = [gap for gap in report["business_gaps"] if gap["reason"] == reason]
            details = ", ".join(
                f"{markdown(gap['key']) + ' ' if gap['key'] else ''}(line {gap['line']}, "
                f"{count(gap['results'])} results)" for gap in relevant
            )
            print(f"- {reason}: {quantity} row(s) {details}")
    if report["mer"] is not None:
        print(f"\nMER (all channels, provided totals): {fmt(report['mer'], x=True)}.")
    if report["warnings"]:
        print("\nWarnings:")
        for warning in report["warnings"]:
            print(f"- {markdown(warning)}")


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        fields = reader.fieldnames or []
        if not fields or "" in fields or len(fields) != len(set(fields)):
            raise ValueError(f"{path}: CSV must have unique, nonempty headers")
        rows = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{path}:{reader.line_num}: wrong number of columns")
            rows.append({**row, "_line": reader.line_num})
        return rows


def selftest():
    meta = [{"ad_name": "A", "spend": "100", "meta_results": "12"}, {"ad_name": "B", "spend": "1.000,00"}]
    biz = [{"key": "A", "results": "10", "revenue": "400", "retained": "8"}, {"key": "Z", "results": "1"}]
    rows, totals, be, missing = build(meta, biz, margin=0.5)
    assert be == 2.0
    assert rows[0]["cpa"] == 10 and rows[0]["roas"] == 4 and rows[0]["retained_cost"] == 12.5
    assert rows[1]["results"] is None and rows[1]["verdict"] == "HOLD (missing business data)"
    assert totals["roas"] is None and missing == ["Z"]
    assert num("R$ 1.234,56") == 1234.56 and num("1,234.56") == 1234.56
    print("roi.py selftest OK")


def main(argv=None):
    configure_stdout()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--selftest", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    b = sub.add_parser("breakeven")
    b.add_argument("--margin", required=True)
    b.add_argument("--format", choices=("md", "json"), default="md")
    r = sub.add_parser("report")
    r.add_argument("--meta", required=True)
    r.add_argument("--biz", required=True)
    r.add_argument("--margin")
    r.add_argument("--tax")
    r.add_argument("--billing", choices=SPEND_BASES)
    r.add_argument("--tax-base", choices=("media", "total"), default="media")
    r.add_argument("--currency")
    r.add_argument("--target-cpa")
    r.add_argument("--as-of")
    r.add_argument("--lag-days", type=int)
    r.add_argument("--min-days", type=int)
    r.add_argument("--min-results", type=int)
    r.add_argument("--min-coverage")
    r.add_argument("--min-zero-spend")
    r.add_argument("--total-revenue", help="Same currency and period as total marketing spend (all channels)")
    r.add_argument("--total-marketing-spend", help="Total all-channel marketing spend")
    r.add_argument("--format", choices=("md", "json"), default="md")
    a = p.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.cmd:
        p.error("a command is required")
    try:
        if a.cmd == "breakeven":
            margin = number(a.margin, "margin", positive=True, maximum=1)
            be_val = rounded(1 / margin)
            if a.format == "json":
                print(emit_json({
                    "schema_version": SCHEMA_VERSION,
                    "margin": margin,
                    "breakeven_roas": be_val,
                }))
            else:
                print(f"Breakeven ROAS = 1 / {margin:.0%} = {fmt(1 / margin, x=True)}")
        else:
            options = vars(a).copy()
            fmt_mode = options.pop("format")
            for key in ("cmd", "selftest", "meta", "biz"):
                options.pop(key)
            report = measure(read_csv(a.meta), read_csv(a.biz), meta_path=a.meta, biz_path=a.biz, **options)
            if fmt_mode == "json":
                print(emit_json(json_payload(report)))
            else:
                print_report(report)
                for tz_warning in report["timezone_warnings"]:
                    print(f"Note: {tz_warning}", file=sys.stderr)
    except (ValueError, DecimalException, OSError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
