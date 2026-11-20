#!/usr/bin/env python3
"""Compare equivalent local ad-report windows, separately from CRM outcomes."""
import argparse
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import re

from _cli import (
    SCHEMA_VERSION, check_attribution_window, configure_stdout,
    local_date_with_warning, mature_after, parse_iso_date,
)


DELIVERY_FIELDS = ("spend", "impressions", "link_clicks", "results", "attributed_revenue")
OPTIONAL_NUMERIC_DELIVERY_FIELDS = ("reach", "frequency", "landing_page_views", "video_3s_views", "thruplays")
INTEGER_DELIVERY_FIELDS = frozenset({"impressions", "link_clicks", "reach", "landing_page_views", "video_3s_views", "thruplays"})
FATIGUE_STATUSES = {
    "creative limited": "Creative Limited",
    "creative fatigue": "Creative Fatigue",
    "normal": "normal",
}
CRM_FIELDS = ("conversations", "qualified_leads", "opportunities", "sales", "revenue")

DELIVERY_LABELS_BY_LANG = {
    "pt": {
        "spend": "Gasto de mídia", "impressions": "Impressões", "link_clicks": "Cliques no link",
        "results": "Resultados atribuídos", "attributed_revenue": "Receita atribuída", "cpm": "CPM",
        "link_ctr": "CTR de link", "events_per_link_click": "Eventos atribuídos por clique no link",
        "cpa": "CPA atribuído", "roas": "ROAS atribuído",
        "reach": "Alcance", "frequency": "Frequência", "landing_page_views": "Visualizações de página",
        "lpv_rate": "Taxa LPV / clique no link", "video_3s_views": "Visualizações de vídeo (3s)",
        "thruplays": "ThruPlays", "hook_rate": "Hook Rate (3s / impressões)",
        "hold_rate": "Hold Rate (ThruPlay / 3s)",
    },
    "en": {
        "spend": "Media spend", "impressions": "Impressions", "link_clicks": "Link clicks",
        "results": "Attributed results", "attributed_revenue": "Attributed revenue", "cpm": "CPM",
        "link_ctr": "Link CTR", "events_per_link_click": "Attributed events per link click",
        "cpa": "Attributed CPA", "roas": "Attributed ROAS",
        "reach": "Reach", "frequency": "Frequency", "landing_page_views": "Landing page views",
        "lpv_rate": "LPV / link click rate", "video_3s_views": "3-second video plays",
        "thruplays": "ThruPlays", "hook_rate": "Hook Rate (3s / impressions)",
        "hold_rate": "Hold Rate (ThruPlay / 3s)",
    },
}
CORE_DELIVERY_KEYS = (
    "spend", "impressions", "link_clicks", "results", "attributed_revenue",
    "cpm", "link_ctr", "events_per_link_click", "cpa", "roas",
)
OPTIONAL_DISPLAY_KEYS = (
    "reach", "frequency", "landing_page_views", "lpv_rate",
    "video_3s_views", "thruplays", "hook_rate", "hold_rate",
)
DELIVERY_LABELS = DELIVERY_LABELS_BY_LANG["pt"]

CRM_LABELS_BY_LANG = {
    "pt": {
        "conversations": "Conversas", "qualified_leads": "Leads qualificados", "opportunities": "Oportunidades",
        "sales": "Vendas", "revenue": "Receita registrada", "qualified_per_conversation": "Qualificados por conversa",
        "sales_per_qualified": "Vendas por lead qualificado",
    },
    "en": {
        "conversations": "Conversations", "qualified_leads": "Qualified leads", "opportunities": "Opportunities",
        "sales": "Sales", "revenue": "Recorded revenue", "qualified_per_conversation": "Qualified per conversation",
        "sales_per_qualified": "Sales per qualified lead",
    },
}
CRM_LABELS = CRM_LABELS_BY_LANG["pt"]

COMPARABLE = ("account_id", "source", "timezone", "currency", "report_time_basis", "filters")
GOAL_COMPARABLE = ("objective", "event", "attribution_window")
CRM_COMPARABLE = ("source", "cohort_basis", "filters", "stage_definitions")
ROLLUP_LABELS = {"all", "total", "totals", "summary", "overall", "todos", "todas"}

