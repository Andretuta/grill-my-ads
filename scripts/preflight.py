#!/usr/bin/env python3
"""Validate a launch plan offline before local planning or a live draft build."""

import argparse
import re
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import parse_qsl, unquote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import policy_lint
from launch_model import (
    CREATIVE_ENHANCEMENT_POLICIES,
    CURRENCY,
    DESTINATIONS,
    DRAFT_STATUSES,
    FORMATS,
    IDENTIFIER,
    KEY,
    OBJECTIVES,
    OPTIMIZATION_GOALS,
    PLACEMENTS,
    REFERENCE,
    RESTRICTED_TARGETING_CATEGORIES,
    SCHEMA_VERSION,
    SPECIAL_AD_CATEGORIES,
    ContractError,
    Report,
    check_account,
    check_version,
    configure_stdout,
    digest,
    emit_json,
    matches,
    object_list,
    parse_time,
    positive_int,
    read_json,
    text,
    tzdata_available,
    url_ok,
)

URL_PARAM_SENSITIVE_KEYS = frozenset({
    "access_token", "api_key", "apikey", "auth", "authorization",
    "celular", "cnpj", "cpf", "email", "fbclid", "fbp", "gclid",
    "jwt", "nome", "password", "phone", "secret", "session",
    "session_id", "sig", "signature", "telefone", "token",
    "whatsapp", "x-amz-signature",
})
EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.I)


def in_options(value, options):
    return isinstance(value, str) and value in options


def required_id(data, field, report, path):
    return report.field(
        data,
        field,
        path,
        lambda value: matches(IDENTIFIER, value),
        "Enter the confirmed numeric asset ID as a string.",
    )


def evidence(checks, field, report, path, pending_message=None):
    item = checks.get(field)
    field_path = f"{path}.{field}"
    default_pending = pending_message or "Record the check's state and a sanitized evidence reference after verifying it."
    if item is None:
        report.pending(field_path, default_pending)
    elif not isinstance(item, dict) or not in_options(item.get("state"), {"pending", "configured", "verified", "failed"}):
        report.error(field_path, "Use state pending, configured, verified or failed.")
    elif item["state"] == "failed":
        report.error(field_path, "Resolve the failed check and record evidence from a new verification.")
    elif item["state"] != "verified" or not matches(REFERENCE, item.get("evidence_ref")):
        report.pending(field_path, pending_message or "Verify the result and enter a sanitized evidence_ref.")


