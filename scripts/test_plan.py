#!/usr/bin/env python3
"""Prepare a local ad experiment plan, validate volume/timezone/budget, and compute stdlib MDE & power."""
import argparse
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import re

from _cli import (
    SCHEMA_VERSION, configure_stdout, emit_json,
    local_date_with_warning, mature_after, parse_iso_date,
)


TYPES_BY_LANG = {
    "pt": {
        "single_variable": "A/B com uma variável",
        "concept": "A/B entre conceitos completos",
        "incrementality": "Estudo de incrementalidade com grupo de controle",
        "observational": "Comparação observacional",
    },
    "en": {
        "single_variable": "Single-variable A/B test",
        "concept": "Full-concept A/B test",
        "incrementality": "Incrementality lift study with holdout control",
        "observational": "Observational comparison",
    },
}
TYPES = TYPES_BY_LANG["pt"]

VOLUME_BY_LANG = {
    "pt": {
        "range_meets_goal": "faixa atinge o mínimo",
        "range_below_goal": "faixa abaixo do mínimo",
        "range_crosses_goal": "faixa inclui valores abaixo do mínimo",
    },
    "en": {
        "range_meets_goal": "range meets minimum",
        "range_below_goal": "range below minimum",
        "range_crosses_goal": "range crosses minimum",
    },
}
VOLUME = VOLUME_BY_LANG["pt"]

SME_WEEKLY_CONVERSIONS_FLOOR = Decimal("100")
HIGH_MDE_WARNING_THRESHOLD = 0.30


def normal_ppf(p):
    """Inverse standard normal CDF via Peter Acklam's rational approximation (error < 1.15e-9)."""
    if not (0.0 < p < 1.0):
        raise ValueError("probability must lie strictly between 0 and 1")
    a = (
        -3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
        1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
        6.680131188771972e01, -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
        -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03, 3.224671290700398e-01,
        2.445134137142996e00, 3.754408661907416e00,
    )
    p_low = 0.02425
    p_high = 1.0 - p_low
    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q) + 1.0
        )
    if p <= p_high:
        q = p - 0.5
        r = q * q
        return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
            (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r) + 1.0
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q) + 1.0
    )


def solve_two_proportion_mde(baseline_rate, n_per_arm, *, alpha=0.05, power=0.80):
    """Solve exact two-sided two-proportion z-test Minimum Detectable Effect via bisection."""
    if not (0.0 < baseline_rate < 1.0):
        raise ValueError("baseline_rate must be strictly between 0 and 1")
    if n_per_arm <= 0:
        raise ValueError("sample size per arm must be positive")
    if not (0.0 < alpha < 0.5):
        raise ValueError("alpha must be between 0 and 0.5")
    if not (0.5 <= power < 1.0):
        raise ValueError("power must be in [0.5, 1.0)")

    z_alpha = normal_ppf(1.0 - alpha / 2.0)
    z_beta = normal_ppf(power)

    def gap(delta):
        p1 = baseline_rate + delta
        pbar = 0.5 * (baseline_rate + p1)
        se_null = math.sqrt(2.0 * pbar * (1.0 - pbar) / n_per_arm)
        se_alt = math.sqrt((baseline_rate * (1.0 - baseline_rate) + p1 * (1.0 - p1)) / n_per_arm)
        return z_alpha * se_null + z_beta * se_alt - delta

    max_delta = 1.0 - baseline_rate
    if gap(max_delta) > 0:
        mde_abs = max_delta
        achievable = False
    else:
        lo, hi = 0.0, max_delta
        for _ in range(64):
            mid = 0.5 * (lo + hi)
            if gap(mid) > 0:
                lo = mid
            else:
                hi = mid
        mde_abs = 0.5 * (lo + hi)
        achievable = True

    # Reference required n per arm to detect a 20% relative lift
    p1_20 = min(0.999999, baseline_rate * 1.20)
    d20 = p1_20 - baseline_rate
    pbar20 = 0.5 * (baseline_rate + p1_20)
    req_n_20 = math.ceil(
        (
            z_alpha * math.sqrt(2.0 * pbar20 * (1.0 - pbar20))
            + z_beta * math.sqrt(baseline_rate * (1.0 - baseline_rate) + p1_20 * (1.0 - p1_20))
        ) ** 2 / (d20 ** 2)
    )
    return {
        "alpha": alpha,
        "power": power,
        "baseline_rate": baseline_rate,
        "n_per_arm": int(n_per_arm),
        "mde_absolute": round(mde_abs, 6),
        "mde_relative": round(mde_abs / baseline_rate, 6),
        "achievable": achievable,
        "required_n_per_arm_for_20pct_relative_lift": int(req_n_20),
    }


