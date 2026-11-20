#!/usr/bin/env python3
"""Compare a normalized account readback with an approved local launch plan."""

import argparse

from launch_model import (
    BLOCKED_ACTIVATION_STATUSES,
    DRAFT_FORBIDDEN_EFFECTIVE_STATUSES,
    PENDING_ACTIVATION_STATUSES,
    SCHEMA_VERSION,
    ContractError,
    check_version,
    configure_stdout,
    digest,
    emit_json,
    entity_map,
    expected_object,
    parse_time,
    read_json,
    selected_groups,
    validate_snapshot,
)
from preflight import require_live_plan


def activation_targets(plan, journal):
    entities = entity_map(plan)
    return {
        key: journal["objects"][key]["id"]
        for key, (kind, _entity) in entities.items()
        if kind != "creative" and journal["objects"].get(key, {}).get("state") == "recorded"
    }


def compare(plan, snapshot, journal, active=False):
    plan_digest = require_live_plan(plan)
    validate_snapshot(snapshot)
    check_version(journal, "Journal")
    if not isinstance(journal.get("objects"), dict):
        raise ContractError("Journal requires recorded object information.")
    if snapshot.get("scope") != "launch_review" or snapshot.get("complete") is not True:
        raise ContractError("Use a complete launch_review snapshot with all object IDs and children in scope.")

    findings = []
    pending_activation = False
    blocked_activation = False

    def issue(path, message, object_id=None, *, category="blocked"):
        nonlocal pending_activation, blocked_activation
        item = {"path": path, "message": message}
        if object_id is not None:
            item["id"] = object_id
        findings.append(item)
        if active:
            if category == "pending":
                pending_activation = True
            else:
                blocked_activation = True

    if journal.get("plan_digest") != plan_digest or journal.get("plan_approval", {}).get("plan_digest") != plan_digest:
        issue("plan_digest", "The journal must contain approval for this exact plan.")
    if journal.get("account") != plan["account"] or snapshot["account"] != plan["account"]:
        issue("account", "Read back the exact approved account, currency and timezone.")

    policy = plan["budget"]
    expected_cap = policy.get("cap")
    cap = {key: expected_cap.get(key) for key in ("mechanism", "amount_minor")} if expected_cap else None
    if snapshot.get("budget_cap") != cap:
        issue("budget_cap", "Read back the verified launch cap and resolve any deviation from the approved mechanism or amount.")

    entities = entity_map(plan)
    if set(journal["objects"]) - set(entities):
        issue("journal.objects", "The journal contains operations outside the approved plan.")
    known_ids = {}
    for key, (_kind, _entity) in entities.items():
        record = journal["objects"].get(key, {})
        if record.get("state") == "recorded":
            known_ids[key] = record["id"]
        else:
            issue(key, "Resolve and record this object's ID before launch.")
    if len(set(known_ids.values())) != len(known_ids):
        issue("journal.objects", "Each approved local object must map to a distinct external ID.")

    rows = {row["id"]: row for row in snapshot["objects"]}
    for row_id in sorted(set(rows) - set(known_ids.values())):
        issue("objects", "An object is outside the registered launch IDs. Inspect the account hierarchy.", row_id)
    for key, object_id in known_ids.items():
        row = rows.get(object_id)
        if row is None:
            issue(key, "The registered object is absent from the readback.", object_id)
            continue
        try:
            expected = expected_object(plan, key, known_ids)
        except KeyError:
            issue(key, "A required parent or creative ID remains unresolved.", object_id)
            continue
        if active and expected["kind"] != "creative":
            expected["status"] = "ACTIVE"
        for field, expected_value in expected.items():
            if field == "settings":
                compare_settings(expected_value, row[field], f"{key}.settings", object_id, issue)
            elif row[field] != expected_value:
                issue(f"{key}.{field}", f"Expected {expected_value!r}. Resolve the observed mismatch.", object_id)

        effective = row.get("effective_status")
        if not active:
            if effective in DRAFT_FORBIDDEN_EFFECTIVE_STATUSES:
                issue(
                    f"{key}.effective_status",
                    f"Observed effective_status {effective!r} needs resolution before draft approval.",
                    object_id,
                )
        else:
            if expected["kind"] != "creative":
                if effective in PENDING_ACTIVATION_STATUSES:
                    issue(
                        f"{key}.effective_status",
                        f"Object is still {effective}; wait for publishing/review to finish and read the account again.",
                        object_id,
                        category="pending",
                    )
                elif effective != "ACTIVE":
                    issue(
                        f"{key}.effective_status",
                        f"Expected effective_status 'ACTIVE', observed {effective!r}. Resolve the delivery block before confirming activation.",
                        object_id,
                        category="blocked",
                    )
            elif effective in BLOCKED_ACTIVATION_STATUSES:
                issue(
                    f"{key}.effective_status",
                    f"Creative effective_status is {effective!r}. Resolve the creative issue before confirming activation.",
                    object_id,
                    category="blocked",
                )

    if not active:
        previews = {(row["ad_id"], row["group"]): row for row in snapshot["previews"]}
        required = set()
        for key, (kind, ad) in entities.items():
            if kind != "ad" or key not in known_ids:
                continue
            creative_id = known_ids.get(ad["creative_key"])
            ad_set = entities[ad["ad_set_key"]][1]
            for group in selected_groups(ad_set["settings"]):
                preview_key = (known_ids[key], group)
                required.add(preview_key)
                if previews.get(preview_key, {}).get("creative_id") != creative_id or creative_id is None:
                    issue(
                        f"{key}.preview.{group}",
                        "Record a preview for this ad, current creative ID and placement group.",
                        known_ids[key],
                    )
        for ad_id, group in sorted(set(previews) - required):
            issue(f"previews.{group}", "Remove preview evidence outside the exact review scope.", ad_id)

    targets = activation_targets(plan, journal)
    result = {
        "version": SCHEMA_VERSION,
        "schema_version": SCHEMA_VERSION,
        "matches": not findings,
        "stage": "active" if active else "draft",
        "plan_digest": plan_digest,
        "observed_at": snapshot["observed_at"],
        "activation_ids": targets,
        "issues": findings,
        "objects": [
            {
                "key": key,
                "id": object_id,
                "kind": rows[object_id]["kind"],
                "status": rows[object_id]["status"],
                "effective_status": rows[object_id].get("effective_status"),
            }
            for key, object_id in known_ids.items()
            if object_id in rows
        ],
    }
    if active:
        if not findings:
            result["activation_state"] = "active"
        elif blocked_activation:
            result["activation_state"] = "blocked_or_failed"
        elif pending_activation:
            result["activation_state"] = "pending_activation"
        else:
            result["activation_state"] = "blocked_or_failed"
    if not findings and not active:
        # Timestamps are excluded so a newly observed identical readback can be authorized.
        material = {
            "plan_digest": plan_digest,
            "account": snapshot["account"],
            "budget_cap": snapshot.get("budget_cap"),
            "objects": [
                dict(
                    row_id=object_id,
                    effective_status=rows[object_id].get("effective_status"),
                    **expected_object(plan, key, known_ids),
                )
                for key, object_id in sorted(known_ids.items())
            ],
            "previews": sorted(snapshot["previews"], key=lambda item: (item["ad_id"], item["group"])),
        }
        result["review_digest"] = digest(material)
    return result