def _round_minor(value):
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def destination_checks(settings, checks, report, path):
    destination = report.field(
        settings,
        "destination",
        path,
        lambda value: isinstance(value, dict),
        "Describe the destination as an object.",
    )
    if destination is None:
        return
    destination_path = f"{path}.destination"
    kind = report.field(
        destination,
        "type",
        destination_path,
        lambda value: in_options(value, DESTINATIONS),
        "Use website, instant_form, whatsapp, messenger, instagram_direct, app, phone_call or catalog.",
    )
    if kind == "website":
        report.field(
            destination,
            "url",
            destination_path,
            url_ok,
            "Enter a public absolute HTTP(S) URL with a valid host and no credentials.",
        )
        evidence(checks, "utm_capture", report, f"{path}.measurement")
        optimization = settings.get("optimization_goal")
        if optimization in ("OFFSITE_CONVERSIONS", "VALUE") or settings.get("objective") == "OUTCOME_SALES":
            required_id(destination, "dataset_id", report, destination_path)
            event = report.field(
                destination,
                "event",
                destination_path,
                text,
                "Enter the platform event used for optimization.",
            )
            source = report.field(
                checks,
                "event_source",
                f"{path}.measurement",
                lambda value: in_options(value, {"browser", "server", "browser_and_server"}),
                "Record the event source as browser, server or browser_and_server.",
            )
            evidence(checks, "event_test", report, f"{path}.measurement")
            if source == "browser_and_server":
                evidence(checks, "deduplication", report, f"{path}.measurement")
            if isinstance(event, str) and event.casefold() == "purchase":
                evidence(checks, "value_currency", report, f"{path}.measurement")
                evidence(
                    checks,
                    "payment_confirmed_trigger",
                    report,
                    f"{path}.measurement",
                    "Verify Purchase fires only after confirmed payment (not on Pix/Boleto QR generation) and record a sanitized evidence_ref.",
                )
        return
    if kind == "instant_form":
        required_id(destination, "page_id", report, destination_path)
        required_id(destination, "form_id", report, destination_path)
        for field in ("lead_terms", "test_lead", "crm_delivery", "follow_up"):
            evidence(checks, field, report, f"{path}.measurement")
        return
    if kind == "whatsapp":
        required_id(destination, "page_id", report, destination_path)
        required_id(destination, "whatsapp_asset_id", report, destination_path)
        mode = destination.get("whatsapp_mode", "manual_app")
        if not in_options(mode, {"manual_app", "cloud_api"}):
            report.error(f"{destination_path}.whatsapp_mode", "Use manual_app or cloud_api for whatsapp_mode.")
        for field in ("linked_destination", "conversation_test", "follow_up", "qualified_lead_and_sales"):
            evidence(checks, field, report, f"{path}.measurement")
        if mode == "cloud_api":
            evidence(
                checks,
                "ctwa_clid_capture",
                report,
                f"{path}.measurement",
                "Verify 1st webhook referral ctwa_clid persistence for Business Messaging CAPI and record a sanitized evidence_ref.",
            )
            evidence(
                checks,
                "template_24_72h_ready",
                report,
                f"{path}.measurement",
                "Verify <24h response SLA and approved templates for the 24h-72h Free Entry Point window and record a sanitized evidence_ref.",
            )
        elif settings.get("optimization_goal") == "MESSAGING_PURCHASE_CONVERSION":
            report.error(
                f"{destination_path}.whatsapp_mode",
                "MESSAGING_PURCHASE_CONVERSION requires whatsapp_mode 'cloud_api' with Business Messaging CAPI.",
            )
        return
    if kind == "messenger":
        required_id(destination, "page_id", report, destination_path)
        for field in ("conversation_test", "follow_up", "qualified_lead_and_sales"):
            evidence(checks, field, report, f"{path}.measurement")
        return
    if kind == "instagram_direct":
        required_id(destination, "page_id", report, destination_path)
        required_id(destination, "instagram_actor_id", report, destination_path)
        for field in ("linked_destination", "conversation_test", "follow_up", "qualified_lead_and_sales"):
            evidence(checks, field, report, f"{path}.measurement")
        return
    if kind == "app":
        required_id(destination, "app_id", report, destination_path)
        report.field(
            destination,
            "store_url",
            destination_path,
            url_ok,
            "Enter a public absolute HTTP(S) app store URL.",
        )
        for field in ("sdk_or_mmp_events", "install_or_event_test"):
            evidence(checks, field, report, f"{path}.measurement")
        return
    if kind == "phone_call":
        required_id(destination, "page_id", report, destination_path)
        report.field(
            destination,
            "call_destination_ref",
            destination_path,
            lambda value: matches(REFERENCE, value),
            "Enter a sanitized reference for the verified business phone routing asset (no raw personal phone numbers).",
        )
        for field in ("call_routing_test", "follow_up"):
            evidence(checks, field, report, f"{path}.measurement")
        return
    if kind == "catalog":
        required_id(destination, "catalog_id", report, destination_path)
        required_id(destination, "product_set_id", report, destination_path)
        if destination.get("url") is not None:
            report.field(
                destination,
                "url",
                destination_path,
                url_ok,
                "Enter a public absolute HTTP(S) fallback URL with a valid host and no credentials.",
            )
        required_id(destination, "dataset_id", report, destination_path)
        event = report.field(
            destination,
            "event",
            destination_path,
            text,
            "Enter the catalog optimization event (e.g. Purchase or ViewContent).",
        )
        evidence(checks, "catalog_match_rate", report, f"{path}.measurement")
        evidence(checks, "event_test", report, f"{path}.measurement")
        if isinstance(event, str) and event.casefold() == "purchase":
            evidence(checks, "value_currency", report, f"{path}.measurement")
            evidence(
                checks,
                "payment_confirmed_trigger",
                report,
                f"{path}.measurement",
                "Verify Purchase fires only after confirmed payment (not on Pix/Boleto QR generation) and record a sanitized evidence_ref.",
            )


def _check_special_category_targeting(targeting, scope, special_categories, report):
    if not any(cat in RESTRICTED_TARGETING_CATEGORIES for cat in special_categories):
        return
    age_max = targeting.get("age_max")
    if isinstance(age_max, int) and not isinstance(age_max, bool) and age_max < 65:
        report.error(
            f"{scope}.targeting.age_max",
            "Special Ad Categories (financial, employment, housing) cannot restrict age_max below 65.",
        )
    genders = targeting.get("genders")
    if genders is not None:
        allowed_all = isinstance(genders, list) and (
            len(genders) == 0 or genders == [0] or set(genders) == {1, 2}
        )
        if not allowed_all:
            report.error(
                f"{scope}.targeting.genders",
                "Special Ad Categories (financial, employment, housing) cannot restrict genders.",
            )
    geo = targeting.get("geo_locations") if isinstance(targeting.get("geo_locations"), dict) else {}
    if targeting.get("zips") or geo.get("zips"):
        report.error(
            f"{scope}.targeting.geo_locations.zips",
            "Special Ad Categories (financial, employment, housing) cannot target by postal/ZIP codes.",
        )
    has_lookalike = bool(targeting.get("lookalike") or targeting.get("lookalike_audiences"))
    custom_audiences = targeting.get("custom_audiences")
    if isinstance(custom_audiences, list):
        for item in custom_audiences:
            if isinstance(item, dict):
                subtype = str(item.get("subtype") or item.get("type") or "").upper()
                if subtype == "LOOKALIKE" or item.get("is_lookalike") is True:
                    has_lookalike = True
    if has_lookalike:
        report.error(
            f"{scope}.targeting.lookalike",
            "Special Ad Categories (financial, employment, housing) cannot use Lookalike audiences.",
        )