def object_field(parent, key):
    value = parent.get(key)
    if not isinstance(value, dict):
        raise ValueError(f"{key} deve ser um objeto")
    return value


def text_field(parent, key):
    value = parent.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} deve ser texto não vazio")
    return value.strip()


def decimal_field(parent, key, *, positive=False):
    raw = parent.get(key)
    if isinstance(raw, bool) or raw is None:
        raise ValueError(f"{key} deve ser um número {'positivo' if positive else 'não negativo'}")
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        raise ValueError(f"{key} deve ser um número {'positivo' if positive else 'não negativo'}") from None
    if not value.is_finite() or (value <= 0 if positive else value < 0):
        raise ValueError(f"{key} deve ser um número finito {'maior que zero' if positive else 'não negativo'}")
    return value


def integer_field(parent, key, minimum=0):
    value = parent.get(key)
    if type(value) is not int or value < minimum:
        raise ValueError(f"{key} deve ser inteiro ≥ {minimum}")
    return value


def calendar_date(parent, key):
    value = text_field(parent, key)
    try:
        return parse_iso_date(value, key)
    except ValueError:
        raise ValueError(f"{key} deve seguir AAAA-MM-DD") from None


def validate_timezone(tz_name):
    """Validate IANA timezone, UTC, or ±HH:MM offset (rejecting bogus zones like Mars/Olympus_Mons)."""
    try:
        local_date_with_warning("2026-01-01T12:00:00+00:00", tz_name)
    except ValueError as exc:
        raise ValueError(f"window.timezone inválido: {tz_name!r} ({exc})") from None
    return tz_name


def arms_for(plan, kind):
    control = text_field(plan, "control")
    variants = plan.get("variants")
    if not isinstance(variants, list) or not variants:
        raise ValueError("variants deve listar pelo menos um tratamento")
    arms = {control: {}}
    variable = None
    for variant in variants:
        if not isinstance(variant, dict):
            raise ValueError("cada variante deve ser um objeto")
        name = text_field(variant, "name")
        changes = object_field(variant, "changes")
        if name in arms or not changes or any(
            not key.strip() or not isinstance(value, str) or not value.strip() for key, value in changes.items()
        ):
            raise ValueError("cada variante deve ter nome distinto e mudanças descritas")
        if kind == "single_variable":
            if len(changes) != 1 or (variable is not None and variable not in changes):
                raise ValueError("single_variable deve alterar um mesmo campo por variante")
            variable = next(iter(changes))
        arms[name] = changes
    return arms


def forecast_arms(forecast, arms, days):
    rates = object_field(forecast, "events_per_day_by_arm")
    if set(rates) != set(arms):
        raise ValueError("events_per_day_by_arm deve cobrir exatamente o controle e as variantes")
    minimum = integer_field(forecast, "minimum_events_per_arm", 1)
    rows = {}
    weekly_low_total = Decimal("0")
    weekly_high_total = Decimal("0")
    for arm, rate in rates.items():
        if not isinstance(rate, dict):
            raise ValueError(f"declare low e high no prognóstico para {arm}")
        low, high = decimal_field(rate, "low"), decimal_field(rate, "high")
        if high < low:
            raise ValueError(f"high precisa ser ≥ low no prognóstico para {arm}")
        min_events, max_events = low * days, high * days
        weekly_low_total += low * Decimal(7)
        weekly_high_total += high * Decimal(7)
        volume = "range_meets_goal"
        if max_events < minimum:
            volume = "range_below_goal"
        elif min_events < minimum:
            volume = "range_crosses_goal"
        rows[arm] = {
            "projected_events_low": str(min_events),
            "projected_events_high": str(max_events),
            "volume": volume,
        }
    return minimum, rows, weekly_low_total, weekly_high_total


