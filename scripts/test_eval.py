#!/usr/bin/env python3
"""Evaluate observed ad experiment readouts with maturity check, SRM chi-square test, and 95% CI."""
import argparse
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path

from _cli import (
    SCHEMA_VERSION, configure_stdout, emit_json,
    local_date_with_warning, mature_after, parse_iso_date,
)
from test_plan import normal_ppf


VERDICT_LABELS = {
    "pt": {
        "winner": "vencedor",
        "loser": "perdedor",
        "inconclusive": "inconclusivo",
        "srm_detected": "SRM detectado (randomização comprometida)",
        "immature": "imaturo (aguardar lag)",
    },
    "en": {
        "winner": "winner",
        "loser": "loser",
        "inconclusive": "inconclusive",
        "srm_detected": "SRM detected (randomization broken)",
        "immature": "immature (wait for lag)",
    },
}


def _gamma_p_series(a, x):
    """Regularized lower incomplete gamma P(a, x) via series expansion."""
    ap = a
    term = 1.0 / a
    total = term
    for _ in range(200):
        ap += 1.0
        term *= x / ap
        total += term
        if abs(term) < abs(total) * 1e-14:
            break
    return total * math.exp(-x + a * math.log(x) - math.lgamma(a))


def _gamma_q_cf(a, x):
    """Regularized upper incomplete gamma Q(a, x) via modified Lentz continued fraction."""
    fpmin = 1e-300
    b = x + 1.0 - a
    c = 1.0 / fpmin
    d = 1.0 / b
    h = d
    for i in range(1, 200):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fpmin:
            d = fpmin
        c = b + an / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def chi2_sf(stat, df):
    """Exact upper-tail p-value P(Chi2_df >= stat) using stdlib math."""
    if df < 1:
        raise ValueError("df must be >= 1")
    if stat <= 0.0:
        return 1.0
    if df == 1:
        return math.erfc(math.sqrt(stat / 2.0))
    if df == 2:
        return math.exp(-stat / 2.0)
    a = 0.5 * df
    x = 0.5 * stat
    if x < a + 1.0:
        return max(0.0, min(1.0, 1.0 - _gamma_p_series(a, x)))
    return max(0.0, min(1.0, _gamma_q_cf(a, x)))


def wilson_ci(conversions, n, z):
    p = conversions / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt(p * (1.0 - p) / n + (z * z) / (4.0 * n * n))) / denom
    return max(0.0, center - half), min(1.0, center + half)


def newcombe_diff_ci(conv_c, n_c, conv_v, n_v, *, alpha=0.05):
    """Newcombe-Wilson score CI for difference of two independent proportions (p_v - p_c)."""
    z = normal_ppf(1.0 - alpha / 2.0)
    p_c = conv_c / n_c
    p_v = conv_v / n_v
    l_c, u_c = wilson_ci(conv_c, n_c, z)
    l_v, u_v = wilson_ci(conv_v, n_v, z)
    diff = p_v - p_c
    delta_low = math.sqrt((p_v - l_v) ** 2 + (u_c - p_c) ** 2)
    delta_high = math.sqrt((u_v - p_v) ** 2 + (p_c - l_c) ** 2)
    return max(-1.0, diff - delta_low), min(1.0, diff + delta_high)


def two_proportion_test(conv_c, n_c, conv_v, n_v, *, alpha=0.05):
    p_c = conv_c / n_c
    p_v = conv_v / n_v
    abs_lift = p_v - p_c
    rel_lift = (abs_lift / p_c) if p_c > 0 else None
    p_pool = (conv_c + conv_v) / (n_c + n_v)
    se_pool = math.sqrt(p_pool * (1.0 - p_pool) * (1.0 / n_c + 1.0 / n_v))
    if se_pool > 0:
        z_score = abs_lift / se_pool
        p_value = math.erfc(abs(z_score) / math.sqrt(2.0))
    else:
        z_score = 0.0
        p_value = 1.0
    ci_low, ci_high = newcombe_diff_ci(conv_c, n_c, conv_v, n_v, alpha=alpha)
    rel_ci = [round(ci_low / p_c, 6), round(ci_high / p_c, 6)] if p_c > 0 else None
    return {
        "control_rate": round(p_c, 6),
        "variant_rate": round(p_v, 6),
        "absolute_lift": round(abs_lift, 6),
        "relative_lift": round(rel_lift, 6) if rel_lift is not None else None,
        "z_score": round(z_score, 4),
        "p_value": p_value,
        "ci_95_absolute": [round(ci_low, 6), round(ci_high, 6)],
        "ci_95_relative": rel_ci,
    }