def _check_url_parameters(url_params, path, report):
    param_path = f"{path}.settings.url_parameters"
    if url_params is None or (isinstance(url_params, str) and not url_params.strip()):
        report.warning(
            param_path,
            "Add dynamic tracking parameters (via scripts/utm.py --parameters-only) including meta_ad_id={{ad.id}}.",
        )
        return
    if not isinstance(url_params, str):
        report.error(param_path, "url_parameters must be a query string.")
        return
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url_params):
        report.error(param_path, "Remove whitespace and control characters from url_parameters.")
        return
    pairs = parse_qsl(url_params, keep_blank_values=True)
    if any(key.casefold() in URL_PARAM_SENSITIVE_KEYS for key, _ in pairs) or EMAIL_RE.search(unquote(url_params)):
        report.error(param_path, "Remove credentials, click identifiers, or personal data from url_parameters.")
        return
    keys_lower = {key.casefold() for key, _ in pairs}
    if "meta_ad_id" not in keys_lower:
        report.warning(
            param_path,
            "Include meta_ad_id={{ad.id}} in url_parameters for deterministic checkout/CRM joins.",
        )


def validate_plan(plan):
    check_version(plan, "Plan")
    report = Report()
    account = plan.get("account")
    if account is None:
        report.pending("account", "Select the ad account and record its ID, currency and timezone before a live build.")
    else:
        check_account(account, report)

    if not isinstance(plan.get("campaign"), dict):
        report.error("campaign", "Add one campaign object.")
    for field in ("ad_sets", "creatives", "ads"):
        value = plan.get(field)
        if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
            report.error(field, "Use an array of objects.")
        elif not value:
            report.pending(field, "Add at least one object before the live build.")
    if any(
        not isinstance(plan.get(field), list) or not all(isinstance(item, dict) for item in plan[field])
        for field in ("ad_sets", "creatives", "ads")
    ) or not isinstance(plan.get("campaign"), dict):
        return report, {}

    campaign = plan["campaign"]
    campaign_settings = campaign.get("settings")
    objective = campaign_settings.get("objective") if isinstance(campaign_settings, dict) else None
    raw_special = campaign_settings.get("special_ad_categories") if isinstance(campaign_settings, dict) else None
    special_categories = [item for item in raw_special if isinstance(item, str)] if isinstance(raw_special, list) else []
    campaign_bid_strategy = campaign_settings.get("bid_strategy") if isinstance(campaign_settings, dict) else None

    budget_policy = plan.get("budget") if isinstance(plan.get("budget"), dict) else {}
    evergreen_allowed = budget_policy.get("type") == "daily" and budget_policy.get("hard_total") is False

    measurements = plan.get("measurement")
    if measurements is None:
        measurements = {}
    if not isinstance(measurements, dict):
        report.error("measurement", "Use an object keyed by ad set key.")
        measurements = {}

    entities = {}
    names = set()
    dates = {}
    for kind, path, entity in object_list(plan):
        key = report.field(entity, "key", path, lambda value: matches(KEY, value), "Give the object a stable local key.")
        if key in entities:
            report.error(f"{path}.key", "Choose a unique local key across all objects.")
        elif key:
            entities[key] = (kind, entity)
        name = report.field(entity, "name", path, text, "Choose an exact, unique name within this parent for reconciliation.")
        parent = entity.get("ad_set_key") if kind == "ad" else None
        if name and (parent is None or isinstance(parent, str)):
            namespace = (kind, parent, name)
            if namespace in names:
                report.error(f"{path}.name", "Choose a unique exact name within this parent.")
            names.add(namespace)
        if kind != "creative":
            report.field(
                entity,
                "draft_status",
                path,
                lambda value: in_options(value, DRAFT_STATUSES),
                "Confirm the connector's non-delivering configured status as DRAFT or PAUSED.",
            )
        elif entity.get("draft_status") is not None:
            report.error(f"{path}.draft_status", "Use null for a creative.")
        if kind == "creative" and "existing_id" in entity:
            required_id(entity, "existing_id", report, path)
        settings = report.field(
            entity,
            "settings",
            path,
            lambda value: isinstance(value, dict),
            "Enter normalized, observable object settings as an object.",
        )
        if settings is None:
            continue
        scope = f"{path}.settings"
        if kind == "campaign":
            report.field(
                settings,
                "objective",
                scope,
                lambda value: in_options(value, OBJECTIVES),
                "Choose an ODAX campaign objective. Verify current account eligibility with the connector.",
            )
            cats = report.field(
                settings,
                "special_ad_categories",
                scope,
                lambda value: isinstance(value, list) and all(text(item) for item in value),
                "Record the special ad categories explicitly, with [] when none apply.",
            )
            if isinstance(cats, list):
                unknown = [item for item in cats if item not in SPECIAL_AD_CATEGORIES]
                if unknown:
                    report.error(
                        f"{scope}.special_ad_categories",
                        f"Unknown special ad categories: {', '.join(unknown)}. Use {', '.join(sorted(SPECIAL_AD_CATEGORIES))} or [].",
                    )
        elif kind == "ad_set":
            validate_ad_set(
                settings,
                path,
                key,
                objective,
                special_categories,
                campaign_bid_strategy,
                evergreen_allowed,
                account,
                measurements,
                report,
                dates,
            )
        elif kind == "creative":
            validate_creative(entity, settings, scope, special_categories, report)
        elif "creative_id" in settings:
            report.error(f"{scope}.creative_id", "Reference creative_key on the ad. The journal resolves the external creative ID.")

    validate_relationships(plan, entities, report)
    budget = validate_budget(plan, dates, account, report)
    return report, budget