def optional_power_analysis(forecast, arms, days):
    if "baseline_rate" not in forecast or forecast["baseline_rate"] is None:
        return None
    baseline_rate = float(decimal_field(forecast, "baseline_rate", positive=True))
    if baseline_rate >= 1.0:
        raise ValueError("forecast.baseline_rate deve estar estritamente entre 0 e 1")

    n_per_arm = None
    if "expected_visitors_or_impressions_per_arm" in forecast and forecast["expected_visitors_or_impressions_per_arm"] is not None:
        n_per_arm = integer_field(forecast, "expected_visitors_or_impressions_per_arm", 1)
    elif "daily_exposure_by_arm" in forecast and forecast["daily_exposure_by_arm"] is not None:
        daily_exp = object_field(forecast, "daily_exposure_by_arm")
        if set(daily_exp) != set(arms):
            raise ValueError("forecast.daily_exposure_by_arm deve cobrir exatamente o controle e as variantes")
        arm_totals = []
        for arm, val in daily_exp.items():
            daily_val = decimal_field({arm: val}, arm, positive=True)
            arm_totals.append(int(daily_val * days))
        n_per_arm = min(arm_totals) if arm_totals else None
        if n_per_arm is not None and n_per_arm < 1:
            raise ValueError("forecast.daily_exposure_by_arm produz exposição < 1 por grupo")
    if n_per_arm is None:
        return None

    alpha = float(decimal_field({"alpha": forecast.get("alpha", "0.05")}, "alpha", positive=True))
    power = float(decimal_field({"power": forecast.get("power", "0.80")}, "power", positive=True))
    return solve_two_proportion_mde(baseline_rate, n_per_arm, alpha=alpha, power=power)


