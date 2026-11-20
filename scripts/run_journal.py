#!/usr/bin/env python3
"""Keep an atomic, offline per-ID journal for draft creation, activation, and safe live-edit rollback."""

import argparse
import copy
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from draft_diff import active_matches, approval_matches, compare
from launch_model import (
    DRAFT_FORBIDDEN_EFFECTIVE_STATUSES,
    IDENTIFIER,
    POST_LAUNCH_STATUSES,
    REFERENCE,
    SCHEMA_VERSION,
    ContractError,
    check_version,
    configure_stdout,
    digest,
    emit_json,
    entity_map,
    expected_object,
    matches,
    object_list,
    parse_time,
    read_json,
    utc_now,
    validate_snapshot,
)
from preflight import require_live_plan


@contextmanager
def exclusive_journal(path):
    lock_path = path.with_name(path.name + ".lock")
    with lock_path.open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ContractError("Another process holds this journal's lock. Read the saved state and retry the local command.") from exc
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def atomic_write(path, journal):
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False,
        ) as stream:
            temp_path = Path(stream.name)
            json.dump(journal, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
        if os.name != "nt":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def event(journal, action, **details):
    timestamp = utc_now()
    journal["events"].append({"at": timestamp, "action": action, **details})
    return timestamp


def safe_ref(value):
    if not matches(REFERENCE, value):
        raise ContractError("Use a short sanitized reference without spaces, tokens or personal data.")
    return value


def safe_id(value):
    if not matches(IDENTIFIER, value):
        raise ContractError("Object ID must be a numeric string.")
    return value


def require_journal(journal, plan):
    check_version(journal, "Journal")
    plan_digest = require_live_plan(plan)
    if journal.get("plan_digest") != plan_digest or journal.get("account") != plan["account"]:
        raise ContractError("Journal plan or account has changed. Resolve the drift and obtain a new exact review.")
    if not isinstance(journal.get("objects"), dict) or not isinstance(journal.get("events"), list):
        raise ContractError("Malformed objects or events in journal.")
    return plan_digest


def initialize(plan):
    return {
        "version": SCHEMA_VERSION,
        "plan_digest": require_live_plan(plan),
        "account": plan["account"],
        "objects": {},
        "events": [],
    }


def approve_plan(journal, plan, reference):
    plan_digest = require_journal(journal, plan)
    reference = safe_ref(reference)
    if journal.get("plan_approval"):
        raise ContractError("This exact plan is already approved in the journal.")
    timestamp = event(journal, "plan_approved", evidence_ref=reference, plan_digest=plan_digest)
    journal["plan_approval"] = {"plan_digest": plan_digest, "evidence_ref": reference, "confirmed_at": timestamp}
    for kind, _path, entity in object_list(plan):
        if kind == "creative" and entity.get("existing_id"):
            record_id(journal, entity["key"], entity["existing_id"], "existing_asset", reference)


def approved(journal, plan):
    plan_digest = require_journal(journal, plan)
    approval = journal.get("plan_approval")
    if not approval or approval.get("plan_digest") != plan_digest:
        raise ContractError("Record explicit confirmation of this exact plan with approve-plan first.")
    return approval


def create_context(journal, plan, key):
    approval = approved(journal, plan)
    entities = entity_map(plan)
    if key not in entities:
        raise ContractError("Use an object key from the approved plan.")
    if journal.get("activation") or journal.get("activation_approval"):
        raise ContractError("Creation is frozen after activation review. Resolve the activation state before further changes.")
    records = journal["objects"]
    known_ids = {name: record["id"] for name, record in records.items() if record["state"] == "recorded"}
    try:
        expected = expected_object(plan, key, known_ids)
    except KeyError as exc:
        raise ContractError("Record the parent campaign/ad set and creative IDs before this create.") from exc
    return records.get(key, {}), expected, approval


IDENTITY = ("kind", "account_id", "parent_id", "name")


def validate_reconciliation(plan, snapshot, after, expected):
    validate_snapshot(snapshot)
    if snapshot["account"] != plan["account"]:
        raise ContractError("Reconciliation must read the exact approved account, currency and timezone.")
    if snapshot.get("scope") != "reconciliation" or snapshot.get("complete") is not True:
        raise ContractError("Reconciliation requires a complete lookup of the intended kind, account, parent and exact name.")
    if snapshot.get("lookup") != {field: expected[field] for field in IDENTITY}:
        raise ContractError("Reconciliation lookup differs from the approved kind, account, parent or exact name.")
    observed, earliest = parse_time(snapshot["observed_at"]), parse_time(after)
    if earliest is None or observed < earliest:
        raise ContractError("Read the account again after the recorded operation.")


def search_rows(snapshot, expected, candidate_id=None):
    if candidate_id:
        return [row for row in snapshot["objects"] if row["id"] == candidate_id]
    return [row for row in snapshot["objects"] if all(row[field] == expected[field] for field in IDENTITY)]


def begin_create(journal, plan, key, snapshot):
    record, expected, approval = create_context(journal, plan, key)
    if record and record["state"] != "retry_cleared":
        raise ContractError("This object already has an ID or an open create. Reconcile it before attempting anything again.")
    if any(item["state"] in ("creating", "uncertain") for item in journal["objects"].values()):
        raise ContractError("Reconcile the open create before beginning a different create.")
    validate_reconciliation(plan, snapshot, record.get("cleared_at", approval["confirmed_at"]), expected)
    if search_rows(snapshot, expected):
        raise ContractError("An object already uses this exact account, parent and name. Verify its identity before proceeding.")
    timestamp = event(journal, "create_started", key=key, baseline_observed_at=snapshot["observed_at"])
    journal["objects"][key] = {"state": "creating", "started_at": timestamp}


def record_id(journal, key, object_id, source, reference):
    object_id = safe_id(object_id)
    if any(name != key and record.get("id") == object_id for name, record in journal["objects"].items()):
        raise ContractError("This external ID already belongs to a different plan object.")
    timestamp = event(journal, "object_id_recorded", key=key, id=object_id,
                      source=source, evidence_ref=reference)
    journal["objects"][key] = {
        "state": "recorded", "id": object_id, "source": source, "recorded_at": timestamp,
    }


def record_created(journal, plan, key, object_id, reference):
    record, _expected, _approval = create_context(journal, plan, key)
    if record.get("state") != "creating":
        raise ContractError("Record a direct successful response against an open create. Reconcile uncertain responses with readback.")
    record_id(journal, key, object_id, "create_response", safe_ref(reference))


def mark_uncertain(journal, plan, key, reference, candidate_id):
    record, _expected, _approval = create_context(journal, plan, key)
    if record.get("state") not in ("creating", "uncertain"):
        raise ContractError("No open create is available to mark uncertain.")
    if candidate_id:
        safe_id(candidate_id)
        if record.get("candidate_id") and record["candidate_id"] != candidate_id:
            raise ContractError("The new candidate ID differs from the previously observed ID. Check the account before changing the journal.")
    if candidate_id is None:
        candidate_id = record.get("candidate_id")
    event(journal, "create_uncertain", key=key, evidence_ref=safe_ref(reference), candidate_id=candidate_id)
    record.update(state="uncertain", candidate_id=candidate_id)


def reconcile(journal, plan, key, snapshot, retry_reference=None):
    record, expected, _approval = create_context(journal, plan, key)
    if record.get("state") not in ("creating", "uncertain"):
        raise ContractError("Open a create or locate an interrupted operation before reconciling.")
    validate_reconciliation(plan, snapshot, record["started_at"], expected)
    named = search_rows(snapshot, expected)
    candidate_id = record.get("candidate_id")
    candidates = search_rows(snapshot, expected, candidate_id)
    matched = None
    if len(candidates) == 1:
        row = candidates[0]
        if all(row[field] == value for field, value in expected.items() if field != "settings") and (
            row.get("effective_status") not in DRAFT_FORBIDDEN_EFFECTIVE_STATUSES
        ):
            if digest(row["settings"]) == digest(expected["settings"]):
                matched = row
    if matched and not retry_reference:
        record_id(journal, key, matched["id"], "reconciled_readback", snapshot["observed_at"])
        return {"status": "recovered", "key": key, "id": matched["id"]}, 0
    if retry_reference:
        if candidates or named or candidate_id:
            raise ContractError("An object or candidate ID may already exist. Resolve it before clearing the create.")
        timestamp = event(journal, "create_retry_cleared", key=key, evidence_ref=safe_ref(retry_reference),
                          observed_at=snapshot["observed_at"])
        record.update(state="retry_cleared", cleared_at=timestamp)
        return {"status": "retry_cleared", "key": key}, 0
    record["state"] = "uncertain"
    event(journal, "create_unresolved", key=key, observed_at=snapshot["observed_at"],
          candidate_ids=[row["id"] for row in candidates])
    message = (
        "Check multiple candidates or the candidate's material settings before continuing."
        if candidates
        else "No object is verified yet. Read again, or explicitly clear the attempt after confirming it cannot still complete."
    )
    return {"status": "unresolved", "key": key, "message": message}, 1


def approve_activation(journal, plan, snapshot, reference):
    approval = approved(journal, plan)
    if journal.get("activation"):
        raise ContractError("Activation already began. Read back each recorded ID and resolve the outcome.")
    reference = safe_ref(reference)
    result = compare(plan, snapshot, journal)
    if not result["matches"]:
        raise ContractError("Run draft_diff.py and review all discrepancies before obtaining activation authorization.")
    if parse_time(snapshot["observed_at"]) < parse_time(approval["confirmed_at"]):
        raise ContractError("Read back every object and preview after the plan approval.")
    if any(parse_time(snapshot["observed_at"]) < parse_time(record["recorded_at"])
           for record in journal["objects"].values()):
        raise ContractError("Read all launch objects again after recording every ID.")
    timestamp = event(journal, "activation_approved", evidence_ref=reference,
                      ids=result["activation_ids"], review_digest=result["review_digest"])
    journal["activation_approval"] = {
        "evidence_ref": reference, "ids": result["activation_ids"], "review_digest": result["review_digest"],
        "plan_digest": result["plan_digest"], "review_observed_at": result["observed_at"], "confirmed_at": timestamp,
    }


def invalidate_activation(journal, plan, reference):
    approved(journal, plan)
    if not journal.get("activation_approval") or journal.get("activation"):
        raise ContractError("There is no unused activation approval to invalidate.")
    journal.pop("activation_approval")
    event(journal, "activation_approval_invalidated", evidence_ref=safe_ref(reference))


def begin_activation(journal, plan, snapshot):
    approved(journal, plan)
    if journal.get("activation"):
        raise ContractError("Activation already began. Read each ID and verify the result before another action.")
    if not journal.get("activation_approval"):
        raise ContractError("Record explicit activation approval for this reviewed set first.")
    try:
        result = compare(plan, snapshot, journal)
    except ContractError as exc:
        invalidate_activation(journal, plan, "pre-activation-review-failed")
        return {"status": "blocked", "message": str(exc)}, 1
    if not approval_matches(result, journal):
        invalidate_activation(journal, plan, "pre-activation-review-failed")
        return {
            "status": "blocked",
            "message": "Approval was invalidated. Read back the account, review the diff and obtain fresh authorization.",
            "issues": result["issues"],
        }, 1
    timestamp = event(journal, "activation_started", ids=result["activation_ids"],
                      observed_at=result["observed_at"], review_digest=result["review_digest"])
    journal["activation"] = {"started_at": timestamp, "ids": result["activation_ids"], "responses": {}}
    return {"status": "activation_started", "ids": result["activation_ids"]}, 0


def record_activation(journal, plan, object_id, status, reference):
    approved(journal, plan)
    object_id = safe_id(object_id)
    activation = journal.get("activation")
    if not activation or object_id not in activation["ids"].values():
        raise ContractError("Use an ID in the exact activation attempt.")
    if activation.get("confirmed_at"):
        raise ContractError("Final activation readback is already recorded.")
    timestamp = event(journal, "activation_response", id=object_id, status=status, evidence_ref=safe_ref(reference))
    activation["responses"][object_id] = {"status": status, "at": timestamp}


def confirm_active(journal, plan, snapshot):
    approved(journal, plan)
    result = compare(plan, snapshot, journal, active=True)
    result["activation_confirmed"] = active_matches(result, journal)
    if result["activation_confirmed"]:
        if not journal["activation"].get("confirmed_at"):
            timestamp = event(journal, "activation_confirmed", observed_at=result["observed_at"],
                              ids=result["activation_ids"])
            journal["activation"]["confirmed_at"] = timestamp
        return result, 0
    return result, 1


def snapshot_before_edit(journal, plan, object_id, snapshot, reference):
    approved(journal, plan)
    object_id = safe_id(object_id)
    reference = safe_ref(reference)
    validate_snapshot(snapshot)
    if snapshot["account"] != plan["account"]:
        raise ContractError("Pre-edit snapshot must read the exact approved account, currency and timezone.")

    entities = entity_map(plan)
    matched_key = None
    for key, record in journal["objects"].items():
        if record.get("state") == "recorded" and record.get("id") == object_id:
            matched_key = key
            break
    if matched_key is None or matched_key not in entities:
        raise ContractError("Object ID is not recorded in this journal for the approved plan.")

    expected_kind = entities[matched_key][0]
    row = next((item for item in snapshot["objects"] if item["id"] == object_id), None)
    if row is None:
        raise ContractError("Object ID is absent from the supplied pre-edit snapshot.")
    if row["kind"] != expected_kind or row["account_id"] != plan["account"]["id"]:
        raise ContractError("Pre-edit snapshot object kind or account_id does not match the recorded object.")

    timestamp = event(
        journal,
        "edit_snapshot_recorded",
        id=object_id,
        key=matched_key,
        observed_at=snapshot["observed_at"],
        evidence_ref=reference,
    )
    before_state = {
        "object_id": object_id,
        "key": matched_key,
        "kind": row["kind"],
        "status": row["status"],
        "effective_status": row.get("effective_status"),
        "settings": copy.deepcopy(row["settings"]),
        "observed_at": snapshot["observed_at"],
        "evidence_ref": reference,
        "captured_at": timestamp,
    }
    journal.setdefault("edit_snapshots", {}).setdefault(object_id, []).append(before_state)
    return {
        "status": "snapshot_recorded",
        "object_id": object_id,
        "key": matched_key,
        "before_state": before_state,
    }, 0


def plan_rollback(journal, plan, object_id, reference):
    approved(journal, plan)
    object_id = safe_id(object_id)
    reference = safe_ref(reference)
    history = journal.get("edit_snapshots", {}).get(object_id)
    if not isinstance(history, list) or not history:
        raise ContractError("No pre-edit snapshot recorded for this object ID. Run snapshot-before-edit before modifying live objects.")
    before = history[-1]
    rollback_payload = {
        "object_id": object_id,
        "key": before["key"],
        "kind": before["kind"],
        "status": before["status"],
        "budget": copy.deepcopy(before["settings"].get("budget")),
        "settings": copy.deepcopy(before["settings"]),
        "source_observed_at": before["observed_at"],
        "source_evidence_ref": before["evidence_ref"],
    }
    event(
        journal,
        "rollback_planned",
        id=object_id,
        key=before["key"],
        evidence_ref=reference,
        source_observed_at=before["observed_at"],
    )
    return {
        "status": "rollback_planned",
        "object_id": object_id,
        "rollback_payload": rollback_payload,
        "event": journal["events"][-1],
    }, 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal")
    subparsers = parser.add_subparsers(dest="action", required=True)
    subparsers.add_parser("show", help="Read saved state without changing it.")
    for action in (
        "init",
        "approve-plan",
        "begin-create",
        "record-created",
        "mark-uncertain",
        "reconcile",
        "clear-retry",
        "approve-activation",
        "invalidate-activation",
        "begin-activation",
        "record-activation",
        "confirm-active",
        "snapshot-before-edit",
        "plan-rollback",
    ):
        command = subparsers.add_parser(action)
        command.add_argument("plan")
        if action in ("begin-create", "record-created", "mark-uncertain", "reconcile", "clear-retry"):
            command.add_argument("key")
        if action in ("record-created", "record-activation", "snapshot-before-edit", "plan-rollback"):
            command.add_argument("id")
        if action in (
            "begin-create",
            "reconcile",
            "clear-retry",
            "approve-activation",
            "begin-activation",
            "confirm-active",
            "snapshot-before-edit",
        ):
            command.add_argument("snapshot")
        if action in (
            "approve-plan",
            "record-created",
            "mark-uncertain",
            "clear-retry",
            "approve-activation",
            "invalidate-activation",
            "record-activation",
            "snapshot-before-edit",
            "plan-rollback",
        ):
            command.add_argument("--evidence-ref", required=True)
        if action == "mark-uncertain":
            command.add_argument("--candidate-id")
        if action == "record-activation":
            command.add_argument("status", choices=sorted(POST_LAUNCH_STATUSES | {"UNCERTAIN"}))
    return parser


def apply_command(args, journal, plan):
    action = args.action
    if action == "approve-plan":
        approve_plan(journal, plan, args.evidence_ref)
    elif action == "begin-create":
        begin_create(journal, plan, args.key, read_json(args.snapshot))
    elif action == "record-created":
        record_created(journal, plan, args.key, args.id, args.evidence_ref)
    elif action == "mark-uncertain":
        mark_uncertain(journal, plan, args.key, args.evidence_ref, args.candidate_id)
    elif action == "reconcile":
        return reconcile(journal, plan, args.key, read_json(args.snapshot))
    elif action == "clear-retry":
        return reconcile(journal, plan, args.key, read_json(args.snapshot), retry_reference=args.evidence_ref)
    elif action == "approve-activation":
        approve_activation(journal, plan, read_json(args.snapshot), args.evidence_ref)
    elif action == "invalidate-activation":
        invalidate_activation(journal, plan, args.evidence_ref)
    elif action == "begin-activation":
        return begin_activation(journal, plan, read_json(args.snapshot))
    elif action == "record-activation":
        record_activation(journal, plan, args.id, args.status, args.evidence_ref)
    elif action == "confirm-active":
        return confirm_active(journal, plan, read_json(args.snapshot))
    elif action == "snapshot-before-edit":
        return snapshot_before_edit(journal, plan, args.id, read_json(args.snapshot), args.evidence_ref)
    elif action == "plan-rollback":
        return plan_rollback(journal, plan, args.id, args.evidence_ref)
    return {"status": action, "event": journal["events"][-1]}, 0


def main():
    configure_stdout()
    args = build_parser().parse_args()
    path = Path(args.journal).resolve()
    try:
        if args.action == "show":
            result = read_json(path)
            check_version(result, "Journal")
            code = 0
        else:
            plan = read_json(args.plan)
            with exclusive_journal(path):
                if args.action == "init":
                    if path.exists():
                        raise ContractError("Journal already exists. Use show to inspect or select a new journal path.")
                    journal = initialize(plan)
                    event(journal, "journal_initialized")
                    result, code = {"status": "initialized", "plan_digest": journal["plan_digest"]}, 0
                else:
                    journal = read_json(path)
                    result, code = apply_command(args, journal, plan)
                atomic_write(path, journal)
    except (ContractError, OSError, KeyError, TypeError, AttributeError) as exc:
        result, code = {
            "version": SCHEMA_VERSION,
            "schema_version": SCHEMA_VERSION,
            "error": str(exc) if isinstance(exc, ContractError)
            else "Could not update the journal. Read the saved state before retrying any external action.",
        }, 2
    print(emit_json(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
