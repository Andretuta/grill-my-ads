#!/usr/bin/env python3
"""Build a validated v1 Meta Ads launch plan JSON from a concise brief JSON."""

import argparse
from pathlib import Path

import budget as budget_mod
import policy_lint
import preflight
import utm
from _cli import parse_iso_datetime
from launch_model import (
    CREATIVE_ENHANCEMENT_POLICIES,
    SCHEMA_VERSION,
    ContractError,
    configure_stdout,
    digest,
    emit_json,
    read_json,
)

DEFAULT_OPT_OUT_FEATURES = (
    "text_optimizations",
    "image_touchups",
    "image_templates",
    "enhance_cta",
    "video_auto_crop",
    "advantage_plus_creative",
)


def _minor_units(container, major_key, minor_key, minor_digits=2):
    if container.get(minor_key) is not None:
        val = container[minor_key]
        if type(val) is not int or val <= 0:
            raise ContractError(f"{minor_key} must be a positive integer.")
        return val
    if container.get(major_key) is not None:
        try:
            return budget_mod.to_minor_units(container[major_key], minor_digits)
        except ValueError as exc:
            raise ContractError(f"Invalid {major_key}: {exc}") from exc
    return None


def _build_degrees_of_freedom(policy, explicit_spec, special_ad_categories):
    if policy is None:
        policy = "opt_out_all"
    if policy not in CREATIVE_ENHANCEMENT_POLICIES:
        raise ContractError("creative_enhancements_policy must be opt_out_all, selective or allow_defaults.")
    if policy == "allow_defaults" and special_ad_categories:
        raise ContractError("Special Ad Categories cannot use allow_defaults for creative enhancements.")
    if policy == "opt_out_all":
        features = {feat: {"enroll_status": "OPT_OUT"} for feat in DEFAULT_OPT_OUT_FEATURES}
        if isinstance(explicit_spec, dict):
            for feat in explicit_spec:
                features[str(feat)] = {"enroll_status": "OPT_OUT"}
        return {"creative_features_spec": features}
    if policy == "selective":
        if not isinstance(explicit_spec, dict) or not explicit_spec:
            raise ContractError("selective creative_enhancements_policy requires creative_features_spec overrides.")
        features = {feat: {"enroll_status": "OPT_OUT"} for feat in DEFAULT_OPT_OUT_FEATURES}
        for feat, cfg in explicit_spec.items():
            if isinstance(cfg, str):
                status = cfg.strip().upper()
            elif isinstance(cfg, dict):
                status = str(cfg.get("enroll_status", "")).strip().upper()
            else:
                raise ContractError(f"Invalid selective setting for feature {feat!r}.")
            if status not in ("OPT_IN", "OPT_OUT"):
                raise ContractError(f"Feature {feat!r} enroll_status must be OPT_IN or OPT_OUT.")
            features[str(feat)] = {"enroll_status": status}
        return {"creative_features_spec": features}
    return None


def _lint_copy_or_raise(copy_obj):
    if not isinstance(copy_obj, dict):
        raise ContractError("creative.copy must be an object with at least one text field.")
    high_findings = []
    for field, val in copy_obj.items():
        if isinstance(val, str) and val.strip():
            for finding in policy_lint.lint(val):
                if finding["severity"] == "HIGH":
                    high_findings.append(f"{field}: [{finding['rule']}] {finding['hint']}")
    if high_findings:
        raise ContractError("Copy failed HIGH policy lint checks: " + "; ".join(high_findings))


def _iso_or_none(value, label):
    if value is None or value == "":
        return None
    try:
        return parse_iso_datetime(str(value)).isoformat()
    except ValueError as exc:
        raise ContractError(f"Invalid ISO datetime for {label}.") from exc