def build(plan, *, lang="pt"):
    if not isinstance(plan, dict) or type(plan.get("schema_version")) is not int or plan["schema_version"] != SCHEMA_VERSION:
        raise ValueError("schema_version deve ser 1")
    kind = text_field(plan, "type")
    if kind not in TYPES:
        raise ValueError(f"type deve ser um de {', '.join(TYPES)}")
    arms = arms_for(plan, kind)
    fixed = plan.get("fixed_settings")
    if not isinstance(fixed, list) or not fixed or any(not isinstance(item, str) or not item.strip() for item in fixed):
        raise ValueError("fixed_settings deve listar o que permanecerá constante")
    metric = object_field(plan, "primary_metric")
    metric_report = {key: text_field(metric, key) for key in ("name", "event", "source", "measurement_window")}
    if "source_kind" in metric:
        source_kind = text_field(metric, "source_kind")
        if source_kind not in ("business", "platform"):
            raise ValueError("primary_metric.source_kind deve ser business ou platform")
        metric_report["source_kind"] = source_kind
    if kind == "incrementality" and metric_report.get("source_kind") != "business":
        raise ValueError("incrementality exige um evento de negócio com primary_metric.source_kind=business")
    window = object_field(plan, "window")
    first, last = calendar_date(window, "start"), calendar_date(window, "end")
    days = (last - first).days + 1
    if days < 1:
        raise ValueError("window.end deve ser igual ou posterior a window.start")
    tz_name = validate_timezone(text_field(window, "timezone"))
    lag = integer_field(window, "conversion_lag_days")
    try:
        read_on = mature_after(last, lag)
    except OverflowError:
        raise ValueError("window.conversion_lag_days produz uma data fora da faixa do calendário") from None
    assignment = object_field(plan, "assignment")
    method = text_field(assignment, "method")
    if method != ("observational" if kind == "observational" else "randomized"):
        raise ValueError("assignment.method incompatível com o tipo de teste")
    eligibility = text_field(assignment, "eligibility")
    if eligibility not in ("confirmed", "pending", "ineligible"):
        raise ValueError("assignment.eligibility deve ser confirmed, pending ou ineligible")
    evidence = text_field(assignment, "evidence")
    assignment_report = {"method": method, "eligibility": eligibility, "evidence": evidence}
    if kind == "incrementality":
        assignment_report["holdout"] = text_field(assignment, "holdout")

    budget = object_field(plan, "budget")
    currency = text_field(budget, "currency")
    if not re.fullmatch("[A-Z]{3}", currency):
        raise ValueError("budget.currency deve seguir o formato ISO de três letras maiúsculas")
    planned = decimal_field(budget, "planned_total", positive=True)
    ceiling = decimal_field(budget, "maximum_total", positive=True)
    affordable = planned <= ceiling

    forecast = object_field(plan, "forecast")
    minimum, exposure, weekly_low, weekly_high = forecast_arms(forecast, arms, days)
    power_info = optional_power_analysis(forecast, arms, days)

    issues = []
    if not affordable:
        issues.append(
            "O orçamento planejado supera o teto informado."
            if lang == "pt" else
            "Planned budget exceeds the stated maximum ceiling."
        )
    if eligibility != "confirmed":
        if lang == "pt":
            issues.append("A elegibilidade para executar este desenho ainda não foi confirmada."
                          if eligibility == "pending" else "O desenho está marcado como inelegível.")
        else:
            issues.append("Account eligibility for this test design is still pending."
                          if eligibility == "pending" else "This test design is marked ineligible.")
    if any(row["volume"] == "range_below_goal" for row in exposure.values()):
        issues.append(
            "Mesmo a projeção alta fica abaixo do mínimo informado para pelo menos um grupo."
            if lang == "pt" else
            "Even the upper forecast falls below the declared minimum for at least one arm."
        )
    if any(row["volume"] == "range_crosses_goal" for row in exposure.values()):
        issues.append(
            "Pelo menos um grupo só alcança o mínimo informado na parte alta da projeção."
            if lang == "pt" else
            "At least one arm reaches the declared minimum only at the high end of the forecast."
        )

    if power_info is not None and (not power_info["achievable"] or power_info["mde_relative"] > HIGH_MDE_WARNING_THRESHOLD):
        issues.append(
            f"MDE relativo projetado é de {power_info['mde_relative']:.1%} (>30%): com {power_info['n_per_arm']:,} "
            f"observações/braço (taxa base {power_info['baseline_rate']:.2%}), o teste só detectaria saltos muito grandes. "
            f"Para detectar +20% relativo com poder de {power_info['power']:.0%}, seriam necessários ~"
            f"{power_info['required_n_per_arm_for_20pct_relative_lift']:,} por braço."
            if lang == "pt" else
            f"Projected relative MDE is {power_info['mde_relative']:.1%} (>30%): with {power_info['n_per_arm']:,} "
            f"observations/arm (baseline {power_info['baseline_rate']:.2%}), only very large lifts are detectable. "
            f"Detecting +20% relative lift at {power_info['power']:.0%} power requires ~"
            f"{power_info['required_n_per_arm_for_20pct_relative_lift']:,} per arm."
        )

    incrementality_guidance = None
    if kind == "incrementality":
        is_sme_low_vol = weekly_high < SME_WEEKLY_CONVERSIONS_FLOOR
        incrementality_guidance = {
            "tier": "sme_low_volume" if is_sme_low_vol else "enterprise_eligible",
            "projected_weekly_conversions_low": str(weekly_low),
            "projected_weekly_conversions_high": str(weekly_high),
            "threshold_weekly_conversions": int(SME_WEEKLY_CONVERSIONS_FLOOR),
        }
        if is_sme_low_vol:
            issues.append(
                f"Volume projetado ({weekly_low}–{weekly_high} conv./semana, abaixo de 100/semana) é insuficiente para "
                "poder estatístico em Conversion Lift nativo ou GeoLift. Para PMEs, prefira proxies estruturados "
                "(new-customer MER, holdout temporal controlado on/off ou Meta Incremental Attribution se elegível sem cost/bid cap)."
                if lang == "pt" else
                f"Projected weekly volume ({weekly_low}–{weekly_high} conv/week, below 100/week) lacks statistical power "
                "for native Conversion Lift or GeoLift. For SMEs, prefer structured proxies (new-customer MER, "
                "controlled temporal holdout, or Meta Incremental Attribution when eligible without bid/cost caps)."
            )

    forecast_out = {
        "basis": text_field(forecast, "basis"),
        "minimum_events_per_arm": minimum,
        "arms": exposure,
        "power_estimated": power_info is not None,
    }
    if power_info is not None:
        forecast_out["power_analysis"] = power_info

    out = {
        "schema_version": SCHEMA_VERSION,
        "version": SCHEMA_VERSION,
        "language": lang,
        "type": kind,
        "design": TYPES_BY_LANG[lang][kind],
        "status": "review" if issues else "planning_checks_met",
        "decision": text_field(plan, "decision"),
        "hypothesis": text_field(plan, "hypothesis"),
        "control": plan["control"],
        "arms": arms,
        "fixed_settings": fixed,
        "primary_metric": metric_report,
        "window": {
            "start": first.isoformat(), "end": last.isoformat(), "timezone": tz_name,
            "exposure_days": days, "conversion_lag_days": lag, "first_mature_read": read_on.isoformat(),
        },
        "assignment": assignment_report,
        "budget": {
            "currency": currency, "planned_total": str(planned), "maximum_total": str(ceiling),
            "within_ceiling": affordable,
        },
        "forecast": forecast_out,
        "stopping_rule": text_field(plan, "stopping_rule"),
        "inconclusive_action": text_field(plan, "inconclusive_action"),
        "issues": issues,
        "interpretation": interpretation(kind, lang=lang),
    }
    if incrementality_guidance is not None:
        out["incrementality_eligibility"] = incrementality_guidance
    return out


