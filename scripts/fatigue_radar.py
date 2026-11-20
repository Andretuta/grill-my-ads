#!/usr/bin/env python3
"""Detect per-ad creative fatigue, auction inflation, and post-click funnel leaks from local time series."""
import argparse
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import re

from _cli import SCHEMA_VERSION, configure_stdout, emit_json, parse_iso_date


NUMERIC_FIELDS = (
    "spend", "impressions", "reach", "frequency", "link_clicks",
    "landing_page_views", "video_3s_views", "thruplays", "results", "revenue",
)
INTEGER_FIELDS = frozenset({
    "impressions", "reach", "link_clicks", "landing_page_views", "video_3s_views", "thruplays",
})
FATIGUE_STATUSES = {
    "creative limited": "Creative Limited",
    "creative fatigue": "Creative Fatigue",
    "normal": "normal",
}
DEFAULT_THRESHOLDS = {
    "min_impressions_per_window": 2000,
    "min_spend_per_window": Decimal("0"),
    "min_periods": 3,
    "fatigue_ctr_drop_pct": Decimal("0.20"),
    "fatigue_hook_drop_pct": Decimal("0.15"),
    "frequency_warning": Decimal("2.5"),
    "frequency_rise_pct": Decimal("0.15"),
    "cpm_inflation_pct": Decimal("0.20"),
    "lpv_drop_pct": Decimal("0.20"),
    "cvr_drop_pct": Decimal("0.25"),
}

STATE_LABELS = {
    "pt": {
        "healthy": "saudável",
        "creative_fatigue": "fadiga criativa",
        "auction_inflation": "inflação de leilão (CPM)",
        "landing_or_checkout_leak": "vazamento de página ou checkout",
        "insufficient_signal": "sinal insuficiente",
    },
    "en": {
        "healthy": "healthy",
        "creative_fatigue": "creative fatigue",
        "auction_inflation": "auction inflation (CPM)",
        "landing_or_checkout_leak": "landing page or checkout leak",
        "insufficient_signal": "insufficient signal",
    },
}


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _decimal(value, field, *, allow_none=True, allow_negative=False, integer=False):
    if value is None:
        if allow_none:
            return None
        raise ValueError(f"{field} is required")
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric")
    try:
        parsed = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValueError(f"{field} must be numeric") from None
    if not parsed.is_finite() or not math.isfinite(float(parsed)):
        raise ValueError(f"{field} must be finite")
    if not allow_negative and parsed < 0:
        raise ValueError(f"{field} must be non-negative")
    if integer and parsed != parsed.to_integral_value():
        raise ValueError(f"{field} must be an integer")
    return int(parsed) if integer else parsed


def _parse_fatigue_status(raw):
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("delivery_fatigue_status must be Creative Limited, Creative Fatigue, normal, or null")
    norm = raw.strip().casefold()
    if norm not in FATIGUE_STATUSES:
        raise ValueError("delivery_fatigue_status must be Creative Limited, Creative Fatigue, normal, or null")
    return FATIGUE_STATUSES[norm]


def _ratio(num, den, factor=1):
    if num is None or den is None or den == 0:
        return None
    return (Decimal(num) * Decimal(factor)) / Decimal(den)


def _rel_change(base, curr):
    if base is None or curr is None or base == 0:
        return None
    return (curr - base) / base