def validate_ad_set(
    settings,
    path,
    key,
    objective,
    special_categories,
    campaign_bid_strategy,
    evergreen_allowed,
    account,
    measurements,
    report,
    dates,
):
    scope = f"{path}.settings"
    start_raw = report.field(
        settings,
        "start_at",
        scope,
        parse_time,
        "Enter the scheduled start as an ISO timestamp with account UTC offset.",
    )
    end_value = settings.get("end_at")
    if evergreen_allowed and (end_value is None or end_value == ""):
        end_raw = None
        report.warning(
            f"{scope}.end_at",
            "Evergreen daily campaign without end_at: schedule periodic pacing and spend-cap reviews.",
        )
    else:
        end_raw = report.field(
            settings,
            "end_at",
            scope,
            parse_time,
            "Enter the scheduled end as an ISO timestamp with account UTC offset.",
        )

    start_dt = parse_time(start_raw) if start_raw else None
    end_dt = parse_time(end_raw) if end_raw else None
    if start_dt and end_dt:
        if end_dt <= start_dt:
            report.error(f"{scope}.end_at", "Schedule the end after the start.")
        elif key:
            dates[key] = (start_dt, end_dt)
    elif start_dt and evergreen_allowed and (end_value is None or end_value == "") and key:
        dates[key] = (start_dt, None)

    points = [pt for pt in (start_dt, end_dt) if pt is not None]
    if points:
        zone = account.get("timezone") if isinstance(account, dict) else None
        if isinstance(zone, str) and zone:
            try:
                account_zone = ZoneInfo(zone)
            except (ZoneInfoNotFoundError, ValueError):
                account_zone = None
                if zone != "UTC" and not tzdata_available():
                    report.warning(
                        scope,
                        "Local IANA timezone database (tzdata) is unavailable; confirm start_at/end_at UTC offsets against account readback.",
                    )
            if account_zone and any(point.astimezone(account_zone).utcoffset() != point.utcoffset() for point in points):
                report.error(scope, "Use the account timezone's UTC offset at each scheduled date.")

    goal = report.field(
        settings,
        "optimization_goal",
        scope,
        text,
        "Choose an optimization goal verified for the destination.",
    )
    if goal and goal not in OPTIMIZATION_GOALS:
        report.warning(
            f"{scope}.optimization_goal",
            f"Optimization goal {goal!r} is outside the standard ODAX list; verify eligibility against the live connector schema.",
        )

    targeting = report.field(
        settings,
        "targeting",
        scope,
        lambda value: isinstance(value, dict) and bool(value),
        "Record the selected audience and geography in targeting.",
    )
    if isinstance(targeting, dict):
        _check_special_category_targeting(targeting, scope, special_categories, report)

    placements = report.field(
        settings,
        "placements",
        scope,
        lambda value: isinstance(value, dict),
        "Record automatic or manual placements and the groups to review.",
    )
    if placements is not None:
        report.field(
            placements,
            "mode",
            f"{scope}.placements",
            lambda value: in_options(value, {"automatic", "manual"}),
            "Use automatic or manual.",
        )
        report.field(
            placements,
            "groups",
            f"{scope}.placements",
            lambda value: isinstance(value, list)
            and bool(value)
            and all(in_options(item, PLACEMENTS) for item in value)
            and len(value) == len(set(value)),
            "List unique groups from feed, stories, reels and other.",
        )
        if placements.get("mode") == "automatic":
            report.warning(
                f"{scope}.placements",
                "Confirm eligible placements and adapt the review groups to the account's readback.",
            )

    checks = measurements.get(key, {})
    if not isinstance(checks, dict):
        report.error(f"measurement.{key}", "Record an object of destination checks for this ad set.")
        checks = {}
    destination_checks(dict(settings, objective=objective), checks, report, scope)

    destination = settings.get("destination")
    dest_type = destination.get("type") if isinstance(destination, dict) else None
    if dest_type == "instant_form" and objective and objective != "OUTCOME_LEADS":
        report.error(f"{scope}.destination.type", "Use the leads objective for the version 1 instant-form profile.")
    if dest_type in ("whatsapp", "messenger", "instagram_direct") and objective and objective not in (
        "OUTCOME_ENGAGEMENT", "OUTCOME_LEADS", "OUTCOME_SALES",
    ):
        report.error(f"{scope}.destination.type", f"Verify eligibility for engagement, leads or sales {dest_type} profiles.")
    if dest_type == "app" and objective and objective not in ("OUTCOME_APP_PROMOTION", "OUTCOME_SALES", "OUTCOME_TRAFFIC"):
        report.error(f"{scope}.destination.type", "Use OUTCOME_APP_PROMOTION, OUTCOME_SALES or OUTCOME_TRAFFIC for app destinations.")
    if dest_type == "phone_call" and objective and objective not in ("OUTCOME_LEADS", "OUTCOME_TRAFFIC", "OUTCOME_SALES"):
        report.error(f"{scope}.destination.type", "Use OUTCOME_LEADS, OUTCOME_TRAFFIC or OUTCOME_SALES for phone_call destinations.")
    if dest_type == "catalog" and objective and objective not in ("OUTCOME_SALES", "OUTCOME_TRAFFIC", "OUTCOME_ENGAGEMENT"):
        report.error(f"{scope}.destination.type", "Use OUTCOME_SALES, OUTCOME_TRAFFIC or OUTCOME_ENGAGEMENT for catalog/DPA destinations.")

    attribution_model = settings.get("attribution_model")
    if attribution_model is not None:
        if not in_options(attribution_model, {"standard", "incremental"}):
            report.error(f"{scope}.attribution_model", "Use standard or incremental for attribution_model.")
        elif attribution_model == "incremental":
            if objective and objective not in ("OUTCOME_SALES", "OUTCOME_ENGAGEMENT", "OUTCOME_LEADS"):
                report.error(
                    f"{scope}.attribution_model",
                    "Incremental Attribution is eligible only for OUTCOME_SALES, OUTCOME_ENGAGEMENT or OUTCOME_LEADS.",
                )
            if dest_type and dest_type != "website":
                report.error(
                    f"{scope}.attribution_model",
                    "Incremental Attribution requires a website destination.",
                )
            ad_set_bid_strategy = settings.get("bid_strategy")
            effective_bid_strategy = ad_set_bid_strategy or campaign_bid_strategy
            if effective_bid_strategy is not None and effective_bid_strategy != "LOWEST_COST_WITHOUT_CAP":
                report.error(
                    f"{scope}.attribution_model",
                    "Incremental Attribution is incompatible with bid or cost caps (use LOWEST_COST_WITHOUT_CAP or omit bid_strategy).",
                )
            if settings.get("bid_amount") is not None:
                report.error(
                    f"{scope}.bid_amount",
                    "Incremental Attribution is incompatible with bid_amount caps.",
                )
            report.warning(
                f"{scope}.attribution_model",
                "Incremental Attribution is immutable after publishing and cannot be toggled off on a published ad set.",
            )


