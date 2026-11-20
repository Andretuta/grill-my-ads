#!/usr/bin/env python3
"""Report local readiness, script inventory, and sanitized Meta Ads connector evidence without network access."""

import argparse
import ast
import re
import shutil
import sys
from pathlib import Path

from launch_model import (
    REFERENCE,
    SCHEMA_VERSION,
    ContractError,
    Report,
    check_account,
    check_version,
    configure_stdout,
    emit_json,
    matches,
    parse_time,
    read_json,
    tzdata_available,
    utc_now,
)

TOOL = re.compile(r"(?:mcp__[A-Za-z0-9_.-]+__)?(ads_[a-z0-9_]+)\Z")
READ = {"ads_get_ad_accounts", "ads_get_ad_entities"}
CREATE = READ | {"ads_create_campaign", "ads_create_ad_set", "ads_create_creative", "ads_create_ad"}
PREVIEW = READ | {"ads_get_ad_preview"}
ACTIVATE = PREVIEW | {"ads_activate_entity"}
SIGNALS = READ | {"ads_get_datasets", "ads_get_dataset_quality"}
EXPERIMENTS = READ | {"ads_experiment_check_eligibility", "ads_experiment_list_tests"}
CATALOG = READ | {"ads_catalog_list_catalogs", "ads_catalog_get_diagnostics"}
RULE_ACTIONS = {"create_draft", "activate", "increase_budget"}
PERMISSIONS = {"granted", "denied", "unverified"}

BUSINESS_SUITE_RULES_PATH = "Meta Business Suite -> Settings -> Integrations -> Ads MCP server"
AUTH_GUIDANCE = (
    "Official Meta Ads MCP (https://mcp.facebook.com/ads) rejects Admin-role System User tokens; "
    "authenticate with an Employee-role System User token plus ads_mcp_management (and pillar scopes "
    "such as catalog_management, business_management, pages_show_list, instagram_basic) or OAuth "
    "(Facebook Login for Business)."
)


def fields(data, allowed, label):
    if not isinstance(data, dict) or set(data) - allowed:
        raise ContractError(f"{label} contains fields outside the sanitized capability contract.")


def validate_capabilities(data):
    check_version(data, "Capabilities")
    fields(data, {"version", "connector", "account", "permissions", "tools", "native_rules", "observed_at"}, "Capabilities")
    if data.get("connector") not in ("visible", "unavailable", "unverified"):
        raise ContractError("Connector must be visible, unavailable or unverified.")
    if not parse_time(data.get("observed_at")) or parse_time(data["observed_at"]) > parse_time(utc_now()):
        raise ContractError("Enter a valid observed_at timestamp when inspecting the client.")
    account = data.get("account")
    if account is not None:
        fields(account, {"id", "currency", "timezone"}, "Account")
        report = Report()
        check_account(account, report)
        if not report.ready:
            raise ContractError("Provide complete valid account metadata, or null if a selection has not been verified.")
    permissions = data.get("permissions", {})
    fields(permissions, {"read", "manage"}, "Permissions")
    if any(not isinstance(value, str) or value not in PERMISSIONS for value in permissions.values()):
        raise ContractError("Permissions must be granted, denied or unverified.")
    visible_tools = data.get("tools", [])
    if not isinstance(visible_tools, list) or not all(matches(TOOL, tool) for tool in visible_tools):
        raise ContractError("Tools must contain observed Meta Ads tool identifiers only.")
    tools = {TOOL.fullmatch(tool).group(1) for tool in visible_tools}
    if data["connector"] != "visible" and (account or tools or "granted" in permissions.values()):
        raise ContractError("Connector status conflicts with the supplied account, tools or granted permissions.")

    native = data.get("native_rules", {"state": "unverified"})
    fields(native, {"state", "evidence_ref", "rules"}, "Native rules")
    state = native.get("state")
    rules = native.get("rules", [])
    if state not in ("active", "no_active_rules", "unverified"):
        raise ContractError("Use active, no_active_rules or unverified for native rules.")
    if not isinstance(rules, list):
        raise ContractError("Use an array for observed native rules.")
    if state in ("active", "no_active_rules") and (not account or not matches(REFERENCE, native.get("evidence_ref"))):
        raise ContractError("Record the selected account and a sanitized evidence reference for a confirmed native-rule observation.")
    if (state == "active") != bool(rules):
        raise ContractError("Only active native-rule evidence includes rules, and it requires at least one rule.")
    if "evidence_ref" in native and not matches(REFERENCE, native["evidence_ref"]):
        raise ContractError("Use a sanitized reference for the native-rule evidence.")
    for rule in rules:
        fields(rule, {"action", "effect", "scope_ref"}, "Native rule")
        if not isinstance(rule.get("action"), str) or rule["action"] not in RULE_ACTIONS:
            raise ContractError("Use create_draft, activate or increase_budget for the observed rule action.")
        if rule.get("effect") not in ("deny", "review") or not matches(REFERENCE, rule.get("scope_ref")):
            raise ContractError("Record deny or review with a sanitized scope_ref.")
    return tools, permissions, native