def _summarize_window(rows):
    def sum_field(key):
        vals = [row[key] for row in rows]
        if not vals or any(v is None for v in vals):
            return None
        return sum(vals)

    spend = sum_field("spend")
    impressions = sum_field("impressions")
    link_clicks = sum_field("link_clicks")
    lpv = sum_field("landing_page_views")
    v3s = sum_field("video_3s_views")
    thruplays = sum_field("thruplays")
    results = sum_field("results")
    revenue = sum_field("revenue")

    # Reach is non-additive across periods; expose per-period frequency summary instead.
    period_freqs = []
    for row in rows:
        if row["frequency"] is not None:
            period_freqs.append(row["frequency"])
        elif row["reach"] and row["impressions"] is not None:
            period_freqs.append(_ratio(row["impressions"], row["reach"]))
    latest_freq = period_freqs[-1] if period_freqs else None
    peak_freq = max(period_freqs) if period_freqs else None
    avg_freq = (sum(period_freqs) / Decimal(len(period_freqs))) if period_freqs else None

    cvr = _ratio(results, lpv) if lpv else _ratio(results, link_clicks)
    return {
        "periods": len(rows),
        "start": rows[0]["period_start"].isoformat(),
        "end": rows[-1]["period_end"].isoformat(),
        "spend": spend,
        "impressions": impressions,
        "link_clicks": link_clicks,
        "landing_page_views": lpv,
        "video_3s_views": v3s,
        "thruplays": thruplays,
        "results": results,
        "revenue": revenue,
        "cpm": _ratio(spend, impressions, 1000),
        "link_ctr": _ratio(link_clicks, impressions),
        "hook_rate": _ratio(v3s, impressions),
        "hold_rate": _ratio(thruplays, v3s),
        "lpv_rate": _ratio(lpv, link_clicks),
        "cvr": cvr,
        "cpa": _ratio(spend, results),
        "roas": _ratio(revenue, spend),
        "latest_frequency": latest_freq,
        "peak_frequency": peak_freq,
        "average_frequency": avg_freq,
    }


def _load_thresholds(raw):
    cfg = dict(DEFAULT_THRESHOLDS)
    if raw is None:
        return cfg
    if not isinstance(raw, dict):
        raise ValueError("thresholds must be an object")
    for key in ("min_impressions_per_window", "min_periods", "recent_periods"):
        if key in raw and raw[key] is not None:
            val = _decimal(raw[key], f"thresholds.{key}", allow_none=False, integer=True)
            if val <= 0:
                raise ValueError(f"thresholds.{key} must be positive")
            cfg[key] = val
    for key in (
        "min_spend_per_window", "fatigue_ctr_drop_pct", "fatigue_hook_drop_pct",
        "frequency_warning", "frequency_rise_pct", "cpm_inflation_pct",
        "lpv_drop_pct", "cvr_drop_pct",
    ):
        if key in raw and raw[key] is not None:
            cfg[key] = _decimal(raw[key], f"thresholds.{key}", allow_none=False)
    return cfg


