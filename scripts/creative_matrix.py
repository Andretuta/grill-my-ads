#!/usr/bin/env python3
"""Analyze Andromeda creative diversity, funnel coverage, and budget-vs-variant signal fragmentation."""
import argparse
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import re

from _cli import SCHEMA_VERSION, configure_stdout, emit_json

AWARENESS_LEVELS = (
    "unaware",
    "problem_aware",
    "solution_aware",
    "product_aware",
    "most_aware",
)
TOFU_AWARENESS = frozenset({"unaware", "problem_aware"})
AUDIENCE_TYPES = frozenset({"broad", "cold", "warm", "retargeting"})
REQUIRED_TAXONOMY = ("awareness", "motivator", "angle", "format", "hook_type", "persona")
OPTIONAL_TAXONOMY = ("offer_lever",)
COSMETIC_SIMILARITY_THRESHOLD = 0.75


def _norm(value):
    return re.sub(r"\s+", " ", value.strip().casefold())


def _nonempty_str(parent, key, owner):
    value = parent.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{owner}: {key} must be a non-empty string")
    return value.strip()


def _positive_decimal(parent, key, owner):
    raw = parent.get(key)
    if isinstance(raw, bool) or raw is None:
        raise ValueError(f"{owner}: {key} must be a positive number")
    try:
        val = Decimal(str(raw).strip())
    except InvalidOperation:
        raise ValueError(f"{owner}: {key} must be a positive number") from None
    if not val.is_finite() or val <= 0:
        raise ValueError(f"{owner}: {key} must be a positive finite number")
    return val


def validate(manifest):
    if not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != SCHEMA_VERSION:
        raise ValueError("schema_version must be 1")
    concepts = manifest.get("concepts")
    if not isinstance(concepts, list) or not concepts:
        raise ValueError("concepts must be a non-empty list")

    seen = set()
    normalized_concepts = []
    for idx, item in enumerate(concepts, 1):
        if not isinstance(item, dict):
            raise ValueError(f"concepts[{idx}] must be an object")
        name = _nonempty_str(item, "name", f"concepts[{idx}]")
        if name in seen:
            raise ValueError(f"duplicate concept name: {name}")
        seen.add(name)
        record = {"name": name}
        for field in REQUIRED_TAXONOMY:
            record[field] = _nonempty_str(item, field, name)
        aware = _norm(record["awareness"]).replace("-", "_").replace(" ", "_")
        if aware not in AWARENESS_LEVELS:
            raise ValueError(f"{name}: awareness must be one of {', '.join(AWARENESS_LEVELS)}")
        record["awareness"] = aware
        for field in OPTIONAL_TAXONOMY:
            if field in item and item[field] is not None:
                record[field] = _nonempty_str(item, field, name)
        normalized_concepts.append(record)

    campaign_raw = manifest.get("campaign")
    campaign = None
    if campaign_raw is not None:
        if not isinstance(campaign_raw, dict):
            raise ValueError("campaign must be an object")
        campaign = {}
        if "audience_type" in campaign_raw and campaign_raw["audience_type"] is not None:
            aud = _norm(_nonempty_str(campaign_raw, "audience_type", "campaign"))
            if aud not in AUDIENCE_TYPES:
                raise ValueError(f"campaign.audience_type must be one of {', '.join(sorted(AUDIENCE_TYPES))}")
            campaign["audience_type"] = aud
        if "currency" in campaign_raw and campaign_raw["currency"] is not None:
            cur = _nonempty_str(campaign_raw, "currency", "campaign")
            if not re.fullmatch(r"[A-Z]{3}", cur):
                raise ValueError("campaign.currency must be a 3-letter uppercase ISO code")
            campaign["currency"] = cur
        if "daily_budget" in campaign_raw and campaign_raw["daily_budget"] is not None:
            campaign["daily_budget"] = _positive_decimal(campaign_raw, "daily_budget", "campaign")
        if "target_cpa" in campaign_raw and campaign_raw["target_cpa"] is not None:
            campaign["target_cpa"] = _positive_decimal(campaign_raw, "target_cpa", "campaign")
        eval_days = campaign_raw.get("evaluation_days", 7)
        if type(eval_days) is not int or eval_days <= 0:
            raise ValueError("campaign.evaluation_days must be a positive integer")
        campaign["evaluation_days"] = eval_days
        min_mult = campaign_raw.get("min_cpa_multiples_per_concept", "2")
        campaign["min_cpa_multiples_per_concept"] = _positive_decimal(
            {"min_cpa_multiples_per_concept": min_mult},
            "min_cpa_multiples_per_concept",
            "campaign",
        )

    return normalized_concepts, campaign


