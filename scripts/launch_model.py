#!/usr/bin/env python3
"""Shared file contracts for the offline Meta Ads launch workflow."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from _cli import (
    SCHEMA_VERSION,
    configure_stdout,
    emit_json,
    is_public_host,
    parse_iso_datetime,
)

VERSION = SCHEMA_VERSION
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
IDENTIFIER = re.compile(r"[0-9]{1,40}\Z")
CURRENCY = re.compile(r"[A-Z]{3}\Z")
ZONE = re.compile(r"(?:UTC|[A-Za-z_+-]+(?:/[A-Za-z_0-9+-]+)+)\Z")
REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}\Z")
OBJECTIVES = {
    "OUTCOME_AWARENESS", "OUTCOME_TRAFFIC", "OUTCOME_ENGAGEMENT",
    "OUTCOME_LEADS", "OUTCOME_SALES", "OUTCOME_APP_PROMOTION",
}
SPECIAL_AD_CATEGORIES = {
    "FINANCIAL_PRODUCTS_SERVICES",
    "EMPLOYMENT",
    "HOUSING",
    "ISSUES_ELECTIONS_POLITICS",
}
RESTRICTED_TARGETING_CATEGORIES = {
    "FINANCIAL_PRODUCTS_SERVICES",
    "EMPLOYMENT",
    "HOUSING",
}
OPTIMIZATION_GOALS = {
    "OFFSITE_CONVERSIONS",
    "VALUE",
    "CONVERSATIONS",
    "LEAD_GENERATION",
    "QUALITY_LEAD",
    "LINK_CLICKS",
    "LANDING_PAGE_VIEWS",
    "REACH",
    "IMPRESSIONS",
    "AD_RECALL_LIFT",
    "THRUPLAY",
    "TWO_SECOND_CONTINUOUS_VIDEO_VIEWS",
    "POST_ENGAGEMENT",
    "PAGE_LIKES",
    "EVENT_RESPONSES",
    "APP_INSTALLS",
    "APP_INSTALLS_AND_OFFSITE_CONVERSIONS",
    "QUALITY_CALL",
    "MESSAGING_PURCHASE_CONVERSION",
    "MESSAGING_APPOINTMENT_CONVERSION",
    "PROFILE_VISIT",
    "VISIT_INSTAGRAM_PROFILE",
    "REMINDERS_SET",
    "DERIVED_EVENTS",
}
PLACEMENTS = {"feed", "stories", "reels", "other"}
FORMATS = {"4:5", "1:1", "9:16", "16:9", "other"}
DESTINATIONS = {
    "website",
    "instant_form",
    "whatsapp",
    "messenger",
    "instagram_direct",
    "app",
    "phone_call",
    "catalog",
}
CREATIVE_ENHANCEMENT_POLICIES = {"opt_out_all", "selective", "allow_defaults"}
CREATIVE_FEATURE_KEYS = (
    "text_optimizations",
    "image_touchups",
    "image_templates",
    "pac_relaxation",
    "enhance_cta",
    "video_auto_crop",
    "video_filtering",
    "video_highlight",
    "video_uncrop",
    "advantage_plus_creative",
)
KINDS = ("campaign", "ad_set", "creative", "ad")
DRAFT_STATUSES = {"DRAFT", "PAUSED"}
POST_LAUNCH_STATUSES = {
    "ACTIVE",
    "PUBLISHING",
    "PENDING_REVIEW",
    "IN_PROCESS",
    "WITH_ISSUES",
    "DISAPPROVED",
    "DRAFT",
    "PAUSED",
    "CAMPAIGN_PAUSED",
    "ADSET_PAUSED",
    "ARCHIVED",
    "DELETED",
    "ERROR",
}
PENDING_ACTIVATION_STATUSES = {"PUBLISHING", "PENDING_REVIEW", "IN_PROCESS"}
BLOCKED_ACTIVATION_STATUSES = {
    "DISAPPROVED",
    "WITH_ISSUES",
    "ERROR",
    "DRAFT",
    "PAUSED",
    "CAMPAIGN_PAUSED",
    "ADSET_PAUSED",
    "ARCHIVED",
    "DELETED",
}
DRAFT_FORBIDDEN_EFFECTIVE_STATUSES = {
    "ACTIVE",
    "PUBLISHING",
    "ARCHIVED",
    "DELETED",
    "DISAPPROVED",
    "ERROR",
    "WITH_ISSUES",
}


class ContractError(ValueError):
    """Invalid input or an unsafe local state transition."""


class Report:
    def __init__(self):
        self.issues = []

    def add(self, severity, path, message):
        self.issues.append({"severity": severity, "path": path, "message": message})

    def field(self, data, key, path, accept, remedy):
        value = data.get(key)
        item_path = f"{path}.{key}"
        if value is None or value == "":
            self.add("pending", item_path, remedy)
        elif not accept(value):
            self.add("error", item_path, remedy)
        else:
            return value
        return None

    def error(self, path, message):
        self.add("error", path, message)

    def pending(self, path, message):
        self.add("pending", path, message)

    def warning(self, path, message):
        self.add("warning", path, message)

    @property
    def valid(self):
        return not any(issue["severity"] == "error" for issue in self.issues)

    @property
    def ready(self):
        return all(issue["severity"] == "warning" for issue in self.issues)


def tzdata_available():
    try:
        ZoneInfo("America/Sao_Paulo")
        return True
    except (ZoneInfoNotFoundError, KeyError, OSError):
        return False


def read_json(path):
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ContractError("JSON contains a duplicate object key.")
            result[key] = value
        return result

    def reject_constant(_value):
        raise ContractError("JSON numbers must be finite.")

    try:
        with Path(path).open(encoding="utf-8-sig") as stream:
            data = json.load(stream, object_pairs_hook=unique_pairs, parse_constant=reject_constant)
        canonical(data)  # Also catches numeric overflow and invalid Unicode escapes.
        return data
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, ContractError):
            raise
        if isinstance(exc, json.JSONDecodeError):
            raise ContractError(f"Invalid JSON at line {exc.lineno}, column {exc.colno}.") from exc
        raise ContractError("Could not read a valid UTF-8 JSON file.") from exc


def canonical(data):
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
    ).encode("utf-8")


def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        return parse_iso_datetime(value)
    except ValueError:
        return None


def matches(pattern, value):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def text(value):
    return isinstance(value, str) and bool(value.strip())


def positive_int(value):
    return type(value) is int and value > 0


def url_ok(value):
    if not text(value) or any(character.isspace() for character in value):
        return False
    try:
        parts = urlsplit(value)
        return bool(
            parts.scheme in {"http", "https"}
            and parts.hostname
            and parts.netloc
            and parts.username is None
            and parts.password is None
            and (parts.port is None or parts.port > 0)
            and is_public_host(parts.hostname)
        )
    except ValueError:
        return False


def check_version(data, label):
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != VERSION:
        raise ContractError(f"{label} must be an object with version {VERSION}.")


def check_account(data, report, path="account"):
    if not isinstance(data, dict):
        report.error(path, "Enter account metadata as an object.")
        return
    report.field(data, "id", path, lambda v: matches(IDENTIFIER, v),
                 "Enter the selected numeric ad account ID as a string without act_.")
    report.field(data, "currency", path, lambda v: matches(CURRENCY, v),
                 "Enter the account currency as an uppercase three-letter code.")
    zone = report.field(data, "timezone", path, lambda v: matches(ZONE, v),
                        "Enter the connector's IANA account timezone, such as America/Sao_Paulo.")
    if zone and zone != "UTC":
        try:
            ZoneInfo(zone)
        except ZoneInfoNotFoundError:
            if not tzdata_available():
                report.warning(
                    f"{path}.timezone",
                    "Local timezone data is unavailable. Confirm this exact timezone with the account readback.",
                )
            else:
                report.error(f"{path}.timezone", "The timezone is absent from the local IANA database.")


def object_list(plan):
    """Yield (kind, path, entity) in dependency order after shape validation."""
    yield "campaign", "campaign", plan["campaign"]
    for kind, list_key in (("ad_set", "ad_sets"), ("creative", "creatives"), ("ad", "ads")):
        for index, entity in enumerate(plan[list_key]):
            yield kind, f"{list_key}[{index}]", entity


def entity_map(plan):
    return {entity["key"]: (kind, entity) for kind, _path, entity in object_list(plan)}


def selected_groups(settings):
    return settings["placements"]["groups"]


def expected_object(plan, key, known_ids):
    kind, entity = entity_map(plan)[key]
    parent_key = None
    if kind == "ad_set":
        parent_key = plan["campaign"]["key"]
    elif kind == "ad":
        parent_key = entity["ad_set_key"]
    settings = dict(entity["settings"])
    if kind == "ad":
        settings["creative_id"] = known_ids[entity["creative_key"]]
    return {
        "kind": kind,
        "account_id": plan["account"]["id"],
        "parent_id": known_ids[parent_key] if parent_key else None,
        "name": entity["name"],
        "status": entity.get("draft_status"),
        "settings": settings,
    }


def validate_snapshot(snapshot):
    check_version(snapshot, "Snapshot")
    report = Report()
    check_account(snapshot.get("account"), report)
    if not report.ready:
        raise ContractError("Snapshot requires valid account ID, currency and timezone.")
    if not parse_time(snapshot.get("observed_at")):
        raise ContractError("Snapshot requires observed_at as an ISO timestamp with UTC offset.")
    if parse_time(snapshot["observed_at"]) > parse_time(utc_now()):
        raise ContractError("Snapshot observed_at is in the future. Check the source clock and read again.")
    if not isinstance(snapshot.get("objects"), list):
        raise ContractError("Snapshot requires an objects array.")
    ids = set()
    for row in snapshot["objects"]:
        if not isinstance(row, dict) or row.get("kind") not in KINDS:
            raise ContractError("Every snapshot object requires a supported kind.")
        if not matches(IDENTIFIER, row.get("id")) or row["id"] in ids:
            raise ContractError("Snapshot object IDs must be unique numeric strings.")
        ids.add(row["id"])
        if not matches(IDENTIFIER, row.get("account_id")) or not text(row.get("name")):
            raise ContractError("Every snapshot object requires account_id and name.")
        if "parent_id" not in row or (row["parent_id"] is not None and
                                       not matches(IDENTIFIER, row["parent_id"])):
            raise ContractError("Every snapshot object requires a parent_id string or null.")
        if "status" not in row or (row["status"] is not None and not text(row["status"])):
            raise ContractError("Every snapshot object requires configured status or null for a creative.")
        if (row["kind"] == "creative") != (row["status"] is None):
            raise ContractError("Snapshot creatives use null status; campaign, ad sets and ads report configured status.")
        if row.get("effective_status") is not None and not text(row["effective_status"]):
            raise ContractError("Snapshot effective_status must be text or null.")
        if not isinstance(row.get("settings"), dict):
            raise ContractError("Every snapshot object requires normalized settings.")
    if not isinstance(snapshot.get("previews"), list):
        raise ContractError("Snapshot requires a previews array.")
    preview_keys = set()
    for preview in snapshot["previews"]:
        if not isinstance(preview, dict) or not all(matches(IDENTIFIER, preview.get(field))
                                                    for field in ("ad_id", "creative_id")):
            raise ContractError("Every preview requires ad_id and creative_id as numeric strings.")
        if (preview.get("group") not in ("feed", "stories", "reels", "other")
                or not matches(REFERENCE, preview.get("evidence_ref"))):
            raise ContractError("Every preview requires a supported group and a sanitized evidence_ref.")
        if set(preview) != {"ad_id", "creative_id", "group", "evidence_ref"}:
            raise ContractError("Save only ad_id, creative_id, group and evidence_ref for each preview.")
        key = (preview["ad_id"], preview["group"])
        if key in preview_keys:
            raise ContractError("Snapshot previews must be unique by ad ID and placement group.")
        preview_keys.add(key)


__all__ = [
    "BLOCKED_ACTIVATION_STATUSES",
    "CREATIVE_ENHANCEMENT_POLICIES",
    "CREATIVE_FEATURE_KEYS",
    "CURRENCY",
    "ContractError",
    "DESTINATIONS",
    "DRAFT_FORBIDDEN_EFFECTIVE_STATUSES",
    "DRAFT_STATUSES",
    "FORMATS",
    "IDENTIFIER",
    "KEY",
    "KINDS",
    "OBJECTIVES",
    "OPTIMIZATION_GOALS",
    "PENDING_ACTIVATION_STATUSES",
    "PLACEMENTS",
    "POST_LAUNCH_STATUSES",
    "REFERENCE",
    "RESTRICTED_TARGETING_CATEGORIES",
    "Report",
    "SCHEMA_VERSION",
    "SPECIAL_AD_CATEGORIES",
    "VERSION",
    "ZONE",
    "canonical",
    "check_account",
    "check_version",
    "configure_stdout",
    "digest",
    "emit_json",
    "entity_map",
    "expected_object",
    "is_public_host",
    "matches",
    "object_list",
    "parse_time",
    "positive_int",
    "read_json",
    "selected_groups",
    "text",
    "tzdata_available",
    "url_ok",
    "utc_now",
    "validate_snapshot",
]
