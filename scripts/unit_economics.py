#!/usr/bin/env python3
"""Calculate acquisition limits from contribution, payment mix, ad-billing taxes, and retention."""

import argparse
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import sys

from _cli import SCHEMA_VERSION, configure_stdout, emit_json, parse_iso_date
from budget import BR_2026_TAX, BR_2026_TAX_BASE, billing_values, currency_code, integer, number, rounded

PAYMENT_FIELDS = ("gross_revenue", "refunds", "fees", "variable_costs")
ZERO = Decimal("0.00")


def _compute_payment_mix(mix_rows, gross_revenue):
    if not isinstance(mix_rows, list) or not mix_rows:
        raise ValueError("payment_mix must be a non-empty list of payment methods")
    total_share = Decimal("0")
    weighted_paid_rate = Decimal("0")
    weighted_discount = Decimal("0")
    weighted_refunds = Decimal("0")
    weighted_fees = Decimal("0")
    weighted_net = Decimal("0")
    breakdown = []
    warnings = []

    for index, item in enumerate(mix_rows, 1):
        if not isinstance(item, dict):
            raise ValueError(f"payment_mix[{index}] must be an object")
        method = str(item.get("method", "")).strip()
        if not method:
            raise ValueError(f"payment_mix[{index}].method must be non-empty")
        share = number(item.get("share"), f"payment_mix[{index}].share", positive=True, maximum=1)
        fee_rate = number(item.get("fee_rate", 0), f"payment_mix[{index}].fee_rate", maximum=1)
        anticipation = number(
            item.get("installment_anticipation_rate", 0),
            f"payment_mix[{index}].installment_anticipation_rate",
            maximum=1,
        )
        discount_rate = number(item.get("discount_rate", 0), f"payment_mix[{index}].discount_rate", maximum=1)
        unpaid_rate = number(
            item.get("expiration_or_unpaid_rate", 0),
            f"payment_mix[{index}].expiration_or_unpaid_rate",
            maximum=Decimal("0.9999"),
        )
        refund_rate = number(item.get("refund_rate", 0), f"payment_mix[{index}].refund_rate", maximum=1)

        total_share += share
        paid_rate = Decimal("1") - unpaid_rate
        after_discount = gross_revenue * (Decimal("1") - discount_rate)
        discount_amt = gross_revenue - after_discount
        collected = after_discount * paid_rate
        unpaid_loss = after_discount - collected
        refund_amt = collected * refund_rate
        net_rev = collected - refund_amt
        fee_amt = collected * (fee_rate + anticipation)

        weighted_paid_rate += share * paid_rate
        weighted_discount += share * discount_amt
        weighted_refunds += share * (unpaid_loss + refund_amt)
        weighted_fees += share * fee_amt
        weighted_net += share * net_rev

        breakdown.append({
            "method": method,
            "share": rounded(share),
            "paid_rate": rounded(paid_rate),
            "effective_fee_rate": rounded(fee_rate + anticipation),
            "discount_amount": rounded(discount_amt),
            "unpaid_loss": rounded(unpaid_loss),
            "refund_amount": rounded(refund_amt),
            "fee_amount": rounded(fee_amt),
            "net_revenue": rounded(net_rev),
        })
        if unpaid_rate > 0:
            warnings.append(
                f"Payment method {method!r} models {unpaid_rate:.1%} unpaid/expired orders; "
                "ensure Meta Purchase fires only on confirmed payment (webhook/CAPI paid), not on order/QR generation."
            )

    if abs(total_share - Decimal("1")) > Decimal("0.001"):
        raise ValueError(f"payment_mix shares must sum to 1.0 (got {total_share})")

    return {
        "weighted_paid_rate": rounded(weighted_paid_rate),
        "weighted_unpaid_rate": rounded(Decimal("1") - weighted_paid_rate),
        "blended_discount": rounded(weighted_discount),
        "blended_refunds_and_unpaid": rounded(weighted_refunds),
        "blended_fees": rounded(weighted_fees),
        "effective_net_revenue": rounded(weighted_net),
        "methods": breakdown,
    }, warnings


def payment(data, label, *, mix_summary=None, extra_variable_cost=ZERO):
    if not isinstance(data, dict):
        raise ValueError(f"{label} must contain gross_revenue, refunds, fees and variable_costs")
    if mix_summary is None:
        amounts = {key: number(data.get(key), f"{label}.{key}") for key in PAYMENT_FIELDS}
    else:
        gross = number(data.get("gross_revenue"), f"{label}.gross_revenue")
        fixed_refunds = number(data.get("refunds", 0), f"{label}.refunds")
        fixed_fees = number(data.get("fees", 0), f"{label}.fees")
        variable = number(data.get("variable_costs"), f"{label}.variable_costs")
        amounts = {
            "gross_revenue": gross,
            "refunds": mix_summary["blended_discount"] + mix_summary["blended_refunds_and_unpaid"] + fixed_refunds,
            "fees": mix_summary["blended_fees"] + fixed_fees,
            "variable_costs": variable,
        }
    if extra_variable_cost:
        amounts["variable_costs"] = amounts["variable_costs"] + extra_variable_cost
    if amounts["refunds"] > amounts["gross_revenue"]:
        raise ValueError(f"{label}.refunds cannot exceed gross revenue")
    amounts["net_revenue"] = amounts["gross_revenue"] - amounts["refunds"]
    amounts["contribution"] = amounts["net_revenue"] - amounts["fees"] - amounts["variable_costs"]
    return amounts


