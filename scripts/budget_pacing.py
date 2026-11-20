#!/usr/bin/env python3
"""Track Meta Ads budget pacing, +75%/7x daily exposure overshoot risk, and prepaid Pix recharge timing."""

import argparse
from datetime import timedelta
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import sys

from _cli import SCHEMA_VERSION, configure_stdout, emit_json, parse_iso_date
from budget import billing_values, currency_code, daily_exposure, integer, number, rounded

ZERO = Decimal("0")


def analyze_pacing(data):
    """Compute pacing status, projected spend, Meta flexibility exposure, and prepaid recharge timing."""
    if not isinstance(data, dict):
        raise ValueError("input must be an object")

    currency = currency_code(data["currency"]) if data.get("currency") else None
    spend_to_date = number(data.get("spend_to_date"), "spend_to_date", minimum=0)
    days_elapsed = integer(data.get("days_elapsed"), "days_elapsed")
    total_days = integer(data.get("total_days"), "total_days", positive=True)
    if days_elapsed > total_days:
        raise ValueError("days_elapsed cannot exceed total_days")
    target_total = number(data.get("target_total"), "target_total", positive=True)

    days_remaining = total_days - days_elapsed
    remaining_target = target_total - spend_to_date

    raw_daily = data.get("daily_budget")
    if raw_daily is not None:
        daily_budget = number(raw_daily, "daily_budget", positive=True)
    elif days_remaining > 0 and remaining_target > 0:
        daily_budget = remaining_target / days_remaining
    else:
        daily_budget = target_total / total_days

    budget_sharing = bool(data.get("budget_sharing", False))
    safety_buffer_days = integer(data.get("safety_buffer_days", 2), "safety_buffer_days")

    as_of = parse_iso_date(data["as_of"], "as_of") if data.get("as_of") else None

    expected_spend = target_total * days_elapsed / total_days
    if days_elapsed == 0:
        pacing_ratio = None
        pacing_status = "not_started"
        avg_daily_spend = None
        projected_by_pace = rounded(spend_to_date + daily_budget * days_remaining)
    else:
        pacing_ratio = spend_to_date / expected_spend if expected_spend > 0 else None
        avg_daily_spend = spend_to_date / days_elapsed
        projected_by_pace = rounded(spend_to_date + avg_daily_spend * days_remaining)
        if pacing_ratio is None:
            pacing_status = "on_pace"
        elif pacing_ratio < Decimal("0.90"):
            pacing_status = "under_pacing"
        elif pacing_ratio > Decimal("1.10"):
            pacing_status = "over_pacing"
        else:
            pacing_status = "on_pace"

    projected_by_daily = rounded(spend_to_date + daily_budget * days_remaining)
    recommended_daily = (
        rounded(remaining_target / days_remaining)
        if days_remaining > 0 and remaining_target > 0
        else rounded(ZERO)
    )

    warnings = []
    if days_remaining > 0:
        exposure = daily_exposure(daily_budget, days_remaining, budget_sharing=budget_sharing)
        max_total_exposure = rounded(spend_to_date + exposure["max_window_exposure"])
        max_overshoot = rounded(max(ZERO, max_total_exposure - target_total))
        ceiling_overshoot_risk = max_total_exposure > target_total
        if ceiling_overshoot_risk:
            mult = exposure["single_day_multiplier"]
            w_mult = exposure["weekly_multiplier"]
            warnings.append(
                f"Meta daily flexibility ({mult:.2f}x/day, {w_mult:.1f}x/week) allows up to "
                f"{max_total_exposure:.2f} total spend across the remaining {days_remaining} day(s), "
                f"overshooting target_total ({target_total:.2f}) by up to {max_overshoot:.2f}. "
                "Consider lowering daily budget, switching to lifetime budget, or enforcing an account cap."
            )
    else:
        single_mult = Decimal("2.10") if budget_sharing else Decimal("1.75")
        weekly_mult = Decimal("8.4") if budget_sharing else Decimal("7")
        exposure = {
            "daily_budget": rounded(daily_budget),
            "days": 0,
            "budget_sharing": budget_sharing,
            "single_day_multiplier": single_mult,
            "weekly_multiplier": weekly_mult,
            "max_single_day": rounded(daily_budget * single_mult),
            "weekly_cap": rounded(daily_budget * weekly_mult),
            "nominal_total": rounded(ZERO),
            "max_window_exposure": rounded(ZERO),
            "overshoot_vs_nominal": rounded(ZERO),
        }
        max_total_exposure = rounded(spend_to_date)
        max_overshoot = rounded(max(ZERO, spend_to_date - target_total))
        ceiling_overshoot_risk = spend_to_date > target_total
        if ceiling_overshoot_risk:
            warnings.append(
                f"Period ended with spend_to_date ({spend_to_date:.2f}) exceeding target_total ({target_total:.2f})."
            )

    if remaining_target <= 0 and days_remaining > 0:
        warnings.append(
            f"Target total ({target_total:.2f}) is already reached with {days_remaining} day(s) left in the period."
        )

    tax_rate_raw = data.get("daily_tax_rate")
    tax_rate = number(tax_rate_raw, "daily_tax_rate", maximum=1) if tax_rate_raw is not None else None
    tax_base = data.get("tax_base", "total" if tax_rate is not None and currency == "BRL" else "media")
    if tax_base not in ("media", "total"):
        raise ValueError("tax_base must be media or total")
    if tax_rate is not None and tax_base == "total" and tax_rate == 1:
        raise ValueError("daily_tax_rate on total must be less than 1")

    prepaid_section = None
    if data.get("prepaid_balance") is not None:
        balance = number(data["prepaid_balance"], "prepaid_balance", minimum=0)
        burn = daily_budget if daily_budget > 0 else (avg_daily_spend or ZERO)
        days_nominal = (balance / burn) if burn > 0 else None
        max_day = exposure["max_single_day"]
        days_peak = (balance / max_day) if max_day > 0 else None
        whole_days_nominal = int(days_nominal) if days_nominal is not None else 0
        whole_days_peak = int(days_peak) if days_peak is not None else 0
        days_until_critical = max(0, whole_days_nominal - safety_buffer_days)
        days_until_critical_peak = max(0, whole_days_peak - safety_buffer_days)
        recharge_date = (as_of + timedelta(days=days_until_critical)) if as_of else None
        recharge_date_peak = (as_of + timedelta(days=days_until_critical_peak)) if as_of else None

        remaining_media_need = max(ZERO, min(remaining_target, daily_budget * days_remaining)
                                   if remaining_target > 0 else ZERO)
        top_up_media = rounded(max(ZERO, remaining_media_need - balance))
        if tax_rate is not None:
            _m, gross_deposit = billing_values(top_up_media, tax_rate, amount_basis="media", tax_base=tax_base)
            top_up_gross = rounded(gross_deposit)
        else:
            top_up_gross = None

        prepaid_section = {
            "prepaid_balance_media": rounded(balance),
            "safety_buffer_days": safety_buffer_days,
            "days_of_balance_nominal": rounded(days_nominal) if days_nominal is not None else None,
            "days_of_balance_at_peak": rounded(days_peak) if days_peak is not None else None,
            "days_until_critical_recharge": days_until_critical,
            "critical_recharge_date": recharge_date.isoformat() if recharge_date else None,
            "days_until_critical_recharge_at_peak": days_until_critical_peak,
            "critical_recharge_date_at_peak": recharge_date_peak.isoformat() if recharge_date_peak else None,
            "top_up_media_needed": top_up_media,
            "top_up_gross_deposit_needed": top_up_gross,
            "tax_rate": tax_rate,
            "tax_base": tax_base if tax_rate is not None else None,
        }
        if days_remaining > 0 and (days_until_critical == 0 or days_until_critical_peak == 0):
            warnings.append(
                f"Prepaid balance ({balance:.2f}) is within the {safety_buffer_days}-day safety buffer "
                f"(~{rounded(days_nominal):.2f} nominal days / ~{rounded(days_peak):.2f} peak days left). "
                "Recharge via Pix promptly to avoid zero-balance pause and learning reset."
            )

    return {
        "schema_version": SCHEMA_VERSION,
        "currency": currency,
        "as_of": as_of.isoformat() if as_of else None,
        "period": {
            "days_elapsed": days_elapsed,
            "days_remaining": days_remaining,
            "total_days": total_days,
        },
        "pacing": {
            "spend_to_date": rounded(spend_to_date),
            "expected_spend_to_date": rounded(expected_spend),
            "target_total": rounded(target_total),
            "remaining_target": rounded(remaining_target),
            "daily_budget": rounded(daily_budget),
            "avg_daily_spend": rounded(avg_daily_spend) if avg_daily_spend is not None else None,
            "recommended_daily_budget": recommended_daily,
            "pacing_ratio": rounded(pacing_ratio) if pacing_ratio is not None else None,
            "status": pacing_status,
            "projected_by_pace": projected_by_pace,
            "projected_by_daily_budget": projected_by_daily,
        },
        "meta_exposure": {
            "budget_sharing": budget_sharing,
            "single_day_multiplier": exposure["single_day_multiplier"],
            "weekly_multiplier": exposure["weekly_multiplier"],
            "max_single_day_spend": exposure["max_single_day"],
            "weekly_cap": exposure["weekly_cap"],
            "max_remaining_exposure": exposure["max_window_exposure"],
            "max_total_exposure": max_total_exposure,
            "ceiling_overshoot_risk": ceiling_overshoot_risk,
            "max_overshoot_amount": max_overshoot,
        },
        "prepaid": prepaid_section,
        "warnings": warnings,
    }