EVIDENCE_LABELS_BY_LANG = {
    "pt": {
        "missing_delivery": "sem linhas de entrega",
        "provisional": "dados provisórios",
        "missing_delivery_metrics": "gasto ou impressões ausentes",
        "no_impressions": "zero impressões no recorte",
        "low_delivery": "entrega abaixo do mínimo declarado",
        "missing_results": "resultado sem dados no recorte",
        "zero_observed_results": "zero resultados atribuídos observados",
        "minimums_undeclared": "mínimos de entrega ou resultado sem definição",
        "small_sample": "volume de resultados abaixo do mínimo declarado",
        "volume_thresholds_met": "mínimos de entrega e resultado atingidos",
    },
    "en": {
        "missing_delivery": "missing delivery rows",
        "provisional": "provisional data",
        "missing_delivery_metrics": "missing spend or impressions",
        "no_impressions": "zero impressions in slice",
        "low_delivery": "delivery below declared minimum",
        "missing_results": "missing results in slice",
        "zero_observed_results": "zero attributed results observed",
        "minimums_undeclared": "minimum delivery or result thresholds undeclared",
        "small_sample": "result volume below declared minimum",
        "volume_thresholds_met": "delivery and result minimums met",
    },
}
EVIDENCE_LABELS = EVIDENCE_LABELS_BY_LANG["pt"]


def need(value, kind, field):
    if type(value) is not kind:
        raise ValueError(f"{field} deve ser {kind.__name__}")
    return value


def text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} deve ser texto não vazio")
    return value.strip()


def day(value, field):
    value = text(value, field)
    try:
        return parse_iso_date(value, field)
    except ValueError:
        raise ValueError(f"{field} deve seguir AAAA-MM-DD") from None


def capture_day(value, field, tz_name=None):
    value = text(value, field)
    try:
        if tz_name is not None:
            local, _warning = local_date_with_warning(value, tz_name)
            return local
        local, _warning = local_date_with_warning(value, "UTC")
        return local
    except ValueError:
        raise ValueError(f"{field} deve ser um timestamp ISO com offset no fuso do relatório") from None


def number(value, field):
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} deve ser um número decimal ou null")
    try:
        parsed = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"{field} deve ser um número decimal ou null") from None
    if not parsed.is_finite() or not math.isfinite(float(parsed)):
        raise ValueError(f"{field} deve ser um número finito")
    if parsed < 0 and field not in ("revenue", "attributed_revenue"):
        raise ValueError(f"{field} deve ser não negativo")
    if field in INTEGER_DELIVERY_FIELDS and parsed != parsed.to_integral_value():
        raise ValueError(f"{field} deve ser inteiro")
    if field in CRM_FIELDS[:-1] and parsed != parsed.to_integral_value():
        raise ValueError(f"{field} do CRM deve ser inteiro")
    return parsed


def positive_goal(config, field, *, integer=False):
    raw = config.get(field)
    if integer and raw is not None:
        need(raw, int, field)
    parsed = number(raw, field)
    if parsed is not None and parsed <= 0:
        raise ValueError(f"{field} deve ser maior que zero")
    return parsed


def goal_config(config):
    need(config, dict, "configuração de objetivo")
    validated = {key: text(config.get(key), key) for key in GOAL_COMPARABLE}
    validated.update({key: positive_goal(config, key) for key in ("target_cpa", "target_roas")})
    validated.update({key: positive_goal(config, key, integer=True)
                      for key in ("minimum_impressions", "minimum_results")})
    return validated


def parse_fatigue_status(raw):
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("delivery_fatigue_status deve ser Creative Limited, Creative Fatigue, normal ou null")
    norm = raw.strip().casefold()
    if norm not in FATIGUE_STATUSES:
        raise ValueError("delivery_fatigue_status deve ser Creative Limited, Creative Fatigue, normal ou null")
    return FATIGUE_STATUSES[norm]