def _concept_tokens(concept):
    tokens = set()
    for field in (*REQUIRED_TAXONOMY, *OPTIONAL_TAXONOMY):
        val = concept.get(field)
        if val:
            tokens.add((field, _norm(val)))
    return tokens


def analyze(manifest, *, lang="pt"):
    concepts, campaign = validate(manifest)
    token_sets = [_concept_tokens(c) for c in concepts]
    pairs = []
    cosmetic_overlaps = []
    similarities = []

    for i in range(len(concepts)):
        for j in range(i + 1, len(concepts)):
            a, b = token_sets[i], token_sets[j]
            union = a | b
            shared = a & b
            jaccard = len(shared) / len(union) if union else 0.0
            dims_union = {dim for dim, _val in union}
            shared_dims = sorted(dim for dim, _val in shared)
            attr_overlap = len(shared_dims) / len(dims_union) if dims_union else 0.0
            similarities.append(attr_overlap)
            entry = {
                "concept_a": concepts[i]["name"],
                "concept_b": concepts[j]["name"],
                "attribute_overlap": round(attr_overlap, 4),
                "jaccard_similarity": round(jaccard, 4),
                "shared_dimensions": shared_dims,
                "false_diversification": attr_overlap > COSMETIC_SIMILARITY_THRESHOLD,
            }
            pairs.append(entry)
            if entry["false_diversification"]:
                cosmetic_overlaps.append(entry)

    avg_sim = sum(similarities) / len(similarities) if similarities else 0.0
    diversity_score = round((1.0 - avg_sim) * 100.0, 1) if similarities else 100.0

    awareness_counts = {lvl: 0 for lvl in AWARENESS_LEVELS}
    formats = set()
    motivators = set()
    angles = set()
    personas = set()
    for c in concepts:
        awareness_counts[c["awareness"]] += 1
        formats.add(_norm(c["format"]))
        motivators.add(_norm(c["motivator"]))
        angles.add(_norm(c["angle"]))
        personas.add(_norm(c["persona"]))

    covered_awareness = [lvl for lvl, cnt in awareness_counts.items() if cnt > 0]
    tofu_count = sum(awareness_counts[lvl] for lvl in TOFU_AWARENESS)
    issues = []

    if cosmetic_overlaps:
        names = "; ".join(f"{p['concept_a']} ↔ {p['concept_b']} ({p['attribute_overlap']:.0%})" for p in cosmetic_overlaps)
        msg = (
            f"Falsa diversificação detectada (sobreposição > 75%): {names}. "
            "Altere ângulo, motivador, persona ou formato para desbloquear micro-audiências distintas no Andromeda."
            if lang == "pt" else
            f"False diversification detected (> 75% attribute overlap): {names}. "
            "Vary angle, motivator, persona, or format to unlock distinct Andromeda micro-audiences."
        )
        issues.append({"code": "false_diversification", "severity": "high", "message": msg})

    aud_type = campaign.get("audience_type") if campaign else None
    if aud_type in ("broad", "cold") and tofu_count == 0:
        msg = (
            f"Lacuna de topo de funil: campanha '{aud_type}' sem nenhum conceito 'unaware' ou 'problem_aware'."
            if lang == "pt" else
            f"Funnel gap: '{aud_type}' campaign has zero 'unaware' or 'problem_aware' concepts."
        )
        issues.append({"code": "funnel_gap_missing_tofu", "severity": "high", "message": msg})

    if len(concepts) >= 3 and len(covered_awareness) < 2:
        msg = (
            f"Baixa cobertura de consciência: {len(concepts)} conceitos concentrados em apenas 1 nível ({covered_awareness[0]}). "
            "Cubra pelo menos 2 níveis de Schwartz."
            if lang == "pt" else
            f"Narrow awareness coverage: {len(concepts)} concepts concentrated in only 1 level ({covered_awareness[0]}). "
            "Cover at least 2 Schwartz awareness levels."
        )
        issues.append({"code": "narrow_awareness_coverage", "severity": "medium", "message": msg})

    if len(concepts) >= 3 and len(formats) == 1:
        only_fmt = next(iter(formats))
        msg = (
            f"Portfólio monoformato ({only_fmt}): misture formatos (ex.: estático + vídeo UGC + Partnership Ad) "
            "para ampliar recuperação no Andromeda/Lattice."
            if lang == "pt" else
            f"Single-format portfolio ({only_fmt}): mix formats (e.g., static + native UGC + Partnership Ad) "
            "for broader Andromeda/Lattice retrieval."
        )
        issues.append({"code": "mono_format_portfolio", "severity": "medium", "message": msg})

    budget_check = None
    if campaign and "daily_budget" in campaign and "target_cpa" in campaign:
        daily = campaign["daily_budget"]
        days = campaign["evaluation_days"]
        target_cpa = campaign["target_cpa"]
        min_mult = campaign["min_cpa_multiples_per_concept"]
        total_budget = daily * days
        spend_per_concept = total_budget / len(concepts)
        cpa_multiples = spend_per_concept / target_cpa
        rec_max = max(1, int(math.floor(float(total_budget / (target_cpa * min_mult)))))
        over_fragmented = cpa_multiples < min_mult
        budget_check = {
            "currency": campaign.get("currency"),
            "daily_budget": float(daily),
            "evaluation_days": days,
            "total_budget": float(total_budget),
            "target_cpa": float(target_cpa),
            "concept_count": len(concepts),
            "spend_per_concept": round(float(spend_per_concept), 2),
            "cpa_multiples_per_concept": round(float(cpa_multiples), 2),
            "min_cpa_multiples_per_concept": float(min_mult),
            "recommended_max_concepts": rec_max,
            "over_fragmented": over_fragmented,
        }
        if over_fragmented:
            unit = campaign.get("currency") or ""
            prefix = f"{unit} " if unit else ""
            msg = (
                f"Fragmentação de orçamento: {len(concepts)} conceitos dividem {prefix}{total_budget:.2f} em {days} dias "
                f"({prefix}{spend_per_concept:.2f}/conceito = {cpa_multiples:.2f}× CPA alvo, abaixo de {min_mult:g}×). "
                f"Reduza para até {rec_max} conceito(s) ou aumente o orçamento/janela."
                if lang == "pt" else
                f"Budget over-fragmentation: {len(concepts)} concepts split {prefix}{total_budget:.2f} over {days} days "
                f"({prefix}{spend_per_concept:.2f}/concept = {cpa_multiples:.2f}x target CPA, below {min_mult:g}x). "
                f"Consolidate to at most {rec_max} concept(s) or increase budget/window."
            )
            issues.append({"code": "budget_over_fragmentation", "severity": "high", "message": msg})

    status = "review" if issues else "healthy"
    return {
        "schema_version": SCHEMA_VERSION,
        "version": SCHEMA_VERSION,
        "language": lang,
        "status": status,
        "concept_count": len(concepts),
        "diversity_score": diversity_score,
        "average_pairwise_similarity": round(avg_sim, 4),
        "coverage": {
            "awareness_counts": awareness_counts,
            "covered_awareness_levels": covered_awareness,
            "tofu_concept_count": tofu_count,
            "unique_formats": sorted(formats),
            "unique_motivators": sorted(motivators),
            "unique_angles": sorted(angles),
            "unique_personas": sorted(personas),
        },
        "pairwise_similarity": pairs,
        "cosmetic_overlaps": cosmetic_overlaps,
        "budget_signal": budget_check,
        "issues": issues,
    }