def _validate_degrees_of_freedom(dof, policy, path, report):
    dof_path = f"{path}.degrees_of_freedom_spec"
    if not isinstance(dof, dict) or not isinstance(dof.get("creative_features_spec"), dict) or not dof["creative_features_spec"]:
        report.error(
            dof_path,
            "degrees_of_freedom_spec must contain a non-empty creative_features_spec object.",
        )
        return
    for feature, config in dof["creative_features_spec"].items():
        feat_path = f"{dof_path}.creative_features_spec.{feature}"
        if not isinstance(config, dict) or not in_options(config.get("enroll_status"), {"OPT_IN", "OPT_OUT"}):
            report.error(feat_path, "Each feature in creative_features_spec requires enroll_status OPT_IN or OPT_OUT.")
        elif policy == "opt_out_all" and config.get("enroll_status") != "OPT_OUT":
            report.error(feat_path, "creative_enhancements_policy is opt_out_all; every feature must be OPT_OUT.")


def validate_creative(entity, settings, path, special_categories, report):
    required_id(settings, "page_id", report, path)
    copy_obj = report.field(
        settings,
        "copy",
        path,
        lambda value: isinstance(value, dict) and any(text(item) for item in value.values()),
        "Record the exact creative copy as an object.",
    )
    if isinstance(copy_obj, dict):
        for field_name, field_val in copy_obj.items():
            texts = []
            if isinstance(field_val, str) and field_val.strip():
                texts.append(field_val)
            elif isinstance(field_val, list):
                texts.extend(item for item in field_val if isinstance(item, str) and item.strip())
            for raw_text in texts:
                for finding in policy_lint.lint(raw_text):
                    if finding["severity"] == "HIGH":
                        report.error(
                            f"{path}.copy.{field_name}",
                            f"Policy lint HIGH ({finding['rule']}): {finding['hint']}",
                        )
                    elif finding["severity"] == "MEDIUM":
                        report.warning(
                            f"{path}.copy.{field_name}",
                            f"Policy lint MEDIUM ({finding['rule']}): {finding['hint']}",
                        )

    if "standard_enhancements" in settings:
        report.error(
            f"{path}.standard_enhancements",
            "Legacy single-toggle standard_enhancements is deprecated (API v22+ Error 100 / subcode 3858504). Use creative_enhancements_policy and granular degrees_of_freedom_spec.creative_features_spec.",
        )

    has_policy = "creative_enhancements_policy" in entity or "creative_enhancements_policy" in settings
    policy = entity.get("creative_enhancements_policy") if "creative_enhancements_policy" in entity else settings.get("creative_enhancements_policy")
    dof = settings.get("degrees_of_freedom_spec")
    if has_policy:
        if policy is None or policy == "":
            report.pending(
                f"{path}.creative_enhancements_policy",
                "Set creative_enhancements_policy to opt_out_all, selective or allow_defaults.",
            )
        elif not in_options(policy, CREATIVE_ENHANCEMENT_POLICIES):
            report.error(
                f"{path}.creative_enhancements_policy",
                "Use opt_out_all, selective or allow_defaults for creative_enhancements_policy.",
            )
        elif policy == "allow_defaults":
            if special_categories:
                report.error(
                    f"{path}.creative_enhancements_policy",
                    "Special Ad Categories cannot use allow_defaults for Advantage+ Creative enhancements; use opt_out_all or selective.",
                )
            else:
                report.warning(
                    f"{path}.creative_enhancements_policy",
                    "Advantage+ Creative allow_defaults can alter copy, crop visuals or add audio; inspect previews closely.",
                )
        elif policy == "selective" and dof is None:
            report.pending(
                f"{path}.degrees_of_freedom_spec",
                "Provide granular degrees_of_freedom_spec.creative_features_spec for selective creative_enhancements_policy.",
            )
    elif special_categories and dof is None and settings.get("enhancements") != "disabled":
        report.error(
            f"{path}.creative_enhancements_policy",
            "Special Ad Categories require explicit creative_enhancements_policy (opt_out_all or selective) with granular degrees_of_freedom_spec.",
        )
    if dof is not None:
        _validate_degrees_of_freedom(dof, policy, path, report)

    has_product_set = "product_set_id" in settings and settings.get("product_set_id") is not None
    if has_product_set:
        required_id(settings, "product_set_id", report, path)
    media = settings.get("media")
    if has_product_set and (media is None or media == []):
        return
    media = report.field(
        settings,
        "media",
        path,
        lambda value: isinstance(value, list) and bool(value),
        "List the creative's exact asset IDs, types and formats (or specify product_set_id for a catalog creative).",
    )
    if media is None:
        return
    for index, item in enumerate(media):
        item_path = f"{path}.media[{index}]"
        if not isinstance(item, dict):
            report.error(item_path, "Use a media object.")
            continue
        report.field(item, "type", item_path, lambda value: in_options(value, {"image", "video"}), "Use image or video.")
        report.field(item, "format", item_path, lambda value: in_options(value, FORMATS), "Use 4:5, 1:1, 9:16, 16:9 or other.")
        report.field(
            item,
            "asset_id",
            item_path,
            lambda value: matches(REFERENCE, value),
            "Enter the confirmed platform asset ID, hash or opaque stable reference.",
        )