def build_plan(brief):
    if not isinstance(brief, dict):
        raise ContractError("Brief must be a JSON object.")

    minor_digits = int(brief.get("minor_digits", 2))
    account = brief.get("account")
    if isinstance(account, dict) and account.get("id") is not None:
        acc_id = str(account["id"]).strip()
        if acc_id.lower().startswith("act_"):
            acc_id = acc_id[4:]
        account = {
            "id": acc_id,
            "currency": account.get("currency"),
            "timezone": account.get("timezone"),
        }

    b_spec = brief.get("budget")
    if not isinstance(b_spec, dict):
        raise ContractError("Brief requires a budget object.")
    allocation = b_spec.get("allocation")
    b_type = b_spec.get("type")
    amount_minor = _minor_units(b_spec, "amount", "amount_minor", minor_digits)
    approved_total_minor = _minor_units(b_spec, "approved_total", "approved_total_minor", minor_digits) or amount_minor
    hard_total = b_spec.get("hard_total")

    plan_budget = {
        "allocation": allocation,
        "type": b_type,
        "approved_total_minor": approved_total_minor,
        "hard_total": hard_total,
    }
    if b_spec.get("budget_sharing") is True:
        plan_budget["budget_sharing"] = True
    if isinstance(b_spec.get("cap"), dict):
        cap_in = b_spec["cap"]
        plan_budget["cap"] = {
            "mechanism": cap_in.get("mechanism"),
            "amount_minor": _minor_units(cap_in, "amount", "amount_minor", minor_digits),
            "evidence_ref": cap_in.get("evidence_ref"),
        }

    level_budget = {"type": b_type, "amount_minor": amount_minor} if (b_type and amount_minor) else None
    special_cats = brief.get("special_ad_categories", [])

    campaign_key = brief.get("campaign_key", "campaign")
    ad_set_key = brief.get("ad_set_key", "set")
    creative_key = brief.get("creative_key", "creative")
    ad_key = brief.get("ad_key", "ad")

    campaign_settings = {
        "objective": brief.get("objective"),
        "special_ad_categories": special_cats,
        "budget": level_budget if allocation == "CBO" else None,
    }
    if brief.get("bid_strategy"):
        campaign_settings["bid_strategy"] = brief["bid_strategy"]

    schedule = brief.get("schedule") if isinstance(brief.get("schedule"), dict) else {}
    start_at = _iso_or_none(schedule.get("start_at", brief.get("start_at")), "start_at")
    end_at = _iso_or_none(schedule.get("end_at", brief.get("end_at")), "end_at")

    destination = brief.get("destination")
    if not isinstance(destination, dict):
        raise ContractError("Brief requires a destination object.")

    ad_set_settings = {
        "start_at": start_at,
        "budget": level_budget if allocation == "ABO" else None,
        "optimization_goal": brief.get("optimization_goal"),
        "targeting": brief.get("targeting"),
        "placements": brief.get("placements"),
        "destination": destination,
    }
    if end_at is not None:
        ad_set_settings["end_at"] = end_at
    if brief.get("attribution_model"):
        ad_set_settings["attribution_model"] = brief["attribution_model"]

    creative_in = brief.get("creative")
    if not isinstance(creative_in, dict):
        raise ContractError("Brief requires a creative object.")
    copy_obj = creative_in.get("copy")
    _lint_copy_or_raise(copy_obj)

    enhancements_policy = creative_in.get("creative_enhancements_policy", "opt_out_all")
    dof = _build_degrees_of_freedom(
        enhancements_policy,
        creative_in.get("creative_features_spec"),
        special_cats,
    )
    creative_settings = {
        "page_id": creative_in.get("page_id"),
        "copy": copy_obj,
    }
    if dof is not None:
        creative_settings["degrees_of_freedom_spec"] = dof
    if creative_in.get("product_set_id") is not None:
        creative_settings["product_set_id"] = str(creative_in["product_set_id"])
    if creative_in.get("media") is not None:
        creative_settings["media"] = creative_in["media"]

    creative_entity = {
        "key": creative_key,
        "name": creative_in.get("name"),
        "creative_enhancements_policy": enhancements_policy,
        "settings": creative_settings,
    }
    if creative_in.get("existing_id") is not None:
        creative_entity["existing_id"] = str(creative_in["existing_id"])

    ad_settings = {}
    if destination.get("type") == "website" and destination.get("url"):
        utm_source = brief.get("utm_source", "{{site_source_name}}")
        preserve_utm = bool(brief.get("preserve_utm", False))
        try:
            ad_settings["url_parameters"] = utm.build(
                destination["url"],
                source=utm_source,
                preserve_utm=preserve_utm,
                parameters_only=True,
            )
        except ValueError as exc:
            raise ContractError(f"Could not build tracking url_parameters: {exc}") from exc

    raw_measurement = brief.get("measurement", {})
    if isinstance(raw_measurement, dict) and ad_set_key in raw_measurement and isinstance(raw_measurement[ad_set_key], dict):
        measurement = raw_measurement
    elif isinstance(raw_measurement, dict) and raw_measurement:
        measurement = {ad_set_key: raw_measurement}
    else:
        measurement = {}

    return {
        "version": SCHEMA_VERSION,
        "account": account,
        "budget": plan_budget,
        "campaign": {
            "key": campaign_key,
            "name": brief.get("campaign_name"),
            "draft_status": brief.get("campaign_draft_status", "PAUSED"),
            "settings": campaign_settings,
        },
        "ad_sets": [
            {
                "key": ad_set_key,
                "name": brief.get("ad_set_name"),
                "draft_status": brief.get("ad_set_draft_status", "PAUSED"),
                "settings": ad_set_settings,
            }
        ],
        "creatives": [creative_entity],
        "ads": [
            {
                "key": ad_key,
                "name": brief.get("ad_name"),
                "draft_status": brief.get("ad_draft_status", "DRAFT"),
                "ad_set_key": ad_set_key,
                "creative_key": creative_key,
                "settings": ad_settings,
            }
        ],
        "measurement": measurement,
    }


def main():
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brief", help="Concise v1 brief JSON path.")
    parser.add_argument("--output", help="Write built v1 plan JSON to this path (prints plan JSON to stdout if omitted).")
    parser.add_argument("--live", action="store_true", help="Require preflight --live readiness (exit 1 if any pending/error).")
    args = parser.parse_args()
    try:
        brief = read_json(args.brief)
        plan = build_plan(brief)
        report, budget_summary = preflight.validate_plan(plan)
        ok = report.ready if args.live else report.valid
        if args.output:
            Path(args.output).write_text(emit_json(plan) + "\n", encoding="utf-8")
            print(
                emit_json({
                    "version": SCHEMA_VERSION,
                    "schema_version": SCHEMA_VERSION,
                    "status": "written",
                    "output": args.output,
                    "valid": report.valid,
                    "live_ready": report.ready,
                    "plan_digest": digest(plan),
                    "budget": budget_summary,
                    "issues": report.issues,
                })
            )
        else:
            print(emit_json(plan))
        return 0 if ok else 1
    except ContractError as exc:
        print(emit_json({"version": SCHEMA_VERSION, "schema_version": SCHEMA_VERSION, "error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