def _native_rules_guidance(state):
    if state == "no_active_rules":
        return (
            f"No active native agent rules were observed for this account. "
            f"Configure spend and activation guardrails in {BUSINESS_SUITE_RULES_PATH}."
        )
    if state == "unverified":
        return (
            f"Native agent rules have not been verified yet. "
            f"Inspect or configure agent rules in {BUSINESS_SUITE_RULES_PATH}."
        )
    return "Active native agent rules were observed. Confirm each rule's scope against the intended assets and honor it."


def diagnose(data=None):
    tools = set()
    permissions = {}
    native = {"state": "unverified"}
    connector, account, observed_at = "unverified", None, None
    if data is not None:
        tools, permissions, native = validate_capabilities(data)
        connector, account, observed_at = data["connector"], data.get("account"), data["observed_at"]
    python_supported = sys.version_info >= (3, 9)
    modes = {}

    def local_mode(key, next_step):
        modes[key] = {
            "status": "available" if python_supported else "blocked",
            "next": next_step if python_supported else "Use Python 3.9 or later.",
        }

    def connected_mode(key, required_tools, manage=False, rule_action=None):
        missing = sorted(required_tools - tools)
        relevant = [rule for rule in native.get("rules", []) if rule["action"] == rule_action]
        if not python_supported:
            status, step = "blocked", "Use Python 3.9 or later for the offline review commands."
        elif connector != "visible":
            status, step = "blocked", "Connect or inspect the Meta Ads client. Use the offline plan or compatible exports."
        elif not account:
            status, step = "blocked", "Select and verify the intended ad account, currency and timezone."
        elif permissions.get("read") != "granted":
            status, step = "blocked", "Confirm read access in the selected account, or use a compatible export."
        elif manage and permissions.get("manage") != "granted":
            status, step = "blocked", "Confirm management permission for this account. Use audit or offline planning with read access."
        elif missing:
            status, step = "blocked", "Find the missing tool schemas in the connected client, or keep this step manual."
        elif relevant:
            status, step = "verify_scope", "Confirm the native rule scope against the intended assets. Honor the rule wherever it applies."
        else:
            status, step = "available", "Check live schemas, account restrictions and any required confirmation before the operation."
        modes[key] = {"status": status, "missing_tools": missing, "next": step}

    local_mode("plan", "Build and validate a local plan. Account and measurement evidence may be recorded as pending.")
    local_mode("roi", "Use compatible local files and record their reporting context.")
    local_mode("audit_from_export", "Use a compatible export and report gaps in its evidence.")
    connected_mode("audit_live", READ)
    connected_mode("signals_audit", SIGNALS)
    connected_mode("experiments_live", EXPERIMENTS)
    connected_mode("catalog_live", CATALOG)
    connected_mode("create_draft", CREATE, manage=True, rule_action="create_draft")
    connected_mode("preview", PREVIEW)
    connected_mode("activate", ACTIVATE, manage=True, rule_action="activate")

    native_state = native["state"]
    governance = {
        "authentication_note": AUTH_GUIDANCE,
        "native_rules_guidance": _native_rules_guidance(native_state),
    }
    if native_state in ("no_active_rules", "unverified"):
        governance["business_suite_path"] = BUSINESS_SUITE_RULES_PATH

    native_summary = {
        "state": native_state,
        "affected_actions": sorted({rule["action"] for rule in native.get("rules", [])}),
    }
    if native_state in ("no_active_rules", "unverified"):
        native_summary["business_suite_path"] = BUSINESS_SUITE_RULES_PATH

    return {
        "version": SCHEMA_VERSION,
        "schema_version": SCHEMA_VERSION,
        "environment": {
            "python": ".".join(map(str, sys.version_info[:3])),
            "supported": python_supported,
            "ffprobe_available": shutil.which("ffprobe") is not None,
            "ffmpeg_available": shutil.which("ffmpeg") is not None,
            "node_available": shutil.which("node") is not None,
            "npx_available": shutil.which("npx") is not None,
            "tzdata_available": tzdata_available(),
        },
        "connector": connector,
        "observed_at": observed_at,
        "account": account,
        "permissions": {name: permissions.get(name, "unverified") for name in ("read", "manage")},
        "native_rules": native_summary,
        "governance": governance,
        "modes": modes,
    }


def _script_summary(path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        doc = ast.get_docstring(tree) or ""
        first_line = next((line.strip() for line in doc.splitlines() if line.strip()), "")
    except (OSError, SyntaxError, UnicodeError):
        first_line = ""
    return first_line


def list_tools():
    scripts_dir = Path(__file__).resolve().parent
    inventory = []
    for path in sorted(scripts_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        inventory.append({
            "name": path.stem,
            "file": f"scripts/{path.name}",
            "description": _script_summary(path),
        })
    return {
        "version": SCHEMA_VERSION,
        "schema_version": SCHEMA_VERSION,
        "count": len(inventory),
        "tools": inventory,
    }


def main():
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capabilities", help="Sanitized version 1 account and tool observations from this client.")
    parser.add_argument("--list-tools", action="store_true", help="Print a structured inventory of all CLI scripts in scripts/.")
    args = parser.parse_args()
    try:
        if args.list_tools:
            result = list_tools()
        else:
            result = diagnose(read_json(args.capabilities)) if args.capabilities else diagnose()
        code = 0
    except ContractError as exc:
        result, code = {"version": SCHEMA_VERSION, "schema_version": SCHEMA_VERSION, "error": str(exc)}, 2
    print(emit_json(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