def validate_relationships(plan, entities, report):
    used_sets = set()
    used_creatives = set()
    fit = {"feed": ("4:5", "1:1"), "stories": ("9:16",), "reels": ("9:16",), "other": tuple(FORMATS)}
    for index, ad in enumerate(plan["ads"]):
        path = f"ads[{index}]"
        references = {}
        for field, kind in (("ad_set_key", "ad_set"), ("creative_key", "creative")):
            key = report.field(ad, field, path, lambda value: matches(KEY, value), "Reference the dependency's local key.")
            if key and (key not in entities or entities[key][0] != kind):
                report.error(f"{path}.{field}", f"Reference an existing {kind} key in this plan.")
            elif key:
                references[kind] = entities[key][1].get("settings")
                (used_sets if kind == "ad_set" else used_creatives).add(key)
        ad_set = references.get("ad_set")
        creative = references.get("creative")
        if not isinstance(ad_set, dict) or not isinstance(creative, dict):
            continue
        placement = ad_set.get("placements")
        media = creative.get("media")
        destination = ad_set.get("destination")
        dest_type = destination.get("type") if isinstance(destination, dict) else None
        if dest_type in ("instant_form", "whatsapp", "messenger", "instagram_direct", "phone_call"):
            page = destination.get("page_id")
            if page and creative.get("page_id") and creative["page_id"] != page:
                report.error(path, "Use the same page for the creative and its destination.")
        if dest_type == "website":
            ad_settings = ad.get("settings") if isinstance(ad.get("settings"), dict) else {}
            _check_url_parameters(ad_settings.get("url_parameters"), path, report)
        if creative.get("product_set_id") and not media:
            continue
        if not isinstance(placement, dict) or not isinstance(placement.get("groups"), list) or not isinstance(media, list):
            continue
        formats = [item.get("format") for item in media if isinstance(item, dict)]
        for group in placement["groups"]:
            if in_options(group, PLACEMENTS) and not any(value in fit[group] for value in formats):
                report.pending(path, f"Supply media suited to {group} or change the intended placement group after review.")
            if group == "other":
                report.warning(path, "Verify the dimensions and crop of each placement grouped under other.")
    for key, (kind, _entity) in entities.items():
        if (kind == "ad_set" and key not in used_sets) or (kind == "creative" and key not in used_creatives):
            report.pending(key, f"Use this {kind} in an ad or remove it from the launch plan.")