def _resolve_ad_billing(data, currency):
    preset = data.get("billing_preset")
    if preset is not None and preset not in ("br-2026",):
        raise ValueError("billing_preset must be br-2026")
    raw_rate = data.get("ad_billing_tax_rate")
    tax_base = data.get("tax_base")
    if preset == "br-2026":
        rate = number(raw_rate, "ad_billing_tax_rate", maximum=1) if raw_rate is not None else BR_2026_TAX
        base = tax_base or BR_2026_TAX_BASE
    elif raw_rate is not None:
        rate = number(raw_rate, "ad_billing_tax_rate", maximum=1)
        base = tax_base or ("total" if currency == "BRL" else "media")
    else:
        if tax_base is not None and tax_base not in ("media", "total"):
            raise ValueError("tax_base must be media or total")
        return None, None
    if base not in ("media", "total"):
        raise ValueError("tax_base must be media or total")
    if base == "total" and rate == 1:
        raise ValueError("ad_billing_tax_rate on total must be less than 1")
    return rate, base


def economics(amounts, acquisition_cost, *, tax_rate=None, tax_base=None):
    contribution = amounts["contribution"]
    max_cpa_billed = rounded(max(ZERO, contribution))
    if tax_rate is not None and max_cpa_billed > 0:
        media, _paid = billing_values(max_cpa_billed, tax_rate, amount_basis="paid", tax_base=tax_base)
        max_cpa_media = rounded(media)
    else:
        max_cpa_media = max_cpa_billed

    rounded_amounts = {key: rounded(val) for key, val in amounts.items()}
    result = {
        **rounded_amounts,
        "max_cpa": max_cpa_billed,
        "max_cpa_billed": max_cpa_billed,
        "max_cpa_media": max_cpa_media,
        "breakeven_roas_net": rounded(amounts["net_revenue"] / contribution) if contribution > 0 else None,
        "breakeven_roas_gross": rounded(amounts["gross_revenue"] / contribution) if contribution > 0 else None,
        "contribution_ltv_to_cac": rounded(contribution / acquisition_cost) if acquisition_cost else None,
    }
    return result


def retention_metadata(data):
    source_type = data.get("retention_type", "scenario")
    if source_type not in ("observed", "scenario"):
        raise ValueError("retention_type must be observed or scenario")
    if source_type == "scenario":
        return {"type": source_type}
    cohort = data.get("cohort")
    if not isinstance(cohort, dict) or not isinstance(cohort.get("source"), str) or not cohort["source"].strip():
        raise ValueError("observed retention requires cohort.source, cohort.size, cohort.period_start and cohort.period_end")
    size = integer(cohort.get("size"), "cohort.size", positive=True)
    start = parse_iso_date(str(cohort.get("period_start")), "cohort.period_start")
    end = parse_iso_date(str(cohort.get("period_end")), "cohort.period_end")
    if start > end:
        raise ValueError("cohort.period_start is later than cohort.period_end")
    return {"type": source_type, "cohort": {"source": cohort["source"], "size": size,
                                            "period_start": str(start), "period_end": str(end)}}