def validate(data):
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != SCHEMA_VERSION:
        raise ValueError("schema_version must be 1")
    account_id = _text(data.get("account_id"), "account_id")
    currency = _text(data.get("currency"), "currency")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("currency must be a 3-letter uppercase ISO code")
    tz_name = _text(data.get("timezone"), "timezone")
    thresholds = _load_thresholds(data.get("thresholds"))

    ads_raw = data.get("ads")
    if not isinstance(ads_raw, list) or not ads_raw:
        raise ValueError("ads must be a non-empty list")

    ads = []
    seen_ids = set()
    for idx, ad in enumerate(ads_raw, 1):
        if not isinstance(ad, dict):
            raise ValueError(f"ads[{idx}] must be an object")
        ad_id = _text(ad.get("ad_id"), f"ads[{idx}].ad_id")
        if ad_id in seen_ids:
            raise ValueError(f"duplicate ad_id: {ad_id}")
        seen_ids.add(ad_id)
        ad_name = _text(ad.get("ad_name"), f"ads[{idx}].ad_name")
        ad_fatigue = _parse_fatigue_status(ad.get("delivery_fatigue_status"))
        series_raw = ad.get("series")
        if not isinstance(series_raw, list) or not series_raw:
            raise ValueError(f"{ad_id}: series must be a non-empty list")

        series = []
        prev_end = None
        for r_idx, row in enumerate(series_raw, 1):
            if not isinstance(row, dict):
                raise ValueError(f"{ad_id}.series[{r_idx}] must be an object")
            if "date" in row and "period_start" not in row:
                start = parse_iso_date(row["date"], f"{ad_id}.series[{r_idx}].date")
                end = start
            else:
                start = parse_iso_date(row.get("period_start"), f"{ad_id}.series[{r_idx}].period_start")
                end = parse_iso_date(row.get("period_end", row.get("period_start")), f"{ad_id}.series[{r_idx}].period_end")
            if end < start:
                raise ValueError(f"{ad_id}.series[{r_idx}]: period_end precedes period_start")
            if prev_end is not None and start <= prev_end:
                raise ValueError(f"{ad_id}.series[{r_idx}]: series rows must be strictly chronological and non-overlapping")
            prev_end = end

            parsed_row = {
                "period_start": start,
                "period_end": end,
                "spend": _decimal(row.get("spend"), f"{ad_id}.series[{r_idx}].spend", allow_none=False),
                "impressions": _decimal(row.get("impressions"), f"{ad_id}.series[{r_idx}].impressions", allow_none=False, integer=True),
                "delivery_fatigue_status": _parse_fatigue_status(row.get("delivery_fatigue_status")),
            }
            for field in NUMERIC_FIELDS[2:]:
                parsed_row[field] = _decimal(
                    row.get(field),
                    f"{ad_id}.series[{r_idx}].{field}",
                    allow_none=True,
                    allow_negative=(field == "revenue"),
                    integer=(field in INTEGER_FIELDS),
                )
            series.append(parsed_row)

        ads.append({
            "ad_id": ad_id,
            "ad_name": ad_name,
            "format": ad.get("format"),
            "objective": ad.get("objective"),
            "delivery_fatigue_status": ad_fatigue,
            "series": series,
        })

    baseline_ctx = data.get("account_baseline")
    if baseline_ctx is not None and not isinstance(baseline_ctx, dict):
        raise ValueError("account_baseline must be an object")
    return {
        "account_id": account_id,
        "currency": currency,
        "timezone": tz_name,
        "thresholds": thresholds,
        "account_baseline": baseline_ctx,
        "ads": ads,
    }