def _text(parent, key, owner="input"):
    val = parent.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"{owner}.{key} must be a non-empty string")
    return val.strip()


def _int(parent, key, owner, *, minimum=0):
    val = parent.get(key)
    if type(val) is not int or val < minimum:
        raise ValueError(f"{owner}.{key} must be an integer >= {minimum}")
    return val


def _opt_decimal(parent, key, owner):
    raw = parent.get(key)
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError(f"{owner}.{key} must be numeric")
    try:
        d = Decimal(str(raw).strip())
    except InvalidOperation:
        raise ValueError(f"{owner}.{key} must be numeric") from None
    if not d.is_finite() or d < 0:
        raise ValueError(f"{owner}.{key} must be finite and non-negative")
    return d


def _parse_arm(raw, owner):
    if not isinstance(raw, dict):
        raise ValueError(f"{owner} must be an object")
    name = _text(raw, "name", owner)
    exposed = _int(raw, "assigned_or_exposed", owner, minimum=1)
    conversions = _int(raw, "conversions", owner, minimum=0)
    if conversions > exposed:
        raise ValueError(f"{owner}.conversions cannot exceed assigned_or_exposed")
    split_raw = raw.get("expected_split")
    if split_raw is None or isinstance(split_raw, bool):
        raise ValueError(f"{owner}.expected_split must be a number in (0, 1)")
    try:
        split = float(Decimal(str(split_raw).strip()))
    except InvalidOperation:
        raise ValueError(f"{owner}.expected_split must be a number in (0, 1)") from None
    if not math.isfinite(split) or not (0.0 < split < 1.0):
        raise ValueError(f"{owner}.expected_split must lie strictly between 0 and 1")
    spend = _opt_decimal(raw, "spend", owner)
    revenue = _opt_decimal(raw, "revenue", owner)
    return {
        "name": name,
        "assigned_or_exposed": exposed,
        "conversions": conversions,
        "expected_split": split,
        "spend": spend,
        "revenue": revenue,
    }