def read_rows(rows, fields, dimensions, goals, *, optional_numeric=(), allow_fatigue=False):
    allowed = {"goal", *fields, *optional_numeric, *dimensions}
    if allow_fatigue:
        allowed.add("delivery_fatigue_status")
    observed = set()
    grouped = defaultdict(list)
    for row in need(rows, list, "linhas"):
        need(row, dict, "linha")
        if row.keys() - allowed:
            raise ValueError("linha tem colunas fora da granularidade declarada ou métricas desconhecidas")
        goal = text(row.get("goal"), "goal")
        if goal not in goals:
            raise ValueError(f"linha usa objetivo não declarado ({goal})")
        split = tuple(text(row.get(dim), dim).casefold() for dim in dimensions)
        if set(split) & ROLLUP_LABELS:
            raise ValueError("linha de total em uma exportação com recortes de entrega")
        key = (goal, *split)
        if key in observed:
            raise ValueError(f"linha duplicada para {key}")
        observed.add(key)
        values = {field: number(row.get(field), field) for field in (*fields, *optional_numeric)}
        if allow_fatigue:
            values["delivery_fatigue_status"] = parse_fatigue_status(row.get("delivery_fatigue_status"))
        grouped[goal].append((split, values))
    return grouped


def source_readiness(source, end, tz_name):
    complete = need(source.get("complete"), bool, "complete")
    lag = need(source.get("lag_days"), int, "lag_days")
    if lag < 0:
        raise ValueError("lag_days deve ser inteiro não negativo")
    captured_at = source.get("captured_at")
    captured_text = text(captured_at, "captured_at")
    try:
        captured, tz_warning = local_date_with_warning(captured_text, tz_name)
    except ValueError:
        raise ValueError("captured_at deve ser um timestamp ISO com offset no fuso do relatório") from None
    mature_day = mature_after(end, lag)
    issues = []
    if captured < mature_day:
        issues.append("Extração anterior ao fechamento e à maturação declarados.")
    if not complete:
        issues.append("Exportação marcada como incompleta.")
    result = {
        "captured_at": captured_at, "lag_days": lag, "complete": complete,
        "ready": not issues, "issues": issues,
    }
    if tz_warning:
        result["timezone_warning"] = tz_warning
    return result


def snapshot(data):
    need(data, dict, "exportação")
    if type(data.get("schema_version")) is not int or data["schema_version"] != SCHEMA_VERSION:
        raise ValueError("schema_version deve ser 1")
    metadata = {key: text(data.get(key), key) for key in COMPARABLE if key != "filters"}
    metadata["filters"] = need(data.get("filters"), dict, "filters")
    if not re.fullmatch("[A-Z]{3}", metadata["currency"]):
        raise ValueError("currency deve ter três letras maiúsculas")
    start, end = day(data.get("start"), "start"), day(data.get("end"), "end")
    if end < start:
        raise ValueError("end deve ser igual ou posterior a start")
    breakdown = text(data.get("breakdown"), "breakdown")
    dimensions = {"none": (), "platform": ("platform",), "placement": ("platform", "placement")}
    if breakdown not in dimensions:
        raise ValueError("breakdown deve ser none, platform ou placement")
    configs = need(data.get("goals"), dict, "goals")
    if not configs:
        raise ValueError("goals deve declarar pelo menos um objetivo")
    goals = {key: goal_config(value) for key, value in configs.items() if text(key, "chave de goals") == key}
    if len(goals) != len(configs):
        raise ValueError("os identificadores em goals devem estar sem espaços nas bordas")
    delivery = read_rows(
        data.get("delivery"), DELIVERY_FIELDS, dimensions[breakdown], goals,
        optional_numeric=OPTIONAL_NUMERIC_DELIVERY_FIELDS, allow_fatigue=True,
    )
    readiness = source_readiness(data, end, metadata["timezone"])
    crm = data.get("crm")
    crm_report = None
    if crm is not None:
        need(crm, dict, "crm")
        definitions = need(crm.get("stage_definitions"), dict, "crm.stage_definitions")
        if definitions.keys() - set(CRM_FIELDS[:-1]) or not definitions:
            raise ValueError("crm.stage_definitions deve descrever os estágios do CRM exportados")
        definitions = {key: text(value, key) for key, value in definitions.items()}
        crm_rows = read_rows(crm.get("rows"), CRM_FIELDS, (), goals)
        for entries in crm_rows.values():
            if any(entries[0][1][key] is not None and key not in definitions for key in CRM_FIELDS[:-1]):
                raise ValueError("cada estágio numérico do CRM exige uma definição")
        crm_report = {
            "metadata": {"source": text(crm.get("source"), "crm.source"),
                         "cohort_basis": text(crm.get("cohort_basis"), "crm.cohort_basis"),
                         "filters": need(crm.get("filters"), dict, "crm.filters"),
                         "stage_definitions": definitions},
            "readiness": source_readiness(crm, end, metadata["timezone"]),
            "rows": crm_rows,
        }
    changes = []
    for change in need(data.get("changes", []), list, "changes"):
        need(change, dict, "entrada de changes")
        timestamp = day(change.get("date"), "changes.date")
        changes.append({"date": timestamp.isoformat(), "scope": text(change.get("scope"), "changes.scope"),
                        "description": text(change.get("description"), "changes.description")})
    return {"metadata": metadata, "start": start, "end": end, "breakdown": breakdown, "goals": goals,
            "delivery": delivery, "readiness": readiness, "crm": crm_report, "changes": changes}