def interpretation(kind, *, lang="pt"):
    if lang == "en":
        guidance = {
            "single_variable": "Attribute differences to the isolated variable only if randomization, measurement, and fixed settings hold.",
            "concept": "Interpret results for the full concept package. Run a separate isolated A/B test to attribute a single element.",
            "incrementality": "Compare business outcomes across randomized groups and report uncertainty separately from attributed ROAS.",
            "observational": "Use observed differences to form hypotheses. Delivery, auction competition, audience, and edits can confound results.",
        }
        return [
            guidance[kind],
            "Confirm conversion lag maturity and observed minimum volume per arm before acting on the decision rule.",
            "Evaluate final readouts with test_eval.py (SRM check + 95% CI) before declaring a winner.",
        ]
    guidance = {
        "single_variable": "Interprete a diferença para a variável definida se a randomização, a medição e os controles forem preservados.",
        "concept": "Interprete a diferença para o conjunto do conceito. Para estimar um componente, planeje um novo A/B isolado.",
        "incrementality": "Compare desfechos de negócio entre os grupos conforme o desenho e reporte incerteza. Registre o resultado incremental separadamente do ROAS atribuído.",
        "observational": "Use diferenças observadas para formular hipóteses. Entrega, concorrência, público e outras mudanças podem explicar a diferença.",
    }
    return [
        guidance[kind],
        "Valide se a observação já amadureceu e se o volume real por grupo atende ao mínimo antes de aplicar a regra de decisão.",
        "Eventos projetados servem para triagem de volume. Poder estatístico exige taxa base, efeito mínimo relevante, variância e desenho amostral.",
    ]


