#!/usr/bin/env python3
"""Budget estimates, Meta daily flexibility exposure, and explicit media-versus-billing math (stdlib only)."""

import argparse
import re
import sys
from decimal import Decimal, DecimalException, ROUND_HALF_UP

from _cli import SCHEMA_VERSION, configure_stdout, emit_json

CENT = Decimal("0.01")
DEFAULT_STEP = Decimal("0.20")
BR_2026_TAX = Decimal("0.1215")
BR_2026_TAX_BASE = "total"
DAILY_FLEX_MULTIPLIER = Decimal("1.75")
WEEKLY_CAP_MULTIPLIER = Decimal("7")
BUDGET_SHARING_DAILY_MULTIPLIER = Decimal("2.10")
BUDGET_SHARING_WEEKLY_MULTIPLIER = Decimal("8.4")


def number(value, label, *, minimum=0, maximum=None, positive=False):
    try:
        result = Decimal(str(value).strip())
    except DecimalException as exc:
        raise ValueError(f"{label} must be numeric") from exc
    if not result.is_finite():
        raise ValueError(f"{label} must be finite")
    if minimum is not None and result < minimum or positive and result <= 0:
        raise ValueError(f"{label} must be {'positive' if positive else f'at least {minimum}'}")
    if maximum is not None and result > maximum:
        raise ValueError(f"{label} must be at most {maximum}")
    return result


def integer(value, label, *, positive=False):
    result = number(value, label, positive=positive)
    if result != result.to_integral_value():
        raise ValueError(f"{label} must be an integer")
    return int(result)


def currency_code(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z]{3}", value):
        raise ValueError("currency must be a three-letter uppercase currency code")
    return value