def ratio(numerator, denominator, factor=1):
    return numerator * factor / denominator if numerator is not None and denominator else None


def aggregate(rows, fields):
    totals = {}
    for field in fields:
        values = [metrics[field] for _, metrics in rows]
        totals[field] = sum(values) if values and None not in values else None
    return totals


def delivery_metrics(rows):
    totals = aggregate(rows, (*DELIVERY_FIELDS, "landing_page_views", "video_3s_views", "thruplays"))
    spend, impressions, clicks, results, revenue = (totals[field] for field in DELIVERY_FIELDS)
    lpv = totals["landing_page_views"]
    v3s = totals["video_3s_views"]
    thruplays = totals["thruplays"]

    # Reach and frequency are non-additive across distinct slices/placements; keep only for single-row scopes.
    reach = None
    frequency = None
    if len(rows) == 1:
        row_metrics = rows[0][1]
        reach = row_metrics.get("reach")
        frequency = row_metrics.get("frequency")
        if frequency is None and reach and impressions is not None:
            frequency = ratio(impressions, reach)

    return {
        **totals,
        "reach": reach,
        "frequency": frequency,
        "cpm": ratio(spend, impressions, 1000),
        "link_ctr": ratio(clicks, impressions),
        "events_per_link_click": ratio(results, clicks),
        "cpa": ratio(spend, results),
        "roas": ratio(revenue, spend),
        "lpv_rate": ratio(lpv, clicks),
        "hook_rate": ratio(v3s, impressions),
        "hold_rate": ratio(thruplays, v3s),
    }


def collect_fatigue_flags(rows):
    flags = []
    for split, metrics in rows:
        status = metrics.get("delivery_fatigue_status")
        if status in ("Creative Limited", "Creative Fatigue"):
            flags.append({"scope": list(split) or ["goal"], "status": status})
    return flags


def crm_metrics(rows):
    totals = aggregate(rows, CRM_FIELDS)
    return {
        **totals,
        "qualified_per_conversation": ratio(totals["qualified_leads"], totals["conversations"]),
        "sales_per_qualified": ratio(totals["sales"], totals["qualified_leads"]),
    }


def split_groups(rows, length):
    grouped = defaultdict(list)
    for split, metrics in rows:
        if len(split) >= length:
            grouped[split[:length]].append((split, metrics))
    return grouped


def mismatches(previous, current, fields):
    if previous is None or current is None:
        return ["A definição ou exportação está ausente em um dos períodos."]
    return [f"Definições diferentes em {field}." for field in fields if previous[field] != current[field]]


def compare(previous, current, reasons, ready, metrics_fn, fields):
    a, b = metrics_fn(previous), metrics_fn(current)
    evidence = [*reasons]
    if not previous or not current:
        evidence.append("Faltam linhas em um dos períodos para este recorte.")
    if not ready:
        evidence.append("Uma ou ambas as extrações ainda são provisórias.")
    change = None if evidence else {
        key: b[key] - a[key] if a[key] is not None and b[key] is not None else None for key in a
    }
    return {
        "previous": a, "current": b, "delta": change, "comparison_issues": evidence,
        "missing_previous_fields": [key for key in fields if a[key] is None],
        "missing_current_fields": [key for key in fields if b[key] is None],
    }