def validate_budget(plan, dates, account, report):
    policy = report.field(
        plan,
        "budget",
        "plan",
        lambda value: isinstance(value, dict),
        "Record the agreed budget allocation, type and total.",
    )
    if policy is None:
        return {}
    allocation = report.field(
        policy,
        "allocation",
        "budget",
        lambda value: in_options(value, {"CBO", "ABO"}),
        "Choose campaign-level CBO or ad-set-level ABO.",
    )
    kind = report.field(
        policy,
        "type",
        "budget",
        lambda value: in_options(value, {"daily", "total"}),
        "Choose daily or total (lifetime).",
    )
    ceiling = report.field(
        policy,
        "approved_total_minor",
        "budget",
        positive_int,
        "Enter the authorized total media amount as a positive integer in account minor units.",
    )
    hard_total = report.field(
        policy,
        "hard_total",
        "budget",
        lambda value: type(value) is bool,
        "State whether the authorized total must be enforced as a hard cap.",
    )
    budget_sharing = policy.get("budget_sharing", False)
    if type(budget_sharing) is not bool:
        report.error("budget.budget_sharing", "Use a boolean true or false for budget_sharing.")
        budget_sharing = False

    cap = policy.get("cap")
    if kind == "daily":
        report.warning("budget.type", "Daily amount is a delivery setting. The schedule estimate is nominal and daily delivery may vary.")
        if hard_total is True:
            if not isinstance(cap, dict) or not matches(REFERENCE, cap.get("evidence_ref")) or not text(cap.get("mechanism")):
                report.pending(
                    "budget.cap",
                    "Confirm a spend-cap mechanism for this launch and record its evidence and amount, or use total budgets.",
                )
            elif not positive_int(cap.get("amount_minor")) or (ceiling and cap["amount_minor"] > ceiling):
                report.error("budget.cap.amount_minor", "Record a positive cap at or below the authorized total.")
    elif cap is not None:
        report.error("budget.cap", "Use a verified cap with the daily budget profile, or omit it with total budgets.")

    amounts = {}
    for entity_kind, path, entity in object_list(plan):
        if entity_kind not in ("campaign", "ad_set") or not allocation:
            continue
        settings = entity.get("settings")
        if not isinstance(settings, dict):
            continue
        should_hold_budget = (allocation == "CBO" and entity_kind == "campaign") or (
            allocation == "ABO" and entity_kind == "ad_set"
        )
        value = settings.get("budget")
        money_path = f"{path}.settings.budget"
        if should_hold_budget:
            if value is None:
                report.pending(money_path, "Enter the budget at the chosen allocation level.")
            elif not isinstance(value, dict) or set(value) != {"type", "amount_minor"}:
                report.error(money_path, "Use exactly type and amount_minor for a single daily or total budget.")
            elif not in_options(value["type"], {"daily", "total"}) or (kind and value["type"] != kind):
                report.error(f"{money_path}.type", "Match the plan's one declared budget type.")
            elif not positive_int(value["amount_minor"]):
                report.error(f"{money_path}.amount_minor", "Use a positive integer in account minor units.")
            elif isinstance(entity.get("key"), str):
                amounts[entity["key"]] = value["amount_minor"]
        elif value is not None:
            report.error(money_path, "Remove the budget from this level for the chosen allocation.")

    bound = None
    basis = {"daily": "nominal_calendar_days", "total": "configured_lifetime_amount"}.get(kind)
    max_single_day_minor = None
    weekly_cap_minor = None
    short_flight_exposure_minor = None

    if kind == "total" and amounts:
        bound = sum(amounts.values())
    elif kind == "daily" and amounts:
        total_daily = sum(amounts.values())
        day_mult = Decimal("2.10") if budget_sharing else Decimal("1.75")
        week_mult = Decimal("8.4") if budget_sharing else Decimal("7")
        max_single_day_minor = _round_minor(Decimal(total_daily) * day_mult)
        weekly_cap_minor = _round_minor(Decimal(total_daily) * week_mult)

        def calendar_days(start, end):
            ending = end - timedelta(microseconds=1)
            return (ending.date() - start.date()).days + 1

        if dates and len(dates) == len(plan["ad_sets"]):
            has_evergreen = any(window[1] is None for window in dates.values())
            if has_evergreen and hard_total is False:
                bound = None
                basis = "evergreen_daily"
            elif not has_evergreen:
                if allocation == "CBO":
                    span_days = calendar_days(min(x[0] for x in dates.values()), max(x[1] for x in dates.values()))
                    bound = total_daily * span_days
                    if span_days < 7:
                        short_flight_exposure_minor = min(max_single_day_minor * span_days, weekly_cap_minor)
                elif allocation == "ABO" and set(dates) == set(amounts):
                    bound = sum(amounts[key] * calendar_days(*window) for key, window in dates.items())
                    short_sets = [
                        (key, calendar_days(*window))
                        for key, window in dates.items()
                        if calendar_days(*window) < 7
                    ]
                    if short_sets:
                        exposure = 0
                        for key, window in dates.items():
                            n_days = calendar_days(*window)
                            daily_val = Decimal(amounts[key])
                            if n_days < 7:
                                exposure += min(_round_minor(daily_val * day_mult) * n_days, _round_minor(daily_val * week_mult))
                            else:
                                exposure += amounts[key] * n_days
                        short_flight_exposure_minor = exposure

        if short_flight_exposure_minor is not None and hard_total is False:
            report.warning(
                "budget.type",
                (
                    f"Short daily flight (<7 days) without hard_total: Meta daily pacing can spend up to "
                    f"{max_single_day_minor} minor units in one day and up to {short_flight_exposure_minor} "
                    "minor units over the flight. Use a total (lifetime) budget or verified spend cap to bound spend."
                ),
            )

    if bound is not None and ceiling and bound > ceiling:
        report.error(
            "budget.approved_total_minor",
            "Reduce the configured total or nominal scheduled spend, or obtain a newly authorized total.",
        )

    currency = account.get("currency") if isinstance(account, dict) else None
    summary = {
        "allocation": allocation,
        "type": kind,
        "currency": currency if matches(CURRENCY, currency) else None,
        "approved_total_minor": ceiling,
        "hard_total": hard_total,
        "scheduled_total_minor": bound,
        "scheduled_total_basis": basis,
    }
    if kind == "daily":
        summary["budget_sharing"] = budget_sharing
        summary["max_single_day_minor"] = max_single_day_minor
        summary["weekly_cap_minor"] = weekly_cap_minor
        summary["short_flight_exposure_minor"] = short_flight_exposure_minor
    return summary


def require_live_plan(plan):
    report, _budget = validate_plan(plan)
    if not report.ready:
        raise ContractError("Plan has blocking errors or pending items. Run preflight.py PLAN --live.")
    return digest(plan)


def main():
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--live", action="store_true", help="Block when account, destination evidence or other required data is pending.")
    args = parser.parse_args()
    try:
        plan = read_json(args.plan)
        report, budget = validate_plan(plan)
        output = {
            "version": SCHEMA_VERSION,
            "schema_version": SCHEMA_VERSION,
            "valid": report.valid,
            "live_ready": report.ready,
            "plan_digest": digest(plan),
            "budget": budget,
            "issues": report.issues,
        }
        code = 0 if (report.ready if args.live else report.valid) else 1
    except ContractError as exc:
        output, code = {"version": SCHEMA_VERSION, "schema_version": SCHEMA_VERSION, "error": str(exc)}, 2
    print(emit_json(output))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
