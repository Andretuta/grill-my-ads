#!/usr/bin/env python3
"""Score a read-only Meta Ads audit with evidence coverage (stdlib only)."""

import argparse
import json
import sys
from pathlib import Path

from _cli import SCHEMA_VERSION, configure_stdout, emit_json, parse_iso_date
from budget import number

CAT = {"pixel": 0.30, "creative": 0.30, "structure": 0.20, "audience": 0.20}
CAT_ALIASES = {"compliance": "structure"}
SEV = {"critical": 5.0, "high": 3.0, "medium": 1.5, "low": 0.5}
RES = {"pass": 1.0, "warning": 0.5, "fail": 0.0}
GRADES = [(90, "A", "Excellent"), (75, "B", "Good"), (60, "C", "Needs improvement"),
          (40, "D", "Poor"), (0, "F", "Critical")]


def evaluate(checks):
    """Weight valid checks within each category, then weight categories independently."""
    if not isinstance(checks, list):
        raise ValueError("checks must be a list")
    categories = {
        key: {"valid": 0, "unknown": 0, "not_applicable": 0, "earned": 0.0, "possible": 0.0}
        for key in CAT
    }
    seen, issues, unverified, excluded, quick = set(), [], [], [], []
    compliance_mapped = []
    for index, check in enumerate(checks, 1):
        if not isinstance(check, dict):
            raise ValueError(f"check {index} must be an object")
        identifier = check.get("id", "")
        if not isinstance(identifier, str) or not identifier.strip() or identifier in seen:
            raise ValueError(f"check {index} must have a nonempty, unique id")
        seen.add(identifier)
        raw_category, severity, state = (str(check.get(key, "")).strip().lower()
                                         for key in ("category", "severity", "result"))
        category = CAT_ALIASES.get(raw_category, raw_category)
        if raw_category in CAT_ALIASES:
            compliance_mapped.append(identifier)
        if category not in CAT or severity not in SEV or state not in (*RES, "unknown", "not_applicable", "na"):
            raise ValueError(f"{identifier}: invalid category, severity or result")
        fix_time = number(check["fix_minutes"], f"{identifier} fix_minutes") if check.get("fix_minutes") is not None else None
        cat = categories[category]
        if state == "unknown":
            cat["unknown"] += 1
            unverified.append(check)
        elif state in {"not_applicable", "na"}:
            cat["not_applicable"] += 1
            excluded.append(check)
        else:
            weight = SEV[severity]
            cat["valid"] += 1
            cat["earned"] += RES[state] * weight
            cat["possible"] += weight
            if state in {"warning", "fail"}:
                issues.append(check)
            if state == "fail" and severity in {"critical", "high"} and fix_time is not None and fix_time <= 15:
                quick.append(check)

    valid = unknown = excluded_count = 0
    evidenced_cat_weight = eligible_cat_weight = weighted_points = 0.0
    missing_categories = []
    for category, cat in categories.items():
        valid += cat["valid"]
        unknown += cat["unknown"]
        excluded_count += cat["not_applicable"]
        score_val = 100 * cat.pop("earned") / cat["possible"] if cat["possible"] else None
        del cat["possible"]
        cat["score"] = round(score_val, 1) if score_val is not None else None
        if score_val is not None:
            evidenced_cat_weight += CAT[category]
            weighted_points += CAT[category] * score_val
        if score_val is not None or cat["unknown"] or not cat["not_applicable"]:
            eligible_cat_weight += CAT[category]
            if not cat["valid"] and not cat["unknown"]:
                missing_categories.append(category)
    raw_score = weighted_points / evidenced_cat_weight if evidenced_cat_weight else None
    if raw_score is not None:
        raw_score = min(100, max(0, raw_score))
    result = round(raw_score, 1) if raw_score is not None else None
    status = "no_data" if result is None else "provisional" if unknown or missing_categories else "complete"
    grade = next((letter, label) for lower, letter, label in GRADES if result >= lower) if status == "complete" else None
    notes = []
    if compliance_mapped:
        notes.append(
            f"Category alias 'compliance' on check(s) {', '.join(compliance_mapped)} was scored under 'structure'."
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "score": result, "grade": grade, "status": status, "categories": categories, "quick_wins": quick,
        "coverage": {
            "valid": valid, "unknown": unknown, "not_applicable": excluded_count,
            "checks": valid / (valid + unknown) if valid + unknown else None,
            "category_weight": evidenced_cat_weight / eligible_cat_weight if eligible_cat_weight else None,
        },
        "issues": sorted(issues, key=lambda check: (-SEV[check["severity"].strip().lower()],
                                                  check["result"].strip().lower() != "fail")),
        "unknown": unverified, "not_applicable": excluded, "missing_categories": missing_categories,
        "notes": notes,
    }