def assess_goal(rows, metrics, config, ready):
    if not rows:
        return "missing_delivery", {}
    if not ready:
        return "provisional", {}
    if any(metrics[key] is None for key in ("spend", "impressions")):
        return "missing_delivery_metrics", {}
    if metrics["impressions"] == 0:
        return "no_impressions", {}
    if config["minimum_impressions"] is not None and metrics["impressions"] < config["minimum_impressions"]:
        return "low_delivery", {}
    if metrics["results"] is None:
        return "missing_results", {}
    if metrics["results"] == 0:
        return "zero_observed_results", {}
    if config["minimum_results"] is None or config["minimum_impressions"] is None:
        return "minimums_undeclared", {}
    if metrics["results"] < config["minimum_results"]:
        return "small_sample", {}
    targets = {}
    for metric, meets in (("cpa", lambda value, target: value <= target), ("roas", lambda value, target: value >= target)):
        target = config[f"target_{metric}"]
        if target is not None and metrics[metric] is not None:
            targets[metric] = "met" if meets(metrics[metric], target) else "missed"
    return "volume_thresholds_met", targets


def potential_reasons(delivery, previous_state, current_state, targets, splits):
    statuses = {
        "missing_delivery": "Confirme se a exportação inclui este objetivo.",
        "provisional": "Repita a leitura quando a exportação estiver completa e o atraso tiver passado.",
        "missing_delivery_metrics": "Confirme gasto e impressões antes de diagnosticar entrega.",
        "no_impressions": "Investigue por que o objetivo teve zero impressões no recorte.",
        "low_delivery": "Confira a distribuição de entrega nos recortes e as mudanças de veiculação.",
        "missing_results": "Confirme se a exportação inclui o evento e se a medição está funcionando.",
        "zero_observed_results": "Verifique evento, destino e perdas no funil antes de concluir a causa do zero observado.",
        "minimums_undeclared": "Defina o mínimo de impressões e de resultados antes de avaliar a meta.",
        "small_sample": "Reúna observações adicionais antes de usar a meta para decidir.",
    }
    action = [statuses[current_state]] if current_state in statuses else []
    if delivery["comparison_issues"]:
        return ["Resolva as diferenças de base antes de interpretar mudanças entre as janelas.", *action]
    if previous_state in statuses or current_state in statuses:
        if previous_state in statuses:
            action.append("A janela anterior tem evidência limitada. Leia as diferenças como descritivas.")
        return action
    delta = delivery["delta"]
    ideas = []
    if delta["cpa"] is not None and delta["cpa"] > 0:
        if delta["cpm"] is not None and delta["cpm"] > 0:
            ideas.append("O CPM mais alto pode ter contribuído para a alta do CPA. "
                         "Confira a distribuição por plataforma e posicionamento e o histórico de mudanças."
                         if splits else "O CPM mais alto pode ter contribuído para a alta do CPA. "
                         "Exporte os recortes para investigar a distribuição de entrega.")
        if delta["link_ctr"] is not None and delta["link_ctr"] < 0:
            ideas.append("A queda de CTR de link pode indicar mudança de público, oferta, criativo ou contexto de entrega.")
        if delta.get("hook_rate") is not None and delta["hook_rate"] < 0:
            ideas.append("A queda de Hook Rate (3s/impressões) sugere desgaste nos primeiros 3 segundos do vídeo.")
        if delta.get("lpv_rate") is not None and delta["lpv_rate"] < 0:
            ideas.append("A queda de LPV por clique no link aponta possível lentidão de página, redirecionamento ou erro de pixel.")
        if delta["events_per_link_click"] is not None and delta["events_per_link_click"] < 0:
            ideas.append("A queda de eventos atribuídos por clique pode refletir destino, medição ou composição da entrega.")
    if "missed" in targets.values():
        ideas.append("Confira os fatores do funil e o resultado de negócio antes de decidir a próxima mudança.")
    return ideas


