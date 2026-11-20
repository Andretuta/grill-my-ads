#!/usr/bin/env python3
"""Deterministically convert raw Meta Ads MCP / Graph API readbacks into sanitized v1 snapshots."""

import argparse
import hashlib
import re
from pathlib import Path

from _cli import parse_iso_datetime
from launch_model import (
    IDENTIFIER,
    REFERENCE,
    SCHEMA_VERSION,
    ContractError,
    configure_stdout,
    emit_json,
    expected_object,
    matches,
    read_json,
    validate_snapshot,
)

KIND_ALIASES = {
    "campaign": "campaign",
    "campaigns": "campaign",
    "adset": "ad_set",
    "adsets": "ad_set",
    "ad_set": "ad_set",
    "ad_sets": "ad_set",
    "creative": "creative",
    "creatives": "creative",
    "adcreative": "creative",
    "ad": "ad",
    "ads": "ad",
}

EVENT_NAME_MAP = {
    "PURCHASE": "Purchase",
    "LEAD": "Lead",
    "COMPLETE_REGISTRATION": "CompleteRegistration",
    "INITIATE_CHECKOUT": "InitiateCheckout",
    "ADD_TO_CART": "AddToCart",
    "VIEW_CONTENT": "ViewContent",
    "SUBSCRIBE": "Subscribe",
    "CONTACT": "Contact",
    "SCHEDULE": "Schedule",
    "SUBMIT_APPLICATION": "SubmitApplication",
}

PREVIEW_FORMAT_MAP = {
    "MOBILE_FEED_STANDARD": "feed",
    "DESKTOP_FEED_STANDARD": "feed",
    "INSTAGRAM_STANDARD": "feed",
    "INSTAGRAM_EXPLORE_CONTEXTUAL": "feed",
    "INSTAGRAM_EXPLORE_GRID_HOME": "feed",
    "FACEBOOK_STORY_MOBILE": "stories",
    "INSTAGRAM_STORY": "stories",
    "MESSENGER_MOBILE_STORY_MEDIA": "stories",
    "FACEBOOK_REELS_MOBILE": "reels",
    "INSTAGRAM_REELS": "reels",
    "FACEBOOK_REELS_OVERLAY": "reels",
}

FEED_POSITIONS = frozenset({
    "feed", "stream", "profile_feed", "explore", "explore_home",
    "marketplace", "search", "biz_disco_feed", "video_feeds",
})
STORIES_POSITIONS = frozenset({
    "story", "facebook_stories", "instagram_stories", "messenger_stories",
})
REELS_POSITIONS = frozenset({
    "reels", "facebook_reels", "instagram_reels", "reels_overlay", "ig_reels",
})

TARGETING_ALLOWLIST = frozenset({
    "countries",
    "geo_locations",
    "age_min",
    "age_max",
    "genders",
    "custom_audiences",
    "excluded_custom_audiences",
    "flexible_spec",
    "targeting_automation",
    "zips",
    "lookalike",
    "lookalike_audiences",
})

PLACEMENT_KEYS = frozenset({
    "publisher_platforms",
    "facebook_positions",
    "instagram_positions",
    "messenger_positions",
    "audience_network_positions",
    "device_platforms",
})

EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.I)
META_TOKEN_RE = re.compile(r"\bEAA[A-Za-z0-9]{16,}\b")


def _strip_act(value):
    if value is None:
        return None
    text = str(value).strip()
    if text.lower().startswith("act_"):
        text = text[4:]
    return text


def _iso(value, label):
    try:
        return parse_iso_datetime(str(value)).isoformat()
    except ValueError as exc:
        raise ContractError(f"Invalid ISO timestamp in {label}.") from exc


def _assert_clean_text(value, label):
    if isinstance(value, str):
        if META_TOKEN_RE.search(value) or EMAIL_RE.search(value):
            raise ContractError(f"Sensitive token or personal email detected in {label}; strip secrets before adapting.")
    return value


def _sanitize_recursive(value, label):
    if isinstance(value, str):
        return _assert_clean_text(value, label)
    if isinstance(value, list):
        return [_sanitize_recursive(item, label) for item in value]
    if isinstance(value, dict):
        return {k: _sanitize_recursive(v, label) for k, v in value.items()}
    return value


def _parse_int_minor(raw_val, label):
    if isinstance(raw_val, bool):
        raise ContractError(f"Invalid budget amount in {label}.")
    if isinstance(raw_val, int):
        return raw_val
    if isinstance(raw_val, str) and raw_val.strip().isdigit():
        return int(raw_val.strip())
    raise ContractError(f"Budget amount in {label} must be a positive integer in minor units.")