def _classify_ad(ad, thresholds, lang="pt"):
    series = ad["series"]
    n = len(series)
    native_statuses = [r["delivery_fatigue_status"] for r in series if r["delivery_fatigue_status"]]
    if ad["delivery_fatigue_status"]:
        native_statuses.append(ad["delivery_fatigue_status"])
    latest_native = native_statuses[-1] if native_statuses else None

    min_periods = thresholds["min_periods"]
    if n < min_periods:
        summary = _summarize_window(series)
        reason = (
            f"Apenas {n} período(s) na série (mínimo declarado: {min_periods})."
            if lang == "pt" else
            f"Only {n} period(s) in series (declared minimum: {min_periods})."
        )
        action = (
            "Acumule mais períodos antes de diagnosticar fadiga ou pausar o anúncio."
            if lang == "pt" else
            "Collect additional periods before diagnosing fatigue or pausing the ad."
        )
        return {
            "ad_id": ad["ad_id"],
            "ad_name": ad["ad_name"],
            "format": ad.get("format"),
            "status": "insufficient_signal",
            "native_fatigue_status": latest_native,
            "baseline": summary,
            "recent": None,
            "relative_changes": {},
            "reasons": [reason],
            "recommended_action": action,
        }

    recent_n = thresholds.get("recent_periods") or max(1, n // 3)
    if recent_n >= n:
        recent_n = 1
    base_rows = series[:-recent_n]
    recent_rows = series[-recent_n:]
    base = _summarize_window(base_rows)
    recent = _summarize_window(recent_rows)

    min_imp = thresholds["min_impressions_per_window"]
    min_spend = thresholds["min_spend_per_window"]
    if (
        base["impressions"] < min_imp
        or recent["impressions"] < min_imp
        or base["spend"] < min_spend
        or recent["spend"] < min_spend
    ):
        reason = (
            f"Volume abaixo do mínimo declarado ({min_imp} impressões e {min_spend} de gasto por janela): "
            f"baseline={base['impressions']} imp, recente={recent['impressions']} imp."
            if lang == "pt" else
            f"Volume below declared minimum ({min_imp} impressions and {min_spend} spend per window): "
            f"baseline={base['impressions']} imp, recent={recent['impressions']} imp."
        )
        action = (
            "Aguarde entrega suficiente antes de atribuir queda de desempenho a fadiga ou leilão."
            if lang == "pt" else
            "Wait for sufficient delivery before attributing changes to fatigue or auction pressure."
        )
        return {
            "ad_id": ad["ad_id"],
            "ad_name": ad["ad_name"],
            "format": ad.get("format"),
            "status": "insufficient_signal",
            "native_fatigue_status": latest_native,
            "baseline": base,
            "recent": recent,
            "relative_changes": {},
            "reasons": [reason],
            "recommended_action": action,
        }

    rel = {
        key: _rel_change(base[key], recent[key])
        for key in ("cpm", "link_ctr", "hook_rate", "hold_rate", "lpv_rate", "cvr", "cpa", "roas")
    }
    rel["frequency"] = _rel_change(base["average_frequency"], recent["latest_frequency"])

    ctr_drop = rel["link_ctr"] is not None and rel["link_ctr"] <= -thresholds["fatigue_ctr_drop_pct"]
    hook_drop = rel["hook_rate"] is not None and rel["hook_rate"] <= -thresholds["fatigue_hook_drop_pct"]
    attention_drop = ctr_drop or hook_drop

    freq_elevated = (
        recent["latest_frequency"] is not None
        and recent["latest_frequency"] >= thresholds["frequency_warning"]
    )
    freq_rising = (
        rel["frequency"] is not None
        and rel["frequency"] >= thresholds["frequency_rise_pct"]
    )
    freq_pressure = freq_elevated or freq_rising

    cpm_up = rel["cpm"] is not None and rel["cpm"] >= thresholds["cpm_inflation_pct"]
    lpv_drop = rel["lpv_rate"] is not None and rel["lpv_rate"] <= -thresholds["lpv_drop_pct"]
    cvr_drop = rel["cvr"] is not None and rel["cvr"] <= -thresholds["cvr_drop_pct"]
    post_click_leak = lpv_drop or cvr_drop

    reasons = []
    if latest_native == "Creative Fatigue" or (attention_drop and freq_pressure and not (cpm_up and not freq_elevated)):
        status = "creative_fatigue"
        if latest_native == "Creative Fatigue":
            reasons.append(
                "Flag nativo da Meta 'Creative Fatigue' ativo na entrega recente."
                if lang == "pt" else
                "Native Meta 'Creative Fatigue' delivery flag is active."
            )
        if freq_pressure and recent["latest_frequency"] is not None:
            reasons.append(
                f"Frequência subiu/atingiu {recent['latest_frequency']:.2f} (baseline {base['average_frequency']:.2f})."
                if lang == "pt" else
                f"Frequency rose/reached {recent['latest_frequency']:.2f} (baseline {base['average_frequency']:.2f})."
            )
        if hook_drop:
            reasons.append(
                f"Hook Rate caiu {rel['hook_rate']:.1%} ({base['hook_rate']:.1%} → {recent['hook_rate']:.1%})."
                if lang == "pt" else
                f"Hook Rate dropped {rel['hook_rate']:.1%} ({base['hook_rate']:.1%} -> {recent['hook_rate']:.1%})."
            )
        if ctr_drop:
            reasons.append(
                f"CTR de link caiu {rel['link_ctr']:.1%} ({base['link_ctr']:.2%} → {recent['link_ctr']:.2%})."
                if lang == "pt" else
                f"Link CTR dropped {rel['link_ctr']:.1%} ({base['link_ctr']:.2%} -> {recent['link_ctr']:.2%})."
            )
        if hook_drop:
            action = (
                "Produza novos ganchos nos primeiros 3 segundos e um novo ângulo/porta-voz; não apenas ajuste de cor ou headline."
                if lang == "pt" else
                "Introduce new first-3-second hooks and a genuinely distinct angle/spokesperson rather than minor tweaks."
            )
        else:
            action = (
                "Renove o conceito criativo (novo ângulo, formato ou oferta visual) para aliviar saturação de frequência."
                if lang == "pt" else
                "Refresh with a new creative concept (angle, format, or visual proof) to relieve frequency saturation."
            )
    elif post_click_leak and not attention_drop:
        status = "landing_or_checkout_leak"
        if lpv_drop:
            reasons.append(
                f"Taxa LPV/clique no link caiu {rel['lpv_rate']:.1%} ({base['lpv_rate']:.1%} → {recent['lpv_rate']:.1%}) "
                "enquanto o CTR permaneceu estável."
                if lang == "pt" else
                f"LPV/link-click rate fell {rel['lpv_rate']:.1%} ({base['lpv_rate']:.1%} -> {recent['lpv_rate']:.1%}) "
                "while CTR stayed stable."
            )
        if cvr_drop:
            reasons.append(
                f"Conversão pós-clique caiu {rel['cvr']:.1%} ({base['cvr']:.2%} → {recent['cvr']:.2%}) "
                "com atenção do anúncio preservada."
                if lang == "pt" else
                f"Post-click conversion fell {rel['cvr']:.1%} ({base['cvr']:.2%} -> {recent['cvr']:.2%}) "
                "while ad attention held steady."
            )
        action = (
            "Não troque o criativo ainda: audite velocidade da página, redirecionamentos (`landing_check.py`), "
            "checkout (Pix/cartão/frete), estoque e disparo do Pixel/CAPI."
            if lang == "pt" else
            "Do not blame the creative yet: audit page speed, redirects (`landing_check.py`), "
            "checkout friction, stockouts, and Pixel/CAPI event firing."
        )
    elif cpm_up and not attention_drop and not post_click_leak:
        status = "auction_inflation"
        reasons.append(
            f"CPM subiu {rel['cpm']:+.1%} ({base['cpm']:.2f} → {recent['cpm']:.2f}) enquanto CTR, Hook e pós-clique ficaram estáveis."
            if lang == "pt" else
            f"CPM rose {rel['cpm']:+.1%} ({base['cpm']:.2f} -> {recent['cpm']:.2f}) while CTR, Hook, and post-click rates remained stable."
        )
        action = (
            "Verifique mix de posicionamentos, sazonalidade de leilão e concorrência antes de pausar um criativo saudável."
            if lang == "pt" else
            "Inspect placement mix, auction seasonality, and competition before pausing a healthy creative."
        )
    else:
        status = "healthy"
        if latest_native == "Creative Limited":
            reasons.append(
                "Entrega saudável no período, mas com sinal precoce da Meta ('Creative Limited'): monitore frequência e prepare substitutos."
                if lang == "pt" else
                "Metrics are currently stable, but Meta's early 'Creative Limited' flag is active: prepare replacement concepts."
            )
            action = (
                "Mantenha veiculação e coloque 1–2 conceitos novos na fila de testes."
                if lang == "pt" else
                "Keep running while queuing 1–2 genuinely new concepts for testing."
            )
        else:
            reasons.append(
                "Sem sinal de fadiga criativa, inflação severa de CPM ou vazamento pós-clique vs. baseline próprio."
                if lang == "pt" else
                "No evidence of creative fatigue, severe CPM inflation, or post-click leak versus the ad's own baseline."
            )
            action = (
                "Manter acompanhamento na janela acordada; avaliar escala somente com dados maduros de negócio."
                if lang == "pt" else
                "Continue monitoring on the agreed cadence; consider scaling only with mature business outcomes."
            )

    return {
        "ad_id": ad["ad_id"],
        "ad_name": ad["ad_name"],
        "format": ad.get("format"),
        "status": status,
        "native_fatigue_status": latest_native,
        "baseline": base,
        "recent": recent,
        "relative_changes": {k: round(float(v), 4) if v is not None else None for k, v in rel.items()},
        "reasons": reasons,
        "recommended_action": action,
    }


def _round_metrics(mapping):
    if mapping is None:
        return None
    out = {}
    for key, val in mapping.items():
        if isinstance(val, Decimal):
            out[key] = round(float(val), 4)
        else:
            out[key] = val
    return out


def analyze(data, *, lang="pt"):
    parsed = validate(data)
    results = []
    counts = {
        "healthy": 0,
        "creative_fatigue": 0,
        "auction_inflation": 0,
        "landing_or_checkout_leak": 0,
        "insufficient_signal": 0,
    }
    for ad in parsed["ads"]:
        res = _classify_ad(ad, parsed["thresholds"], lang=lang)
        counts[res["status"]] += 1
        res["baseline"] = _round_metrics(res["baseline"])
        res["recent"] = _round_metrics(res["recent"])
        results.append(res)

    return {
        "schema_version": SCHEMA_VERSION,
        "version": SCHEMA_VERSION,
        "language": lang,
        "account_id": parsed["account_id"],
        "currency": parsed["currency"],
        "timezone": parsed["timezone"],
        "summary_counts": counts,
        "ads": results,
    }


def _md_cell(value):
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _fmt_pct(val):
    return f"{val:+.1%}" if val is not None else "—"


def markdown(report):
    lang = report.get("language", "pt")
    labels = STATE_LABELS.get(lang, STATE_LABELS["pt"])
    title = "# Radar de fadiga criativa e vazamento de funil" if lang == "pt" else "# Creative Fatigue & Funnel Leak Radar"
    counts = report["summary_counts"]
    lines = [
        title,
        "",
        f"- {'Conta' if lang == 'pt' else 'Account'} · `{report['account_id']}` · {report['currency']} ({report['timezone']})",
        "- " + " · ".join(f"{labels[k]}: **{v}**" for k, v in counts.items()),
        "",
        (
            "| Ad ID | Anúncio | Diagnóstico | Δ CPM | Δ CTR | Δ Hook | Δ LPV | Δ CVR | Freq. recente |"
            if lang == "pt" else
            "| Ad ID | Ad | Diagnosis | Δ CPM | Δ CTR | Δ Hook | Δ LPV | Δ CVR | Recent freq. |"
        ),
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for ad in report["ads"]:
        rc = ad["relative_changes"]
        freq = f"{ad['recent']['latest_frequency']:.2f}" if ad["recent"] and ad["recent"].get("latest_frequency") is not None else "—"
        lines.append(
            f"| `{_md_cell(ad['ad_id'])}` | {_md_cell(ad['ad_name'])} | **{labels[ad['status']]}** | "
            f"{_fmt_pct(rc.get('cpm'))} | {_fmt_pct(rc.get('link_ctr'))} | {_fmt_pct(rc.get('hook_rate'))} | "
            f"{_fmt_pct(rc.get('lpv_rate'))} | {_fmt_pct(rc.get('cvr'))} | {freq} |"
        )
    lines.extend(["", "## Diagnóstico detalhado" if lang == "pt" else "## Detailed Diagnosis"])
    for ad in report["ads"]:
        lines.extend(["", f"### {ad['ad_name']} (`{ad['ad_id']}`) · {labels[ad['status']]}"])
        for reason in ad["reasons"]:
            lines.append(f"- {reason}")
        lines.append(f"- **{'Ação recomendada' if lang == 'pt' else 'Recommended action'}:** {ad['recommended_action']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", "--series", dest="input", required=True, type=Path)
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    args = parser.parse_args(argv)
    configure_stdout()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        report = analyze(data, lang=args.lang)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(emit_json(report) if args.format == "json" else markdown(report))


if __name__ == "__main__":
    main()