def build(previous_data, current_data, *, lang="pt"):
    previous, current = snapshot(previous_data), snapshot(current_data)
    a_meta, b_meta = previous["metadata"], current["metadata"]
    common_scope = mismatches(a_meta, b_meta, ("account_id", "timezone", "currency", "filters"))
    if previous["end"] >= current["start"]:
        common_scope.append("As janelas devem estar em ordem e sem sobreposição.")
    if previous["end"] - previous["start"] != current["end"] - current["start"]:
        common_scope.append("As janelas têm durações diferentes.")
    if previous["start"].weekday() != current["start"].weekday():
        common_scope.append("As janelas começam em dias diferentes da semana.")
    breakdown_mismatch = previous["breakdown"] != current["breakdown"]
    base_issues = [*common_scope, *mismatches(a_meta, b_meta, ("source", "report_time_basis"))]
    if breakdown_mismatch:
        base_issues.append(
            f"As janelas usam granularidades de entrega diferentes (breakdown: "
            f"{previous['breakdown']} vs {current['breakdown']})."
        )
    ready = previous["readiness"]["ready"] and current["readiness"]["ready"]
    a_crm, b_crm = previous["crm"], current["crm"]
    crm_issues = mismatches(a_crm["metadata"] if a_crm else None, b_crm["metadata"] if b_crm else None, CRM_COMPARABLE)
    crm_ready = bool(a_crm and b_crm and a_crm["readiness"]["ready"] and b_crm["readiness"]["ready"])
    report = {
        "schema_version": SCHEMA_VERSION,
        "version": SCHEMA_VERSION,
        "language": lang,
        "previous": report_scope(previous),
        "current": report_scope(current),
        "delivery_comparison_issues": base_issues,
        "goals": {},
        "interpretation": [
            "As taxas usam as somas dos numeradores e denominadores no mesmo recorte. Campos ausentes ficam em branco.",
            "Eventos atribuídos por clique é uma razão descritiva. Atribuição por visualização e eventos repetidos podem alterar sua leitura.",
            "Atribuição da plataforma e resultados do CRM têm bases próprias. A comparação descreve sinais e hipóteses.",
        ] if lang == "pt" else [
            "Rates are recomputed from summed numerators and denominators in the same slice. Missing components remain blank.",
            "Attributed events per link click is descriptive; view-through or repeated events can affect its reading.",
            "Platform attribution and CRM outcomes have distinct bases; comparisons describe signals and hypotheses.",
        ],
    }
    for goal in sorted(set(previous["goals"]) | set(current["goals"])):
        a_goal, b_goal = previous["goals"].get(goal), current["goals"].get(goal)
        goal_issues = mismatches(a_goal, b_goal, GOAL_COMPARABLE)
        scope = [*base_issues, *goal_issues]
        a_rows, b_rows = previous["delivery"].get(goal, []), current["delivery"].get(goal, [])
        delivery = compare(a_rows, b_rows, scope, ready, delivery_metrics, DELIVERY_FIELDS)
        previous_state, _ = assess_goal(a_rows, delivery["previous"], a_goal or {}, previous["readiness"]["ready"])
        state, targets = assess_goal(b_rows, delivery["current"], b_goal or {}, current["readiness"]["ready"])
        splits = {}
        for label, depth in (("platform", 1), ("placement", 2)):
            a_splits, b_splits = split_groups(a_rows, depth), split_groups(b_rows, depth)
            if a_splits or b_splits:
                splits[label] = [
                    {"scope": list(split), **compare(a_splits[split], b_splits[split], scope, ready,
                                                     delivery_metrics, DELIVERY_FIELDS)}
                    for split in sorted(set(a_splits) | set(b_splits))
                ]

        attr_warnings = []
        for cfg in (a_goal, b_goal):
            if cfg:
                attr_warnings.extend(check_attribution_window(
                    cfg["attribution_window"],
                    previous["start"], previous["end"],
                    current["start"], current["end"],
                ))
        attr_warnings = list(dict.fromkeys(attr_warnings))

        fatigue_flags = collect_fatigue_flags(b_rows)
        actions = potential_reasons(delivery, previous_state, state, targets, splits)
        for flag in fatigue_flags:
            scope_label = " / ".join(flag["scope"])
            if flag["status"] == "Creative Fatigue":
                actions.append(
                    f"Sinal nativo da Meta '{flag['status']}' em {scope_label} (custo por resultado ≥2× histórico): "
                    "priorize renovação de conceito criativo."
                )
            else:
                actions.append(
                    f"Sinal nativo da Meta '{flag['status']}' em {scope_label}: "
                    "prepare novos ângulos antes de escalar ou degradar o CPA."
                )
        for warning in attr_warnings:
            actions.append(f"[Atribuição 2026] {warning}")

        goal_report = {
            "previous_config": a_goal, "current_config": b_goal, "delivery": delivery, "splits": splits,
            "previous_evidence": previous_state, "current_evidence": state, "current_targets": targets,
            "fatigue_flags": fatigue_flags,
            "attribution_warnings": attr_warnings,
            "actions_for_review": actions,
        }
        a_crm_rows = a_crm["rows"].get(goal, []) if a_crm else []
        b_crm_rows = b_crm["rows"].get(goal, []) if b_crm else []
        if a_crm_rows or b_crm_rows:
            crm_scope = [*common_scope, *crm_issues, *mismatches(a_goal, b_goal, ("objective",))]
            crm_comparison = compare(a_crm_rows, b_crm_rows, crm_scope, crm_ready, crm_metrics, CRM_FIELDS)
            goal_report["crm"] = crm_comparison
            crm_delta = crm_comparison["delta"] or {}
            if (crm_delta.get("conversations") or 0) > 0 and (crm_delta.get("qualified_per_conversation") or 0) < 0:
                goal_report["actions_for_review"].append(
                    "O CRM registrou mais conversas e uma taxa menor de qualificação. "
                    "Confira atendimento e perfil das conversas antes de decidir com base no custo de mídia."
                )
        report["goals"][goal] = goal_report
    return report