def _extract_budget(raw):
    if raw.get("daily_budget") not in (None, "", 0, "0"):
        return {"type": "daily", "amount_minor": _parse_int_minor(raw["daily_budget"], "daily_budget")}
    if raw.get("lifetime_budget") not in (None, "", 0, "0"):
        return {"type": "total", "amount_minor": _parse_int_minor(raw["lifetime_budget"], "lifetime_budget")}
    budget_obj = raw.get("budget")
    if isinstance(budget_obj, dict):
        btype = str(budget_obj.get("type", "")).strip().lower()
        if btype == "lifetime":
            btype = "total"
        return {
            "type": btype,
            "amount_minor": _parse_int_minor(budget_obj.get("amount_minor"), "budget.amount_minor"),
        }
    return None


def _normalize_placements_and_targeting(raw_targeting, explicit_placements):
    targeting = {}
    inferred_groups = []
    has_manual_placements = False

    if isinstance(raw_targeting, dict):
        for key in PLACEMENT_KEYS:
            if key in raw_targeting and raw_targeting[key]:
                has_manual_placements = True
                if key.endswith("_positions") and isinstance(raw_targeting[key], list):
                    for pos in raw_targeting[key]:
                        p = str(pos).strip().lower()
                        if p in FEED_POSITIONS:
                            inferred_groups.append("feed")
                        elif p in STORIES_POSITIONS:
                            inferred_groups.append("stories")
                        elif p in REELS_POSITIONS:
                            inferred_groups.append("reels")
                        elif p:
                            inferred_groups.append("other")

        for key, value in raw_targeting.items():
            if key in PLACEMENT_KEYS or key not in TARGETING_ALLOWLIST or value is None:
                continue
            if key == "geo_locations" and isinstance(value, dict):
                if set(value.keys()) == {"countries"} and isinstance(value.get("countries"), list):
                    targeting["countries"] = [str(c).upper() for c in value["countries"]]
                else:
                    targeting["geo_locations"] = _sanitize_recursive(value, "targeting.geo_locations")
            else:
                targeting[key] = _sanitize_recursive(value, f"targeting.{key}")

    if isinstance(explicit_placements, dict):
        placements = {
            "mode": str(explicit_placements.get("mode", "manual")),
            "groups": list(explicit_placements.get("groups", [])),
        }
    elif has_manual_placements:
        order = ("feed", "stories", "reels", "other")
        unique_groups = [g for g in order if g in inferred_groups]
        placements = {"mode": "manual", "groups": unique_groups or ["other"]}
    else:
        placements = {"mode": "automatic", "groups": ["feed", "stories", "reels"]}

    return targeting, placements


def _normalize_event_name(raw_event):
    if not isinstance(raw_event, str):
        return raw_event
    cleaned = raw_event.strip()
    return EVENT_NAME_MAP.get(cleaned.upper(), cleaned)