def score(checks):
    """Preserve the original tuple for callers; letter grade is absent until coverage is complete."""
    report = evaluate(checks)
    category_scores = {category: value["score"] for category, value in report["categories"].items()
                       if value["score"] is not None}
    grade = report["grade"] or (None, "Provisional" if report["status"] == "provisional" else "No data")
    return report["score"], grade, category_scores, report["quick_wins"]


def safe(value):
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def pct(value):
    return f"{value:.1%}" if value is not None else "—"


def print_checks(checks, title):
    if not checks:
        return
    print(f"\n## {title}\n| ID | Severity | Result | Check | Evidence or reason |\n|---|---|---|---|---|")
    for check in checks:
        evidence = check.get("evidence") or check.get("reason") or "—"
        values = (check["id"], check["severity"], check["result"], check.get("title", ""), evidence)
        print("| " + " | ".join(map(safe, values)) + " |")


def print_report(report, context):
    total = report["score"]
    if total is None:
        print("# Meta Ads health — insufficient evidence to score")
    elif report["status"] == "provisional":
        print(f"# Meta Ads health — {total:.1f}/100 provisional")
    else:
        grade, label = report["grade"]
        print(f"# Meta Ads health — {total:.1f}/100, grade {grade} ({label})")
    source = context.get("source")
    start, end = context.get("period_start"), context.get("period_end")
    if source:
        print(f"\nSource: {safe(source)}")
    if start:
        print(f"Period: {start} through {end}")
    coverage = report["coverage"]
    print(f"\nEvidence: {coverage['valid']} valid, {coverage['unknown']} unknown, "
          f"{coverage['not_applicable']} not applicable. Check coverage {pct(coverage['checks'])}. "
          f"Category weight with evidence {pct(coverage['category_weight'])}.")
    if report["missing_categories"]:
        print("Categories missing from the supplied checklist: " + ", ".join(report["missing_categories"]) + ".")
    for note in report.get("notes", []):
        print(f"Note: {safe(note)}")
    print("\n| Category | Weight | Score | Valid | Unknown | Not applicable |\n|---|---|---|---|---|---|")
    for category, values in report["categories"].items():
        score_text = values["score"] if values["score"] is not None else "—"
        print(f"| {category} | {CAT[category]:.0%} | {score_text} | {values['valid']} | "
              f"{values['unknown']} | {values['not_applicable']} |")
    print_checks(report["issues"], "Issues (most severe first)")
    print_checks(report["unknown"], "Missing evidence")
    print_checks(report["not_applicable"], "Checks that do not apply")
    if report["quick_wins"]:
        print("\n## Quick wins (Critical/High, up to 15 min)")
        for check in report["quick_wins"]:
            print(f"- {safe(check['id'])} {safe(check.get('title', ''))} (~{check['fix_minutes']} min)")


def selftest():
    checks = [
        {"id": "M01", "category": "pixel", "severity": "critical", "result": "pass"},
        {"id": "M02", "category": "pixel", "severity": "critical", "result": "fail", "fix_minutes": 15},
        {"id": "M25", "category": "creative", "severity": "critical", "result": "warning"},
        {"id": "M33", "category": "structure", "severity": "medium", "result": "na"},
        {"id": "M23", "category": "audience", "severity": "high", "result": "not_applicable"},
    ]
    total, grade, cats, quick = score(checks)
    assert total == 50 and grade[0] == "D"
    assert cats == {"pixel": 50.0, "creative": 50.0}
    assert [check["id"] for check in quick] == ["M02"]
    assert score(checks[:1])[1] == (None, "Provisional")
    comp = evaluate([{"id": "C01", "category": "compliance", "severity": "critical", "result": "pass"}])
    assert comp["categories"]["structure"]["valid"] == 1 and comp["notes"]
    print("audit_score.py selftest OK")


def main(argv=None):
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--format", choices=("md", "json"), default="md")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.file is None:
        parser.error("provide checks.json or --selftest")
    try:
        payload = json.loads(args.file.read_text(encoding="utf-8-sig"))
        context = payload if isinstance(payload, dict) else {}
        checks = context.get("checks") if isinstance(payload, dict) else payload
        if "period_start" in context or "period_end" in context:
            start = parse_iso_date(str(context.get("period_start")), "period_start")
            end = parse_iso_date(str(context.get("period_end")), "period_end")
            if start > end:
                raise ValueError("period_start is later than period_end")
        report = evaluate(checks)
        if args.format == "json":
            out = {
                "schema_version": SCHEMA_VERSION,
                "source": context.get("source"),
                "period_start": context.get("period_start"),
                "period_end": context.get("period_end"),
                **report,
            }
            print(emit_json(out))
        else:
            print_report(report, context)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