def report_scope(period):
    crm = period["crm"]
    return {
        **period["metadata"], "start": period["start"].isoformat(), "end": period["end"].isoformat(),
        "breakdown": period["breakdown"], "readiness": period["readiness"], "changes": period["changes"],
        "crm": {"metadata": crm["metadata"], "readiness": crm["readiness"]} if crm else None,
    }


def format_metric(key, value, delta=False):
    if value is None:
        return "—"
    if key in ("link_ctr", "events_per_link_click", "qualified_per_conversation", "sales_per_qualified",
               "lpv_rate", "hook_rate", "hold_rate"):
        return f"{value * 100:+.2f} p.p." if delta else f"{value:.2%}"
    if key in ("impressions", "link_clicks", "reach", "landing_page_views", "video_3s_views", "thruplays",
               "conversations", "qualified_leads", "opportunities", "sales"):
        return f"{value:+,.0f}" if delta else f"{value:,.0f}"
    value_text = f"{value:+,.2f}" if delta else f"{value:,.2f}"
    return value_text + ("×" if key == "roas" else "")


def comparison_markdown(lines, report, fields, *, lang="pt", optional_keys=()):
    header = "| Métrica | Anterior | Atual | Diferença |" if lang == "pt" else "| Metric | Previous | Current | Delta |"
    lines.extend(["", header, "|---|---:|---:|---:|"])
    for key, label in fields.items():
        if key in optional_keys and report["previous"].get(key) is None and report["current"].get(key) is None:
            continue
        a = format_metric(key, report["previous"].get(key))
        b = format_metric(key, report["current"].get(key))
        d = format_metric(key, (report["delta"] or {}).get(key), delta=True)
        lines.append(f"| {label} | {a} | {b} | {d} |")
    if report["comparison_issues"]:
        lines.append("")
        lines.extend(f"- {issue}" for issue in report["comparison_issues"])