def evaluate(data, *, lang="pt"):
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != SCHEMA_VERSION:
        raise ValueError("schema_version must be 1")

    metric_name = _text(data, "metric_name")
    experiment_name = data.get("experiment_name")
    if experiment_name is not None and (not isinstance(experiment_name, str) or not experiment_name.strip()):
        raise ValueError("experiment_name must be a non-empty string when provided")

    end_date = parse_iso_date(data.get("end"), "end")
    lag_days = _int(data, "conversion_lag_days", "input", minimum=0)
    tz_name = _text(data, "timezone")
    captured_at = _text(data, "captured_at")
    captured_local, tz_warning = local_date_with_warning(captured_at, tz_name)
    mature_day = mature_after(end_date, lag_days)
    is_mature = captured_local >= mature_day

    alpha = float(_opt_decimal({"alpha": data.get("alpha", "0.05")}, "alpha", "input"))
    srm_alpha = float(_opt_decimal({"srm_alpha": data.get("srm_alpha", "0.01")}, "srm_alpha", "input"))
    if not (0.0 < alpha < 0.5) or not (0.0 < srm_alpha < 0.5):
        raise ValueError("alpha and srm_alpha must be strictly between 0 and 0.5")
    min_conv = _int({"minimum_conversions_per_arm": data.get("minimum_conversions_per_arm", 20)},
                    "minimum_conversions_per_arm", "input", minimum=1)

    control = _parse_arm(data.get("control"), "control")
    variants_raw = data.get("variants")
    if not isinstance(variants_raw, list) or not variants_raw:
        raise ValueError("variants must be a non-empty list")

    arms = [control]
    seen_names = {control["name"]}
    variants = []
    for idx, v_raw in enumerate(variants_raw, 1):
        v = _parse_arm(v_raw, f"variants[{idx}]")
        if v["name"] in seen_names:
            raise ValueError(f"duplicate arm name: {v['name']}")
        seen_names.add(v["name"])
        variants.append(v)
        arms.append(v)

    split_sum = sum(arm["expected_split"] for arm in arms)
    if abs(split_sum - 1.0) > 1e-4:
        raise ValueError(f"expected_split across control and variants must sum to 1.0 (got {split_sum:.6f})")

    # SRM Chi-Square Goodness-of-Fit test
    total_n = sum(arm["assigned_or_exposed"] for arm in arms)
    chi2_stat = 0.0
    srm_arms = []
    for arm in arms:
        expected_n = total_n * arm["expected_split"]
        observed_n = arm["assigned_or_exposed"]
        chi2_stat += ((observed_n - expected_n) ** 2) / expected_n
        srm_arms.append({
            "name": arm["name"],
            "observed": observed_n,
            "expected": round(expected_n, 2),
            "observed_share": round(observed_n / total_n, 6),
            "expected_share": arm["expected_split"],
        })
    df = len(arms) - 1
    srm_p = chi2_sf(chi2_stat, df)
    srm_detected = srm_p < srm_alpha

    def econ(arm):
        cpa = round(float(arm["spend"] / arm["conversions"]), 2) if arm["spend"] is not None and arm["conversions"] > 0 else None
        roas = round(float(arm["revenue"] / arm["spend"]), 2) if arm["revenue"] is not None and arm["spend"] else None
        return {
            "spend": float(arm["spend"]) if arm["spend"] is not None else None,
            "revenue": float(arm["revenue"]) if arm["revenue"] is not None else None,
            "cpa": cpa,
            "roas": roas,
        }

    variant_results = []
    for v in variants:
        stats = two_proportion_test(
            control["conversions"], control["assigned_or_exposed"],
            v["conversions"], v["assigned_or_exposed"],
            alpha=alpha,
        )
        small_sample = control["conversions"] < min_conv or v["conversions"] < min_conv
        if srm_detected:
            verdict = "srm_detected"
        elif not is_mature:
            verdict = "immature"
        elif small_sample:
            verdict = "inconclusive"
        elif stats["p_value"] < alpha and stats["absolute_lift"] > 0:
            verdict = "winner"
        elif stats["p_value"] < alpha and stats["absolute_lift"] < 0:
            verdict = "loser"
        else:
            verdict = "inconclusive"

        variant_results.append({
            "name": v["name"],
            "assigned_or_exposed": v["assigned_or_exposed"],
            "conversions": v["conversions"],
            "small_sample": small_sample,
            "economics": econ(v),
            **stats,
            "verdict": verdict,
        })

    if srm_detected:
        overall_verdict = "srm_detected"
    elif not is_mature:
        overall_verdict = "immature"
    elif any(v["verdict"] == "winner" for v in variant_results):
        overall_verdict = "winner"
    elif all(v["verdict"] == "loser" for v in variant_results):
        overall_verdict = "loser"
    else:
        overall_verdict = "inconclusive"

    notes = []
    if srm_detected:
        notes.append(
            f"SRM detectado (χ²={chi2_stat:.2f}, df={df}, p={srm_p:.2e} < {srm_alpha}): "
            "a divisão real de tráfego diverge da planejada. Não declare vencedor; investigue alocação/tracking."
            if lang == "pt" else
            f"SRM detected (chi2={chi2_stat:.2f}, df={df}, p={srm_p:.2e} < {srm_alpha}): "
            "observed traffic split diverges from expected split. Do not declare a winner; audit randomization/tracking."
        )
    if not is_mature:
        notes.append(
            f"Leitura prematura: captura local em {captured_local.isoformat()}, mas maturação completa ocorre em "
            f"{mature_day.isoformat()} ({lag_days} dias de lag após {end_date.isoformat()})."
            if lang == "pt" else
            f"Premature readout: captured locally on {captured_local.isoformat()}, while full maturity is on "
            f"{mature_day.isoformat()} ({lag_days} lag days after {end_date.isoformat()})."
        )
    if tz_warning:
        notes.append(tz_warning)

    return {
        "schema_version": SCHEMA_VERSION,
        "version": SCHEMA_VERSION,
        "language": lang,
        "experiment_name": experiment_name,
        "metric_name": metric_name,
        "overall_verdict": overall_verdict,
        "maturity": {
            "end": end_date.isoformat(),
            "conversion_lag_days": lag_days,
            "timezone": tz_name,
            "captured_at": captured_at,
            "captured_local_date": captured_local.isoformat(),
            "first_mature_read": mature_day.isoformat(),
            "mature": is_mature,
        },
        "srm": {
            "total_exposed": total_n,
            "chi2": round(chi2_stat, 4),
            "df": df,
            "p_value": srm_p,
            "srm_alpha": srm_alpha,
            "srm_detected": srm_detected,
            "arms": srm_arms,
        },
        "control": {
            "name": control["name"],
            "assigned_or_exposed": control["assigned_or_exposed"],
            "conversions": control["conversions"],
            "conversion_rate": round(control["conversions"] / control["assigned_or_exposed"], 6),
            "economics": econ(control),
        },
        "alpha": alpha,
        "minimum_conversions_per_arm": min_conv,
        "variants": variant_results,
        "notes": notes,
    }