def compare_settings(expected, observed, path, object_id, issue):
    if isinstance(expected, dict) and isinstance(observed, dict):
        for key in sorted(set(expected) | set(observed)):
            child = f"{path}.{key}"
            if key not in observed:
                issue(child, "Read back the expected field from the account.", object_id)
            elif key not in expected:
                issue(child, "This field is outside the plan. Review the observed setting.", object_id)
            else:
                compare_settings(expected[key], observed[key], child, object_id, issue)
    elif digest(expected) != digest(observed):
        issue(path, "Observed value differs from the approved setting. Compare the two JSON files and review the change.", object_id)


def approval_matches(result, journal):
    approval = journal.get("activation_approval")
    return bool(
        approval
        and result["matches"]
        and approval["review_digest"] == result.get("review_digest")
        and approval["plan_digest"] == result["plan_digest"]
        and approval["ids"] == result["activation_ids"]
        and parse_time(result["observed_at"]) >= parse_time(approval["confirmed_at"])
        and not journal.get("activation")
    )


def active_matches(result, journal):
    activation = journal.get("activation")
    return bool(
        activation
        and result["matches"]
        and result.get("activation_state") == "active"
        and activation["ids"] == result["activation_ids"]
        and parse_time(result["observed_at"]) >= parse_time(activation["started_at"])
    )


def main():
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("snapshot")
    parser.add_argument("journal")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-approval", action="store_true", help="Require a usable approval for this draft and preview set.")
    mode.add_argument("--verify-active", action="store_true", help="Verify configured and effective ACTIVE status for all authorized IDs after activation.")
    args = parser.parse_args()
    try:
        plan = read_json(args.plan)
        snapshot = read_json(args.snapshot)
        journal = read_json(args.journal)
        result = compare(plan, snapshot, journal, active=args.verify_active)
        ok = result["matches"]
        if args.verify_approval:
            result["activation_approval_matches"] = approval_matches(result, journal)
            ok = ok and result["activation_approval_matches"]
        if args.verify_active:
            result["activation_confirmed"] = active_matches(result, journal)
            ok = ok and result["activation_confirmed"]
        code = 0 if ok else 1
    except (ContractError, KeyError, TypeError, AttributeError) as exc:
        result = {
            "version": SCHEMA_VERSION,
            "schema_version": SCHEMA_VERSION,
            "error": str(exc) if isinstance(exc, ContractError) else "Malformed journal, plan or snapshot structure.",
        }
        code = 2
    print(emit_json(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