def markdown(report):
    lang = report.get("language", "pt")
    vol_labels = VOLUME_BY_LANG.get(lang, VOLUME_BY_LANG["pt"])
    metric, window = report["primary_metric"], report["window"]
    budget, forecast = report["budget"], report["forecast"]
    assignment = report["assignment"]
    if lang == "en":
        lines = [
            f"# {report['design']}", "",
            f"- Decision · {report['decision']}",
            f"- Hypothesis · {report['hypothesis']}",
            f"- Primary outcome · {metric['name']} · event {metric['event']}",
            f"- Measurement · {metric['source']} · {metric['measurement_window']}",
            f"- Exposure · {window['start']} to {window['end']} ({window['timezone']})",
            f"- First mature read · {window['first_mature_read']} ({window['conversion_lag_days']} lag days)",
            f"- Eligibility · {assignment['eligibility']} · {assignment['evidence']}",
            f"- Planned total budget · {budget['currency']} {budget['planned_total']} "
            f"(ceiling {budget['currency']} {budget['maximum_total']})",
            "- Fixed settings",
        ]
    else:
        lines = [
            f"# {report['design']}", "",
            f"- Decisão · {report['decision']}",
            f"- Hipótese · {report['hypothesis']}",
            f"- Resultado principal · {metric['name']} · evento {metric['event']}",
            f"- Medição · {metric['source']} · {metric['measurement_window']}",
            f"- Exposição · {window['start']} a {window['end']} ({window['timezone']})",
            f"- Primeira leitura que considera o atraso · {window['first_mature_read']} ({window['conversion_lag_days']} dias)",
            f"- Elegibilidade · {assignment['eligibility']} · {assignment['evidence']}",
            f"- Verba total planejada · {budget['currency']} {budget['planned_total']} "
            f"(teto {budget['currency']} {budget['maximum_total']})",
            "- Condições fixas",
        ]
    lines.extend(f"  - {item}" for item in report["fixed_settings"])
    if "holdout" in assignment:
        lbl = "Holdout control" if lang == "en" else "Controle sem exposição"
        lines.append(f"- {lbl} · {assignment['holdout']}")
    lines.extend([
        "",
        "## Arms and Volume" if lang == "en" else "## Grupos e volume",
        "",
        f"{'Forecast basis' if lang == 'en' else 'Base da projeção'} · {forecast['basis']}",
        (
            f"Declared minimum of {forecast['minimum_events_per_arm']} events per arm."
            if lang == "en" else
            f"Mínimo informado de {forecast['minimum_events_per_arm']} eventos por grupo."
        ),
        "",
    ])
    for arm, changes in report["arms"].items():
        row = forecast["arms"][arm]
        ctrl_word = "control" if lang == "en" else "controle"
        label = ", ".join(f"{key} = {value}" for key, value in changes.items()) or ctrl_word
        to_word = "to" if lang == "en" else "a"
        ev_word = "events" if lang == "en" else "eventos"
        lines.append(
            f"- **{arm}** ({label}) · {row['projected_events_low']} {to_word} {row['projected_events_high']} {ev_word} · "
            f"{vol_labels[row['volume']]}"
        )
    if forecast.get("power_estimated") and forecast.get("power_analysis"):
        pa = forecast["power_analysis"]
        lines.extend(["", "## Statistical Power & MDE" if lang == "en" else "## Poder estatístico e MDE", ""])
        if lang == "en":
            lines.append(
                f"- Baseline rate {pa['baseline_rate']:.2%} · n={pa['n_per_arm']:,}/arm · "
                f"α={pa['alpha']} · power={pa['power']:.0%}"
            )
            lines.append(
                f"- Detectable MDE: **{pa['mde_absolute']*100:.2f} p.p.** (**{pa['mde_relative']:.1%}** relative lift) · "
                f"n/arm for +20% relative lift: {pa['required_n_per_arm_for_20pct_relative_lift']:,}"
            )
        else:
            lines.append(
                f"- Taxa base {pa['baseline_rate']:.2%} · n={pa['n_per_arm']:,}/grupo · "
                f"α={pa['alpha']} · poder={pa['power']:.0%}"
            )
            lines.append(
                f"- MDE detectável: **{pa['mde_absolute']*100:.2f} p.p.** (**{pa['mde_relative']:.1%}** de lift relativo) · "
                f"n/grupo para +20% relativo: {pa['required_n_per_arm_for_20pct_relative_lift']:,}"
            )
    lines.extend([
        "",
        "## Stopping Rule & Readout" if lang == "en" else "## Encerramento e leitura",
        "",
        f"- {'Stopping rule' if lang == 'en' else 'Regra de parada'} · {report['stopping_rule']}",
        f"- {'If inconclusive' if lang == 'en' else 'Se o resultado for inconclusivo'} · {report['inconclusive_action']}",
    ])
    lines.extend(f"- {item}" for item in [*report["issues"], *report["interpretation"]])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    args = parser.parse_args(argv)
    configure_stdout()
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        report = build(plan, lang=args.lang)
    except (OSError, ValueError, ArithmeticError) as error:
        parser.error(str(error))
    print(emit_json(report) if args.format == "json" else markdown(report))


if __name__ == "__main__":
    main()