def _extract_destination(raw):
    if isinstance(raw.get("destination"), dict):
        allowed = {
            "type", "url", "dataset_id", "event", "page_id", "form_id",
            "whatsapp_asset_id", "whatsapp_mode", "instagram_actor_id",
            "app_id", "store_url", "call_destination_ref", "catalog_id", "product_set_id",
        }
        return {k: _sanitize_recursive(v, f"destination.{k}") for k, v in raw["destination"].items() if k in allowed and v is not None}

    dest_type_raw = str(raw.get("destination_type", "")).strip().upper()
    promoted = raw.get("promoted_object") if isinstance(raw.get("promoted_object"), dict) else {}

    if dest_type_raw == "WEBSITE" or (not dest_type_raw and (raw.get("website_url") or promoted.get("pixel_id"))):
        dest = {"type": "website"}
        url = raw.get("website_url") or raw.get("link_url") or promoted.get("website_url")
        if url:
            dest["url"] = _assert_clean_text(str(url).strip(), "destination.url")
        dataset_id = promoted.get("dataset_id") or promoted.get("pixel_id")
        if dataset_id is not None:
            dest["dataset_id"] = str(dataset_id).strip()
        event = promoted.get("custom_event_type") or promoted.get("event")
        if event:
            dest["event"] = _normalize_event_name(str(event))
        return dest

    if dest_type_raw == "WHATSAPP":
        dest = {"type": "whatsapp"}
        if promoted.get("page_id") is not None:
            dest["page_id"] = str(promoted["page_id"]).strip()
        wa_id = promoted.get("whatsapp_asset_id") or promoted.get("whatsapp_phone_number_id") or raw.get("whatsapp_asset_id")
        if wa_id is not None:
            dest["whatsapp_asset_id"] = str(wa_id).strip()
        if raw.get("whatsapp_mode"):
            dest["whatsapp_mode"] = str(raw["whatsapp_mode"]).strip()
        return dest

    if dest_type_raw in ("ON_AD", "LEAD_GENERATION", "INSTANT_FORM"):
        dest = {"type": "instant_form"}
        if promoted.get("page_id") is not None:
            dest["page_id"] = str(promoted["page_id"]).strip()
        form_id = promoted.get("lead_gen_form_id") or promoted.get("form_id") or raw.get("form_id")
        if form_id is not None:
            dest["form_id"] = str(form_id).strip()
        return dest

    if dest_type_raw == "MESSENGER":
        dest = {"type": "messenger"}
        if promoted.get("page_id") is not None:
            dest["page_id"] = str(promoted["page_id"]).strip()
        return dest

    if dest_type_raw == "INSTAGRAM_DIRECT":
        dest = {"type": "instagram_direct"}
        if promoted.get("page_id") is not None:
            dest["page_id"] = str(promoted["page_id"]).strip()
        ig_id = promoted.get("instagram_actor_id") or raw.get("instagram_actor_id")
        if ig_id is not None:
            dest["instagram_actor_id"] = str(ig_id).strip()
        return dest

    if dest_type_raw == "APP":
        dest = {"type": "app"}
        if promoted.get("application_id") is not None:
            dest["app_id"] = str(promoted["application_id"]).strip()
        if promoted.get("object_store_url"):
            dest["store_url"] = _assert_clean_text(str(promoted["object_store_url"]).strip(), "destination.store_url")
        return dest

    if dest_type_raw == "PHONE_CALL":
        dest = {"type": "phone_call"}
        if promoted.get("page_id") is not None:
            dest["page_id"] = str(promoted["page_id"]).strip()
        if raw.get("call_destination_ref"):
            dest["call_destination_ref"] = str(raw["call_destination_ref"]).strip()
        return dest

    if dest_type_raw == "CATALOG" or promoted.get("product_set_id"):
        dest = {"type": "catalog"}
        for src_k, dst_k in (
            ("catalog_id", "catalog_id"),
            ("product_set_id", "product_set_id"),
            ("pixel_id", "dataset_id"),
            ("dataset_id", "dataset_id"),
        ):
            if promoted.get(src_k) is not None:
                dest[dst_k] = str(promoted[src_k]).strip()
        if promoted.get("custom_event_type"):
            dest["event"] = _normalize_event_name(str(promoted["custom_event_type"]))
        return dest

    raise ContractError("Could not determine destination from raw ad set fields.")


def _extract_degrees_of_freedom(raw_dof):
    if not isinstance(raw_dof, dict):
        return None
    spec = raw_dof.get("creative_features_spec")
    if not isinstance(spec, dict):
        return None
    normalized = {}
    for feature, cfg in spec.items():
        if isinstance(cfg, dict) and isinstance(cfg.get("enroll_status"), str):
            normalized[str(feature)] = {"enroll_status": cfg["enroll_status"].strip().upper()}
    return {"creative_features_spec": normalized} if normalized else None