def render_markdown(report):
    unit = report["currency"] or "currency units"
    p = report["pacing"]
    per = report["period"]
    exp = report["meta_exposure"]
    lines = [
        f"# Budget Pacing Report ({unit})",
        "",
        f"- Period: {per['days_elapsed']}/{per['total_days']} days elapsed ({per['days_remaining']} remaining)"
        + (f" · As of {report['as_of']}" if report["as_of"] else ""),
        f"- Status: **{p['status']}**"
        + (f" (pacing ratio {p['pacing_ratio']:.2f}x)" if p["pacing_ratio"] is not None else ""),
        f"- Spend to date: {p['spend_to_date']:.2f} / {p['target_total']:.2f} {unit} "
        f"(expected so far: {p['expected_spend_to_date']:.2f}; remaining: {p['remaining_target']:.2f})",
        f"- Configured daily budget: {p['daily_budget']:.2f} {unit} · "
        f"Recommended daily for remainder: {p['recommended_daily_budget']:.2f} {unit}",
        f"- Projections: by current pace = {p['projected_by_pace']:.2f} {unit} · "
        f"by daily budget = {p['projected_by_daily_budget']:.2f} {unit}",
        "",
        "## Meta Daily Flexibility Exposure",
        f"- Mode: {'budget sharing (2.10x/day, 8.4x/week)' if exp['budget_sharing'] else 'standard (1.75x/day, 7.0x/week)'}",
        f"- Max single-day spend: {exp['max_single_day_spend']:.2f} {unit} · Weekly cap: {exp['weekly_cap']:.2f} {unit}",
        f"- Max total exposure (spend to date + remaining cap): {exp['max_total_exposure']:.2f} {unit}",
        f"- Ceiling overshoot risk: **{'YES' if exp['ceiling_overshoot_risk'] else 'NO'}** "
        f"(up to +{exp['max_overshoot_amount']:.2f} {unit} vs target)",
    ]
    pre = report["prepaid"]
    if pre is not None:
        lines.extend([
            "",
            "## Prepaid Pix / Balance Forecast",
            f"- Available media balance: {pre['prepaid_balance_media']:.2f} {unit} "
            f"(safety buffer: {pre['safety_buffer_days']} day(s))",
            f"- Runway: {pre['days_of_balance_nominal']:.2f} nominal day(s) / "
            f"{pre['days_of_balance_at_peak']:.2f} peak day(s)",
            f"- Critical recharge: in {pre['days_until_critical_recharge']} day(s)"
            + (f" ({pre['critical_recharge_date']})" if pre["critical_recharge_date"] else "")
            + f" · peak-safe: in {pre['days_until_critical_recharge_at_peak']} day(s)"
            + (f" ({pre['critical_recharge_date_at_peak']})" if pre["critical_recharge_date_at_peak"] else ""),
            f"- Top-up media needed for remainder: {pre['top_up_media_needed']:.2f} {unit}"
            + (f" · Gross deposit ({pre['tax_rate']:.2%} of {pre['tax_base']}): "
               f"{pre['top_up_gross_deposit_needed']:.2f} {unit}"
               if pre["top_up_gross_deposit_needed"] is not None else ""),
        ])
    if report["warnings"]:
        lines.extend(["", "## Warnings"])
        for warning in report["warnings"]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def main(argv=None):
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Optional JSON input file with pacing parameters")
    parser.add_argument("--spend-to-date")
    parser.add_argument("--days-elapsed", type=int)
    parser.add_argument("--total-days", type=int)
    parser.add_argument("--target-total")
    parser.add_argument("--daily-budget")
    parser.add_argument("--budget-sharing", action="store_true", default=None)
    parser.add_argument("--prepaid-balance")
    parser.add_argument("--daily-tax-rate")
    parser.add_argument("--tax-base", choices=("media", "total"))
    parser.add_argument("--safety-buffer-days", type=int)
    parser.add_argument("--currency", type=currency_code)
    parser.add_argument("--as-of", help="Reference date YYYY-MM-DD for calendar recharge dates")
    parser.add_argument("--format", choices=("md", "json"), default="md")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig")) if args.input else {}
        if not isinstance(data, dict):
            raise ValueError("JSON input must be an object")
        overrides = {
            "spend_to_date": args.spend_to_date,
            "days_elapsed": args.days_elapsed,
            "total_days": args.total_days,
            "target_total": args.target_total,
            "daily_budget": args.daily_budget,
            "budget_sharing": args.budget_sharing,
            "prepaid_balance": args.prepaid_balance,
            "daily_tax_rate": args.daily_tax_rate,
            "tax_base": args.tax_base,
            "safety_buffer_days": args.safety_buffer_days,
            "currency": args.currency,
            "as_of": args.as_of,
        }
        for key, value in overrides.items():
            if value is not None:
                data[key] = value
        report = analyze_pacing(data)
    except (OSError, ValueError, DecimalException) as exc:
        parser.error(str(exc))
    print(emit_json(report) if args.format == "json" else render_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