def rounded(amount):
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def to_minor_units(amount, minor_digits):
    value = number(amount, "amount")
    digits = integer(minor_digits, "minor digits")
    if digits > 3:
        raise ValueError("minor digits must be between 0 and 3")
    return int(value.scaleb(digits).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def to_cents(amount):
    return to_minor_units(amount, 2)


def daily_estimate(cpa, events=50, adsets=1, *, days=7):
    return (number(cpa, "CPA", positive=True) * integer(events, "events", positive=True)
            * integer(adsets, "ad sets", positive=True) / integer(days, "days", positive=True))


def min_daily(cpa, events=50, adsets=1, *, days=7):
    return float(rounded(daily_estimate(cpa, events, adsets, days=days)))


def billing_values(amount, tax, *, amount_basis, tax_base="media"):
    """Compute unrounded media spend and amount paid in the same currency.

    tax_base="media": paid = media * (1 + tax)
    tax_base="total": media = paid * (1 - tax)  [e.g. BR 2026 12.15% por dentro = 13.83% por fora]
    """
    value = number(amount, "amount")
    rate = number(tax, "tax", maximum=1)
    if amount_basis not in {"media", "paid"}:
        raise ValueError("amount basis must be media or paid")
    if tax_base not in {"media", "total"}:
        raise ValueError("tax base must be media or total")
    if tax_base == "total" and rate == 1:
        raise ValueError("tax on total must be less than 1")
    factor = 1 + rate if tax_base == "media" else 1 / (1 - rate)
    if amount_basis == "media":
        return value, value * factor
    return value / factor, value


def gross(amount, tax, prepaid=False, *, tax_base="media", amount_basis=None):
    basis = amount_basis if amount_basis is not None else ("paid" if prepaid else "media")
    media, paid = billing_values(amount, tax, amount_basis=basis, tax_base=tax_base)
    media, paid = rounded(media), rounded(paid)
    return {"paid": float(paid), "media": float(media), "tax": float(paid - media)}


def daily_exposure(daily, days, *, budget_sharing=False):
    """Model Meta's daily budget flexibility (+75%/day & 7x/week, or 210%/day & 8.4x/week with sharing)."""
    daily_amount = number(daily, "daily budget", positive=True)
    day_count = integer(days, "days", positive=True)
    single_mult = BUDGET_SHARING_DAILY_MULTIPLIER if budget_sharing else DAILY_FLEX_MULTIPLIER
    weekly_mult = BUDGET_SHARING_WEEKLY_MULTIPLIER if budget_sharing else WEEKLY_CAP_MULTIPLIER
    max_single_day = rounded(daily_amount * single_mult)
    weekly_cap = rounded(daily_amount * weekly_mult)
    nominal_total = rounded(daily_amount * day_count)
    full_weeks, rem_days = divmod(day_count, 7)
    rem_exposure = min(weekly_cap, daily_amount * single_mult * rem_days) if rem_days else Decimal(0)
    max_window = rounded(full_weeks * weekly_cap + rem_exposure)
    return {
        "daily_budget": rounded(daily_amount),
        "days": day_count,
        "budget_sharing": bool(budget_sharing),
        "single_day_multiplier": single_mult,
        "weekly_multiplier": weekly_mult,
        "max_single_day": max_single_day,
        "weekly_cap": weekly_cap,
        "nominal_total": nominal_total,
        "max_window_exposure": max_window,
        "overshoot_vs_nominal": rounded(max_window - nominal_total),
    }


def ladder_values(start, step=DEFAULT_STEP, steps=6, *, allow_aggressive_step=False):
    current = number(start, "start", positive=True)
    max_step = None if allow_aggressive_step else DEFAULT_STEP
    increase = number(step, "step", positive=True, maximum=max_step)
    count = integer(steps, "steps", positive=True)
    for index in range(count):
        yield index, rounded(current)
        current *= 1 + increase


def ladder(start, step=DEFAULT_STEP, steps=6, *, allow_aggressive_step=False):
    return [(index, float(value)) for index, value in ladder_values(
        start, step, steps, allow_aggressive_step=allow_aggressive_step
    )]


def selftest():
    assert to_cents(30) == 3000 and to_cents(30.5) == 3050 and to_cents("5.19") == 519
    assert min_daily(40) == 285.71
    assert min_daily(7, adsets=2) == 100.0
    # Generic tax_base="media"
    assert gross(100, 0.1215, prepaid=True, tax_base="media") == {"media": 89.17, "tax": 10.83, "paid": 100.00}
    assert gross(100, 0.1215, prepaid=False, tax_base="media")["paid"] == 112.15
    # Brazil 2026 tax_base="total" (12.15% por dentro = 13.83% por fora)
    assert gross(1000, "0.1215", amount_basis="paid", tax_base="total") == {
        "media": 878.50, "tax": 121.50, "paid": 1000.00,
    }
    assert gross(1000, "0.1215", amount_basis="media", tax_base="total") == {
        "media": 1000.00, "tax": 138.30, "paid": 1138.30,
    }
    exp = daily_exposure(100, 3)
    assert exp["max_single_day"] == Decimal("175.00")
    assert exp["weekly_cap"] == Decimal("700.00")
    assert exp["max_window_exposure"] == Decimal("525.00")
    exp_share = daily_exposure(100, 7, budget_sharing=True)
    assert exp_share["max_single_day"] == Decimal("210.00")
    assert exp_share["weekly_cap"] == Decimal("840.00")
    assert ladder(100, 0.2, 3) == [(0, 100), (1, 120.0), (2, 144.0)]
    assert ladder(30, 0.5, 2, allow_aggressive_step=True) == [(0, 30.0), (1, 45.0)]
    print("budget.py selftest OK")


def _add_format_arg(parser):
    parser.add_argument("--format", choices=("text", "json"), default="text")


def main(argv=None):
    configure_stdout()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--selftest", action="store_true")
    sub = p.add_subparsers(dest="cmd")

    m = sub.add_parser("min", help="Estimate daily media for an event-volume scenario")
    m.add_argument("--cpa", required=True)
    m.add_argument("--events", type=int, default=50)
    m.add_argument("--adsets", type=int, default=1)
    m.add_argument("--days", type=int, default=7)
    m.add_argument("--currency", type=currency_code)
    _add_format_arg(m)

    c = sub.add_parser("cents", help="Convert major units to minor units (two decimal places by default)")
    c.add_argument("amount")
    c.add_argument("--minor-digits", type=int, default=2)
    _add_format_arg(c)

    g = sub.add_parser("gross", help="Estimate media and billed amount with an explicit fee rate")
    g.add_argument("--amount", required=True)
    g.add_argument("--tax", help="Tax/fee rate as decimal (e.g. 0.1215). Optional if --preset is set.")
    g.add_argument("--tax-base", choices=("media", "total"), default=None)
    g.add_argument("--preset", choices=("br-2026",),
                   help="br-2026: 12.15%% por dentro (tax_base=total, ~13.83%% por fora; verify on your NFS-e)")
    basis = g.add_mutually_exclusive_group()
    basis.add_argument("--amount-basis", choices=("media", "paid"))
    basis.add_argument("--prepaid", action="store_true", help="Alias for --amount-basis paid")
    g.add_argument("--currency", type=currency_code)
    _add_format_arg(g)

    l = sub.add_parser("ladder", help="Model daily budget increases within or above the 20%% planning cap")
    l.add_argument("--start", required=True)
    l.add_argument("--step", default=DEFAULT_STEP)
    l.add_argument("--steps", type=int, default=6)
    l.add_argument("--allow-aggressive-step", action="store_true",
                   help="Allow step > 20%% (emits a learning-phase reset warning)")
    l.add_argument("--currency", type=currency_code)
    _add_format_arg(l)

    e = sub.add_parser("exposure", help="Model Meta daily budget flexibility (+75%%/7x or 210%%/8.4x with sharing)")
    e.add_argument("--daily", required=True)
    e.add_argument("--days", type=int, required=True)
    e.add_argument("--budget-sharing", action="store_true")
    e.add_argument("--currency", type=currency_code)
    _add_format_arg(e)

    a = p.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.cmd is None:
        p.error("a command is required")
    unit = getattr(a, "currency", None) or "currency units (unspecified)"
    fmt_mode = getattr(a, "format", "text")
    try:
        if a.cmd == "min":
            daily = daily_estimate(a.cpa, a.events, a.adsets, days=a.days)
            payload = {
                "schema_version": SCHEMA_VERSION,
                "command": "min",
                "currency": a.currency,
                "daily_media": rounded(daily),
                "total_media": rounded(daily * a.days),
                "events": a.events,
                "adsets": a.adsets,
                "days": a.days,
                "cpa": number(a.cpa, "CPA", positive=True),
                "note": "50 events over 7 days is a planning reference. Delivery varies by account.",
            }
            if fmt_mode == "json":
                print(emit_json(payload))
            else:
                print(f"Estimated daily media: {payload['daily_media']:.2f} {unit}/day")
                print(f"Estimated total: {payload['total_media']:.2f} {unit} across {a.days} days")
                print(f"Scenario: {a.events} events per ad set across {a.adsets} ad set(s) at CPA {a.cpa}.")
                print(payload["note"])
        elif a.cmd == "cents":
            minor = to_minor_units(a.amount, a.minor_digits)
            if fmt_mode == "json":
                print(emit_json({
                    "schema_version": SCHEMA_VERSION,
                    "command": "cents",
                    "amount": str(a.amount),
                    "minor_digits": a.minor_digits,
                    "minor_units": minor,
                }))
            else:
                print(minor)
        elif a.cmd == "gross":
            tax_value = a.tax
            tax_base = a.tax_base
            currency = a.currency
            if a.preset == "br-2026":
                if tax_value is None:
                    tax_value = BR_2026_TAX
                if tax_base is None:
                    tax_base = BR_2026_TAX_BASE
                if currency is None:
                    currency = "BRL"
                    unit = "BRL"
            else:
                if tax_value is None:
                    p.error("--tax is required unless --preset br-2026 is specified")
                if tax_base is None:
                    tax_base = "media"
            amount_basis = a.amount_basis or ("paid" if a.prepaid else "media")
            rate = number(tax_value, "tax", maximum=1)
            media, paid = billing_values(a.amount, rate, amount_basis=amount_basis, tax_base=tax_base)
            media, paid = rounded(media), rounded(paid)
            fee = rounded(paid - media)
            effective_on_media = (rate / (1 - rate)) if tax_base == "total" and rate < 1 else rate
            payload = {
                "schema_version": SCHEMA_VERSION,
                "command": "gross",
                "preset": a.preset,
                "currency": currency,
                "amount_basis": amount_basis,
                "tax_rate": rate,
                "tax_base": tax_base,
                "effective_markup_on_media": rounded(effective_on_media * Decimal("100")) / Decimal("100"),
                "paid": paid,
                "media": media,
                "fee": fee,
            }
            if fmt_mode == "json":
                print(emit_json(payload))
            else:
                print(f"Paid {paid:.2f} | media {media:.2f} | fee {fee:.2f} ({unit})")
                extra = (f" (~{effective_on_media:.2%} over media; verify exact rate on invoice/NFS-e)"
                         if tax_base == "total" else "")
                print(f"Input basis: {amount_basis}. Fee: {rate:.2%} of {tax_base}{extra}.")
        elif a.cmd == "ladder":
            step_dec = number(a.step, "step", positive=True)
            estimates = list(ladder_values(a.start, step_dec, a.steps,
                                           allow_aggressive_step=a.allow_aggressive_step))
            warnings = []
            if step_dec > DEFAULT_STEP:
                warnings.append(
                    f"Step {step_dec:.0%} exceeds the 20% conservative planning reference and may trigger "
                    "a learning-phase reset in mature ad sets; validate delivery and CPA closely."
                )
            if fmt_mode == "json":
                print(emit_json({
                    "schema_version": SCHEMA_VERSION,
                    "command": "ladder",
                    "currency": a.currency,
                    "step": step_dec,
                    "allow_aggressive_step": bool(a.allow_aggressive_step),
                    "steps": [{"step": idx, "daily_budget": val} for idx, val in estimates],
                    "warnings": warnings,
                }))
            else:
                print(f"| Step | Daily budget ({unit}) |\n|---|---|")
                for index, value in estimates:
                    print(f"| {index} | {value:.2f} |")
                for warning in warnings:
                    print(f"WARNING: {warning}")
                print("Review delivery and target CPA between steps. The 20% cap is a planning reference.")
        elif a.cmd == "exposure":
            exp = daily_exposure(a.daily, a.days, budget_sharing=a.budget_sharing)
            payload = {"schema_version": SCHEMA_VERSION, "command": "exposure", "currency": a.currency, **exp}
            if fmt_mode == "json":
                print(emit_json(payload))
            else:
                print(f"Daily budget: {exp['daily_budget']:.2f} {unit} over {exp['days']} day(s) "
                      f"(budget_sharing={exp['budget_sharing']})")
                print(f"Max single-day spend ({exp['single_day_multiplier']:.2f}x): {exp['max_single_day']:.2f} {unit}")
                print(f"Weekly cap ({exp['weekly_multiplier']:.1f}x Sun-Sat): {exp['weekly_cap']:.2f} {unit}")
                print(f"Nominal window total: {exp['nominal_total']:.2f} {unit} | "
                      f"Max window exposure: {exp['max_window_exposure']:.2f} {unit} "
                      f"(+{exp['overshoot_vs_nominal']:.2f} {unit})")
    except (ValueError, DecimalException) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