def _extract_creative_settings(raw):
    src = raw.get("settings") if isinstance(raw.get("settings"), dict) else raw
    story = raw.get("object_story_spec") if isinstance(raw.get("object_story_spec"), dict) else {}
    link_data = story.get("link_data") if isinstance(story.get("link_data"), dict) else {}
    video_data = story.get("video_data") if isinstance(story.get("video_data"), dict) else {}

    settings = {}
    page_id = src.get("page_id") or story.get("page_id")
    if page_id is not None:
        settings["page_id"] = str(page_id).strip()

    if isinstance(src.get("copy"), dict):
        settings["copy"] = _sanitize_recursive(src["copy"], "creative.copy")
    else:
        copy_obj = {}
        primary = link_data.get("message") or video_data.get("message") or raw.get("body")
        headline = link_data.get("name") or video_data.get("title") or raw.get("title")
        description = link_data.get("description") or video_data.get("link_description")
        cta_obj = link_data.get("call_to_action") or video_data.get("call_to_action") or {}
        cta = cta_obj.get("type") if isinstance(cta_obj, dict) else raw.get("call_to_action_type")
        if primary:
            copy_obj["primary"] = _assert_clean_text(str(primary), "creative.copy.primary")
        if headline:
            copy_obj["headline"] = _assert_clean_text(str(headline), "creative.copy.headline")
        if description:
            copy_obj["description"] = _assert_clean_text(str(description), "creative.copy.description")
        if cta:
            copy_obj["cta"] = str(cta).strip()
        settings["copy"] = copy_obj

    if "enhancements" in src and src["enhancements"] is not None:
        settings["enhancements"] = _assert_clean_text(str(src["enhancements"]), "creative.enhancements")
    if "creative_enhancements_policy" in src and src["creative_enhancements_policy"] is not None:
        settings["creative_enhancements_policy"] = str(src["creative_enhancements_policy"]).strip()
    dof = _extract_degrees_of_freedom(src.get("degrees_of_freedom_spec") or raw.get("degrees_of_freedom_spec"))
    if dof is not None:
        settings["degrees_of_freedom_spec"] = dof

    if src.get("product_set_id") is not None:
        settings["product_set_id"] = str(src["product_set_id"]).strip()

    if isinstance(src.get("media"), list):
        media = []
        for item in src["media"]:
            if isinstance(item, dict):
                media.append({
                    "type": str(item.get("type", "")),
                    "format": str(item.get("format", "")),
                    "asset_id": _assert_clean_text(str(item.get("asset_id", "")), "creative.media.asset_id"),
                })
        settings["media"] = media
    else:
        media = []
        if link_data.get("image_hash"):
            media.append({"type": "image", "format": str(link_data.get("format", "4:5")), "asset_id": str(link_data["image_hash"])})
        if video_data.get("video_id"):
            media.append({"type": "video", "format": str(video_data.get("format", "9:16")), "asset_id": str(video_data["video_id"])})
        if media:
            settings["media"] = media

    return settings


def _normalize_object(kind, raw, default_account_id):
    if not isinstance(raw, dict):
        raise ContractError("Every raw entity must be a JSON object.")
    obj_id = str(raw.get("id", "")).strip()
    if not matches(IDENTIFIER, obj_id):
        raise ContractError("Every raw entity requires a numeric string id.")
    account_id = _strip_act(raw.get("account_id") or default_account_id)
    name = _assert_clean_text(str(raw.get("name", "")).strip(), f"{kind}.name")
    effective_status = raw.get("effective_status")
    if effective_status is not None:
        effective_status = str(effective_status).strip()

    if kind == "campaign":
        src = raw.get("settings") if isinstance(raw.get("settings"), dict) else raw
        raw_cats = src.get("special_ad_categories", raw.get("special_ad_categories", []))
        if isinstance(raw_cats, list):
            special_cats = [str(c).strip() for c in raw_cats if str(c).strip() and str(c).strip().upper() != "NONE"]
        else:
            special_cats = []
        settings = {
            "objective": str(src.get("objective", "")).strip(),
            "special_ad_categories": special_cats,
            "budget": _extract_budget(src if "budget" in src or "daily_budget" in src or "lifetime_budget" in src else raw),
        }
        if src.get("bid_strategy") or raw.get("bid_strategy"):
            settings["bid_strategy"] = str(src.get("bid_strategy") or raw.get("bid_strategy")).strip()
        status = raw.get("configured_status") or raw.get("status")
        parent_id = None
    elif kind == "ad_set":
        src = raw.get("settings") if isinstance(raw.get("settings"), dict) else raw
        targeting, placements = _normalize_placements_and_targeting(
            src.get("targeting", raw.get("targeting")),
            src.get("placements"),
        )
        settings = {
            "start_at": _iso(src.get("start_at") or src.get("start_time") or raw.get("start_time"), "ad_set.start_at"),
            "budget": _extract_budget(src if "budget" in src or "daily_budget" in src or "lifetime_budget" in src else raw),
            "optimization_goal": str(src.get("optimization_goal") or raw.get("optimization_goal") or "").strip(),
            "targeting": targeting,
            "placements": placements,
            "destination": _extract_destination(src if "destination" in src or "destination_type" in src or "promoted_object" in src else raw),
        }
        raw_end = src.get("end_at") or src.get("end_time") or raw.get("end_time")
        if raw_end not in (None, ""):
            settings["end_at"] = _iso(raw_end, "ad_set.end_at")
        for opt_key in ("attribution_model", "bid_strategy"):
            opt_val = src.get(opt_key) or raw.get(opt_key)
            if opt_val is not None:
                settings[opt_key] = str(opt_val).strip()
        status = raw.get("configured_status") or raw.get("status")
        parent_raw = raw.get("parent_id") or raw.get("campaign_id")
        parent_id = str(parent_raw).strip() if parent_raw is not None else None
    elif kind == "creative":
        settings = _extract_creative_settings(raw)
        status = None
        parent_id = None
    elif kind == "ad":
        src = raw.get("settings") if isinstance(raw.get("settings"), dict) else raw
        settings = {}
        creative_ref = raw.get("creative") if isinstance(raw.get("creative"), dict) else {}
        creative_id = (
            src.get("creative_id")
            or creative_ref.get("creative_id")
            or creative_ref.get("id")
            or raw.get("creative_id")
        )
        if creative_id is not None:
            settings["creative_id"] = str(creative_id).strip()
        url_params = src.get("url_parameters")
        if url_params is None:
            url_params = raw.get("url_tags") or raw.get("url_parameters")
        if url_params not in (None, ""):
            settings["url_parameters"] = _assert_clean_text(str(url_params).strip(), "ad.url_parameters")
        status = raw.get("configured_status") or raw.get("status")
        parent_raw = raw.get("parent_id") or raw.get("adset_id") or raw.get("ad_set_id")
        parent_id = str(parent_raw).strip() if parent_raw is not None else None
    else:
        raise ContractError(f"Unsupported entity kind: {kind}")

    row = {
        "id": obj_id,
        "kind": kind,
        "account_id": account_id,
        "parent_id": parent_id,
        "name": name,
        "status": str(status).strip() if status is not None else None,
        "settings": settings,
    }
    if effective_status is not None:
        row["effective_status"] = effective_status
    return row