def _md_cell(value):
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def markdown(report):
    lang = report.get("language", "pt")
    cov = report["coverage"]
    lines = [
        "# Matriz de diversidade criativa (Andromeda)" if lang == "pt" else "# Creative Diversity Matrix (Andromeda)",
        "",
        (
            f"- Status · **{report['status']}** · {report['concept_count']} conceitos · "
            f"Índice de diversidade: **{report['diversity_score']:.1f}/100** "
            f"(similaridade média entre pares: {report['average_pairwise_similarity']:.1%})"
            if lang == "pt" else
            f"- Status · **{report['status']}** · {report['concept_count']} concepts · "
            f"Diversity score: **{report['diversity_score']:.1f}/100** "
            f"(average pairwise similarity: {report['average_pairwise_similarity']:.1%})"
        ),
        (
            f"- Cobertura de consciência · {', '.join(cov['covered_awareness_levels'])} "
            f"(TOFU unaware/problem_aware: {cov['tofu_concept_count']})"
            if lang == "pt" else
            f"- Awareness coverage · {', '.join(cov['covered_awareness_levels'])} "
            f"(TOFU unaware/problem_aware: {cov['tofu_concept_count']})"
        ),
        (
            f"- Formatos únicos ({len(cov['unique_formats'])}) · {', '.join(cov['unique_formats'])}"
            if lang == "pt" else
            f"- Unique formats ({len(cov['unique_formats'])}) · {', '.join(cov['unique_formats'])}"
        ),
    ]
    bs = report.get("budget_signal")
    if bs:
        unit = f"{bs['currency']} " if bs.get("currency") else ""
        if lang == "pt":
            lines.append(
                f"- Sinal de verba · {unit}{bs['total_budget']:.2f} em {bs['evaluation_days']}d "
                f"→ {unit}{bs['spend_per_concept']:.2f}/conceito ({bs['cpa_multiples_per_concept']:.2f}× CPA alvo; "
                f"máximo sugerido: {bs['recommended_max_concepts']})"
            )
        else:
            lines.append(
                f"- Budget signal · {unit}{bs['total_budget']:.2f} over {bs['evaluation_days']}d "
                f"→ {unit}{bs['spend_per_concept']:.2f}/concept ({bs['cpa_multiples_per_concept']:.2f}x target CPA; "
                f"recommended max: {bs['recommended_max_concepts']})"
            )

    if report["pairwise_similarity"]:
        lines.extend([
            "",
            "## Similaridade entre pares" if lang == "pt" else "## Pairwise Similarity",
            "",
            "| Conceito A | Conceito B | Similaridade | Dimensões em comum | Alerta |"
            if lang == "pt" else
            "| Concept A | Concept B | Similarity | Shared dimensions | Flag |",
            "|---|---|---:|---|---|",
        ])
        for pair in report["pairwise_similarity"]:
            flag = ("falsa diversificação" if lang == "pt" else "false diversification") if pair["false_diversification"] else "ok"
            dims = ", ".join(pair["shared_dimensions"]) or "—"
            lines.append(f"| {_md_cell(pair['concept_a'])} | {_md_cell(pair['concept_b'])} | {pair['attribute_overlap']:.1%} | {_md_cell(dims)} | {flag} |")

    if report["issues"]:
        lines.extend(["", "## Alertas e ações" if lang == "pt" else "## Issues and Actions", ""])
        for issue in report["issues"]:
            lines.append(f"- [{issue['severity'].upper()}] `{issue['code']}` · {issue['message']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    args = parser.parse_args(argv)
    configure_stdout()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
        report = analyze(manifest, lang=args.lang)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(emit_json(report) if args.format == "json" else markdown(report))


if __name__ == "__main__":
    main()