def markdown(report):
    lang = report.get("language", "pt")
    d_labels = DELIVERY_LABELS_BY_LANG.get(lang, DELIVERY_LABELS_BY_LANG["pt"])
    c_labels = CRM_LABELS_BY_LANG.get(lang, CRM_LABELS_BY_LANG["pt"])
    ev_labels = EVIDENCE_LABELS_BY_LANG.get(lang, EVIDENCE_LABELS_BY_LANG["pt"])
    title = "# Relatório semanal de anúncios" if lang == "pt" else "# Weekly Ads Report"
    lines = [title, ""]
    period_names = (("previous", "Anterior"), ("current", "Atual")) if lang == "pt" else (("previous", "Previous"), ("current", "Current"))
    for key, label in period_names:
        period = report[key]
        extracted_word = "extraído" if lang == "pt" else "captured"
        to_word = "a" if lang == "pt" else "to"
        lines.append(f"- {label} · {period['start']} {to_word} {period['end']} ({period['timezone']}) · "
                     f"{period['currency']} · {period['source']} · {extracted_word} {period['readiness']['captured_at']}")
        lines.append(f"  - {'Base temporal' if lang == 'pt' else 'Time basis'} · {period['report_time_basis']} · "
                     f"{'Filtros' if lang == 'pt' else 'Filters'} · "
                     f"{json.dumps(period['filters'], ensure_ascii=False, sort_keys=True, default=json_number)}")
        lines.extend(f"  - {issue}" for issue in period["readiness"]["issues"])
        if period["readiness"].get("timezone_warning"):
            lines.append(f"  - {period['readiness']['timezone_warning']}")
        if period["crm"]:
            crm = period["crm"]
            lines.append(f"  - CRM · {crm['metadata']['source']} · {crm['metadata']['cohort_basis']} · "
                         f"{extracted_word} {crm['readiness']['captured_at']}")
            lines.extend(f"    - {issue}" for issue in crm["readiness"]["issues"])
    for name, goal in report["goals"].items():
        lines.extend(["", f"## {name}"])
        cfg_names = (("previous_config", "Anterior"), ("current_config", "Atual")) if lang == "pt" else (("previous_config", "Previous"), ("current_config", "Current"))
        for key, label in cfg_names:
            config = goal[key]
            if config:
                lines.append(f"- {label} · {config['objective']} · {config['event']} · {config['attribution_window']}")
        lines.append(f"- {'Evidência anterior' if lang == 'pt' else 'Previous evidence'} · {ev_labels[goal['previous_evidence']]}")
        lines.append(f"- {'Evidência atual' if lang == 'pt' else 'Current evidence'} · {ev_labels[goal['current_evidence']]}")
        for metric, status in goal["current_targets"].items():
            target = goal["current_config"][f"target_{metric}"]
            status_word = ("atingida" if status == "met" else "fora da meta") if lang == "pt" else status
            lines.append(f"- {'Meta de' if lang == 'pt' else 'Target'} {d_labels[metric]} · {format_metric(metric, target)} · {status_word}")
        comparison_markdown(lines, goal["delivery"], d_labels, lang=lang, optional_keys=OPTIONAL_DISPLAY_KEYS)
        for level, splits in goal["splits"].items():
            for split in splits:
                if lang == "pt":
                    label = "Plataforma" if level == "platform" else "Posicionamento"
                else:
                    label = "Platform" if level == "platform" else "Placement"
                lines.extend(["", f"### {label} · {' / '.join(split['scope'])}"])
                comparison_markdown(lines, split, d_labels, lang=lang, optional_keys=OPTIONAL_DISPLAY_KEYS)
        if "crm" in goal:
            lines.extend(["", "### Resultados observados no CRM" if lang == "pt" else "### Observed CRM Outcomes"])
            comparison_markdown(lines, goal["crm"], c_labels, lang=lang)
        if goal["actions_for_review"]:
            lines.extend(["", "### Pontos para investigar" if lang == "pt" else "### Items to Investigate", ""])
            lines.extend(f"- {item}" for item in goal["actions_for_review"])
    changes = list(dict.fromkeys(
        (c["date"], c["scope"], c["description"])
        for period in (report["previous"], report["current"]) for c in period["changes"]
    ))
    if changes:
        lines.extend(["", "## Mudanças registradas" if lang == "pt" else "## Recorded Changes", ""])
        lines.extend(f"- {when} · {scope} · {description}" for when, scope, description in sorted(changes))
    lines.extend(["", "## Como interpretar" if lang == "pt" else "## Interpretation", ""])
    lines.extend(f"- {item}" for item in report["interpretation"])
    return "\n".join(lines)


def json_number(value):
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    raise TypeError(f"tipo inesperado na saída JSON {type(value).__name__}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, type=Path)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    args = parser.parse_args()
    configure_stdout()
    try:
        with args.previous.open(encoding="utf-8-sig") as file:
            previous = json.load(file, parse_float=Decimal)
        with args.current.open(encoding="utf-8-sig") as file:
            current = json.load(file, parse_float=Decimal)
        report = build(previous, current, lang=args.lang)
        output = (json.dumps(report, indent=2, ensure_ascii=False, default=json_number, allow_nan=False)
                  if args.format == "json" else markdown(report))
    except (OSError, ValueError, ArithmeticError) as error:
        parser.error(str(error))
    print(output)


if __name__ == "__main__":
    main()