def _normalize_preview(raw):
    if not isinstance(raw, dict):
        raise ContractError("Every raw preview must be a JSON object.")
    ad_id = str(raw.get("ad_id", "")).strip()
    creative_id = str(raw.get("creative_id", "")).strip()
    group = raw.get("group")
    if not group:
        ad_format = str(raw.get("ad_format", "")).strip().upper()
        group = PREVIEW_FORMAT_MAP.get(ad_format, "other")
    evidence_ref = raw.get("evidence_ref")
    if not evidence_ref:
        preview_url = str(raw.get("preview_url") or raw.get("body") or "")
        if not preview_url:
            raise ContractError("Each preview requires evidence_ref or preview_url.")
        digest_short = hashlib.sha256(preview_url.encode("utf-8")).hexdigest()[:12]
        evidence_ref = f"preview/{ad_id}-{group}-{digest_short}"
    elif not matches(REFERENCE, str(evidence_ref)):
        raise ContractError("Preview evidence_ref must be a sanitized reference without tokens or spaces.")
    return {
        "ad_id": ad_id,
        "creative_id": creative_id,
        "group": str(group),
        "evidence_ref": str(evidence_ref),
    }


def _extract_collection(raw, key):
    val = raw.get(key)
    if val is None:
        return [], False
    if isinstance(val, list):
        return val, False
    if isinstance(val, dict) and isinstance(val.get("data"), list):
        paging = val.get("paging") if isinstance(val.get("paging"), dict) else {}
        has_next = bool(paging.get("next") or val.get("has_next"))
        return val["data"], has_next
    raise ContractError(f"Expected array or Graph API data/paging object for {key}.")