def analyze(data):
    if not isinstance(data, dict):
        raise ValueError("input must be an object")
    currency = currency_code(data.get("currency"))
    cost = data.get("acquisition_cost")
    cost = number(cost, "acquisition_cost", positive=True) if cost is not None else None
    tax_rate, tax_base = _resolve_ad_billing(data, currency)

    wa_cost_raw = data.get("whatsapp_followup_cost_per_acquired")
    wa_cost = number(wa_cost_raw, "whatsapp_followup_cost_per_acquired", minimum=0) if wa_cost_raw is not None else ZERO

    first_raw = data.get("first_payment")
    if not isinstance(first_raw, dict):
        raise ValueError("first_payment must contain gross_revenue, refunds, fees and variable_costs")

    warnings = []
    mix_summary = None
    if data.get("payment_mix") is not None:
        gross_rev = number(first_raw.get("gross_revenue"), "first_payment.gross_revenue")
        mix_summary, mix_warnings = _compute_payment_mix(data["payment_mix"], gross_rev)
        warnings.extend(mix_warnings)

    first = payment(first_raw, "first_payment", mix_summary=mix_summary, extra_variable_cost=wa_cost)
    retention = data.get("retention", [])
    if not isinstance(retention, list):
        raise ValueError("retention must be a list of consecutive monthly cohort rows")

    report = {
        "schema_version": SCHEMA_VERSION,
        "currency": currency,
        "acquisition_cost": rounded(cost) if cost is not None else None,
        "ad_billing": (
            {"tax_rate": tax_rate, "tax_base": tax_base} if tax_rate is not None else None
        ),
        "whatsapp_followup_cost_per_acquired": rounded(wa_cost) if wa_cost_raw is not None else None,
        "first_payment": economics(first, cost, tax_rate=tax_rate, tax_base=tax_base),
    }
    if mix_summary is not None:
        report["payment_mix"] = mix_summary
    if warnings:
        report["warnings"] = warnings
    if not retention:
        return report

    meta = retention_metadata(data)
    running = first.copy()
    periods, previous_share = [], Decimal("1")
    payback = 0 if cost is not None and first["contribution"] >= cost else None
    for month, row in enumerate(retention, 1):
        if not isinstance(row, dict):
            raise ValueError(f"retention row {month} must be an object")
        if integer(row.get("month"), "month", positive=True) != month:
            raise ValueError("retention months must be consecutive, starting at month 1 after the initial payment")
        share = number(row.get("retained_share"), f"month {month} retained_share", maximum=previous_share)
        amounts = payment(row, f"retention month {month}")
        amounts = {name: value * share for name, value in amounts.items()}
        running = {name: running[name] + amounts[name] for name in running}
        periods.append({
            "month": month,
            "retained_share": rounded(share),
            "payment_per_acquired_customer": {name: rounded(val) for name, val in amounts.items()},
            "cumulative_contribution": rounded(running["contribution"]),
        })
        if payback is None and cost is not None and running["contribution"] >= cost:
            payback = month
        previous_share = share
    report["retention"] = {
        **meta,
        "months_after_first_payment": len(periods),
        "periods": periods,
        "by_horizon": economics(running, cost, tax_rate=tax_rate, tax_base=tax_base),
        "payback_month": payback,
    }
    return report


def render_markdown(report):
    unit = report["currency"]
    fp = report["first_payment"]
    be_net = f"{fp['breakeven_roas_net']:.2f}x" if fp["breakeven_roas_net"] is not None else "—"
    be_gross = f"{fp['breakeven_roas_gross']:.2f}x" if fp["breakeven_roas_gross"] is not None else "—"
    lines = [
        f"# Unit Economics ({unit})",
        "",
        "## First Payment",
        f"- Gross revenue: {fp['gross_revenue']:.2f} {unit} · Net revenue: {fp['net_revenue']:.2f} {unit}",
        f"- Refunds/unpaid/discounts: {fp['refunds']:.2f} · Fees: {fp['fees']:.2f} · Variable costs: {fp['variable_costs']:.2f}",
        f"- Contribution: **{fp['contribution']:.2f} {unit}**",
        f"- Max CPA (billed): **{fp['max_cpa_billed']:.2f} {unit}** · Max CPA (Ads Manager media): **{fp['max_cpa_media']:.2f} {unit}**",
        f"- Breakeven ROAS (net / gross): {be_net} / {be_gross}",
    ]
    if report.get("ad_billing"):
        ab = report["ad_billing"]
        lines.append(f"- Ad billing tax model: {ab['tax_rate']:.2%} of {ab['tax_base']}")
    if report.get("payment_mix"):
        pm = report["payment_mix"]
        lines.extend([
            "",
            "## Payment Mix",
            f"- Weighted paid rate: {pm['weighted_paid_rate']:.1%} · Blended fees: {pm['blended_fees']:.2f} {unit} · "
            f"Blended refunds/unpaid: {pm['blended_refunds_and_unpaid']:.2f} {unit}",
        ])
    if report.get("retention"):
        ret = report["retention"]
        bh = ret["by_horizon"]
        lines.extend([
            "",
            f"## Retention ({ret['type']}, +{ret['months_after_first_payment']} month(s))",
            f"- Cumulative contribution: **{bh['contribution']:.2f} {unit}**",
            f"- Horizon max CPA (billed / media): **{bh['max_cpa_billed']:.2f}** / **{bh['max_cpa_media']:.2f} {unit}**",
            f"- Payback month: {ret['payback_month'] if ret['payback_month'] is not None else 'not reached'}",
        ])
    if report.get("warnings"):
        lines.extend(["", "## Warnings"])
        for warning in report["warnings"]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def main(argv=None):
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Unit economics JSON with first payment and optional retention data")
    parser.add_argument("--format", choices=("json", "md"), default="json")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        report = analyze(data)
        print(emit_json(report) if args.format == "json" else render_markdown(report))
    except (OSError, ValueError, DecimalException) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