def _md_cell(value):
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def markdown(report):
    lang = report.get("language", "pt")
    labels = VERDICT_LABELS.get(lang, VERDICT_LABELS["pt"])
    heading = report.get("experiment_name") or ("Leitura de experimento" if lang == "pt" else "Experiment Readout")
    srm = report["srm"]
    mat = report["maturity"]
    ctrl = report["control"]
    lines = [
        f"# {heading}",
        "",
        f"- {'Métrica' if lang == 'pt' else 'Metric'} · {report['metric_name']}",
        f"- {'Veredito geral' if lang == 'pt' else 'Overall verdict'} · **{labels[report['overall_verdict']]}**",
        (
            f"- Maturidade · {'maduro' if mat['mature'] else 'imaturo'} "
            f"(captura local {mat['captured_local_date']} vs. 1ª leitura madura {mat['first_mature_read']})"
            if lang == "pt" else
            f"- Maturity · {'mature' if mat['mature'] else 'immature'} "
            f"(local capture {mat['captured_local_date']} vs. first mature read {mat['first_mature_read']})"
        ),
        (
            f"- Checagem SRM · χ² = {srm['chi2']:.2f} (df={srm['df']}), p = {srm['p_value']:.4g} · "
            f"{'**SRM DETECTADO**' if srm['srm_detected'] else 'OK (sem evidência de SRM)'}"
            if lang == "pt" else
            f"- SRM check · chi2 = {srm['chi2']:.2f} (df={srm['df']}), p = {srm['p_value']:.4g} · "
            f"{'**SRM DETECTED**' if srm['srm_detected'] else 'OK (no SRM evidence)'}"
        ),
        "",
        f"- {'Controle' if lang == 'pt' else 'Control'} · **{ctrl['name']}** · "
        f"{ctrl['conversions']:,}/{ctrl['assigned_or_exposed']:,} ({ctrl['conversion_rate']:.2%})",
        "",
        (
            "| Variante | Conv./Exp. | Taxa | Lift abs. | Lift rel. | IC 95% abs. | p-valor | Veredito |"
            if lang == "pt" else
            "| Variant | Conv./Exp. | Rate | Abs. lift | Rel. lift | 95% Abs. CI | p-value | Verdict |"
        ),
        "|---|---:|---:|---:|---:|---|---:|---|",
    ]
    for v in report["variants"]:
        rel = f"{v['relative_lift']:+.1%}" if v["relative_lift"] is not None else "—"
        ci = f"[{v['ci_95_absolute'][0]*100:+.2f}, {v['ci_95_absolute'][1]*100:+.2f}] p.p."
        lines.append(
            f"| {_md_cell(v['name'])} | {v['conversions']:,}/{v['assigned_or_exposed']:,} | {v['variant_rate']:.2%} | "
            f"{v['absolute_lift']*100:+.2f} p.p. | {rel} | {ci} | {v['p_value']:.4g} | **{labels[v['verdict']]}** |"
        )
    if report["notes"]:
        lines.extend(["", "## Notas" if lang == "pt" else "## Notes", ""])
        for note in report["notes"]:
            lines.append(f"- {note}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", "--results", dest="input", required=True, type=Path)
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    args = parser.parse_args(argv)
    configure_stdout()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        report = evaluate(data, lang=args.lang)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(emit_json(report) if args.format == "json" else markdown(report))


if __name__ == "__main__":
    main()