def adapt_snapshot(raw, *, scope="launch_review", plan=None, journal=None, lookup_key=None):
    if not isinstance(raw, dict):
        raise ContractError("Raw MCP payload must be a JSON object.")
    if scope not in ("launch_review", "reconciliation"):
        raise ContractError("Scope must be launch_review or reconciliation.")

    raw_account = raw.get("account")
    if not isinstance(raw_account, dict):
        raise ContractError("Raw MCP payload requires an account object.")
    account = {
        "id": _strip_act(raw_account.get("id") or raw_account.get("account_id")),
        "currency": str(raw_account.get("currency", "")).strip().upper(),
        "timezone": str(raw_account.get("timezone") or raw_account.get("timezone_name") or "").strip(),
    }

    observed_at = _iso(raw.get("observed_at"), "observed_at")

    complete = raw.get("complete", True) is True
    if raw.get("truncated") is True or raw.get("has_next") is True:
        complete = False
    if isinstance(raw.get("paging"), dict) and raw["paging"].get("next"):
        complete = False

    objects = []
    for key, kind in (
        ("campaigns", "campaign"),
        ("adsets", "ad_set"),
        ("ad_sets", "ad_set"),
        ("creatives", "creative"),
        ("ads", "ad"),
    ):
        items, has_next = _extract_collection(raw, key)
        if has_next:
            complete = False
        for item in items:
            objects.append(_normalize_object(kind, item, account["id"]))

    for container_key in ("entities", "objects"):
        items, has_next = _extract_collection(raw, container_key)
        if has_next:
            complete = False
        for item in items:
            if not isinstance(item, dict):
                raise ContractError(f"Every entry in {container_key} must be an object.")
            raw_kind = str(item.get("kind") or item.get("object_type") or "").strip().lower()
            kind = KIND_ALIASES.get(raw_kind)
            if not kind:
                raise ContractError("Every entity in objects/entities requires a supported kind or object_type.")
            objects.append(_normalize_object(kind, item, account["id"]))

    previews_raw, prev_next = _extract_collection(raw, "previews")
    if prev_next:
        complete = False
    previews = [_normalize_preview(item) for item in previews_raw]

    snapshot = {
        "version": SCHEMA_VERSION,
        "account": account,
        "scope": scope,
        "complete": complete,
        "observed_at": observed_at,
        "objects": objects,
        "previews": previews,
    }

    if "budget_cap" in raw and raw["budget_cap"] is not None:
        cap = raw["budget_cap"]
        if not isinstance(cap, dict):
            raise ContractError("budget_cap must be an object with mechanism and amount_minor.")
        snapshot["budget_cap"] = {
            "mechanism": _assert_clean_text(str(cap.get("mechanism", "")).strip(), "budget_cap.mechanism"),
            "amount_minor": _parse_int_minor(cap.get("amount_minor"), "budget_cap.amount_minor"),
        }

    if scope == "reconciliation":
        if isinstance(raw.get("lookup"), dict):
            snapshot["lookup"] = {
                "kind": str(raw["lookup"].get("kind", "")).strip(),
                "account_id": _strip_act(raw["lookup"].get("account_id") or account["id"]),
                "parent_id": str(raw["lookup"]["parent_id"]).strip() if raw["lookup"].get("parent_id") is not None else None,
                "name": _assert_clean_text(str(raw["lookup"].get("name", "")).strip(), "lookup.name"),
            }
        elif plan is not None and lookup_key:
            known_ids = {}
            if isinstance(journal, dict) and isinstance(journal.get("objects"), dict):
                known_ids = {
                    k: rec["id"]
                    for k, rec in journal["objects"].items()
                    if isinstance(rec, dict) and rec.get("state") == "recorded"
                }
            try:
                expected = expected_object(plan, lookup_key, known_ids)
            except KeyError as exc:
                raise ContractError(f"Could not resolve lookup metadata for {lookup_key!r}; supply --journal with recorded parent IDs.") from exc
            snapshot["lookup"] = {
                field: expected[field] for field in ("kind", "account_id", "parent_id", "name")
            }
        else:
            raise ContractError("Reconciliation scope requires lookup in input or both --plan and --lookup-key.")

    validate_snapshot(snapshot)
    return snapshot


def main():
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Raw Meta Ads MCP / Graph API readback JSON.")
    parser.add_argument("--scope", choices=("launch_review", "reconciliation"), default="launch_review")
    parser.add_argument("--output", help="Write normalized v1 snapshot JSON to this path (prints to stdout if omitted).")
    parser.add_argument("--plan", help="Approved plan JSON (used to derive reconciliation lookup metadata).")
    parser.add_argument("--journal", help="Scoped run journal JSON (used to resolve parent_id for reconciliation lookup).")
    parser.add_argument("--lookup-key", help="Local plan key to reconcile when --scope reconciliation.")
    args = parser.parse_args()
    try:
        raw = read_json(args.input)
        plan = read_json(args.plan) if args.plan else None
        journal = read_json(args.journal) if args.journal else None
        snapshot = adapt_snapshot(raw, scope=args.scope, plan=plan, journal=journal, lookup_key=args.lookup_key)
        rendered = emit_json(snapshot)
        if args.output:
            Path(args.output).write_text(rendered + "\n", encoding="utf-8")
            print(emit_json({"version": SCHEMA_VERSION, "schema_version": SCHEMA_VERSION, "status": "written", "output": args.output, "objects": len(snapshot["objects"]), "previews": len(snapshot["previews"])}))
        else:
            print(rendered)
        return 0
    except ContractError as exc:
        print(emit_json({"version": SCHEMA_VERSION, "schema_version": SCHEMA_VERSION, "error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
