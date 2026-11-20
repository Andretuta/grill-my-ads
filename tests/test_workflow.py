"""Offline workflow tests using fictional account records."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples" / "launch"
sys.path.insert(0, str(ROOT / "scripts"))

import doctor
import draft_diff
import launch_model
import plan_builder
import preflight
import run_journal
import snapshot_adapter


def fixture(filename):
    return launch_model.read_json(FIXTURES / filename)


def current(snapshot):
    snapshot["observed_at"] = launch_model.utc_now()
    return snapshot


class LaunchModel(unittest.TestCase):
    def test_parse_time_handles_graph_api_offsets_lowercase_z_and_fractions(self):
        self.assertIsNotNone(launch_model.parse_time("2026-11-19T12:00:00-0300"))
        self.assertIsNotNone(launch_model.parse_time("2026-11-19T12:00:00z"))
        self.assertIsNotNone(launch_model.parse_time("2026-11-19T12:00:00.5Z"))
        self.assertIsNotNone(launch_model.parse_time("2026-11-19T12:00:00.123456789+00:00"))
        self.assertIsNone(launch_model.parse_time("2026-11-19T12:00:00"))

    def test_url_ok_blocks_localhost_and_private_ips(self):
        self.assertTrue(launch_model.url_ok("https://example.com/offer"))
        for bad in (
            "http://localhost/checkout",
            "http://127.0.0.1/offer",
            "http://10.0.0.5/admin",
            "http://192.168.1.10/pay",
            "https://internal.local/shop",
            "https://user:pass@example.com/offer",
            "https:///missing-host",
        ):
            with self.subTest(url=bad):
                self.assertFalse(launch_model.url_ok(bad))


class Preflight(unittest.TestCase):
    def test_local_template_keeps_unknown_account_pending(self):
        plan = launch_model.read_json(ROOT / "assets" / "plan.template.json")
        report, _budget = preflight.validate_plan(plan)
        self.assertTrue(report.valid)
        self.assertFalse(report.ready)
        self.assertIn("account.id", [item["path"] for item in report.issues])
        self.assertIn("creatives[0].settings.creative_enhancements_policy", [item["path"] for item in report.issues])

    def test_website_and_whatsapp_budgets(self):
        for filename, expected, basis in (
            ("ecommerce-plan.json", 35000, "configured_lifetime_amount"),
            ("whatsapp-plan.json", 28000, "nominal_calendar_days"),
        ):
            with self.subTest(filename=filename):
                report, budget = preflight.validate_plan(fixture(filename))
                self.assertTrue(report.ready, report.issues)
                self.assertEqual(expected, budget["scheduled_total_minor"])
                self.assertEqual(basis, budget["scheduled_total_basis"])

    def test_cbo_on_both_levels_and_total_over_approval_block(self):
        plan = fixture("ecommerce-plan.json")
        plan["campaign"]["settings"]["budget"]["amount_minor"] = 36000
        plan["ad_sets"][0]["settings"]["budget"] = {"type": "daily", "amount_minor": 10000}
        report, _budget = preflight.validate_plan(plan)
        self.assertEqual(
            {"ad_sets[0].settings.budget", "budget.approved_total_minor"},
            {issue["path"] for issue in report.issues if issue["severity"] == "error"},
        )

    def test_daily_hard_cap_and_media_pending(self):
        plan = fixture("whatsapp-plan.json")
        plan["budget"]["hard_total"] = True
        plan["creatives"][0]["settings"]["media"][0]["format"] = "4:5"
        report, _budget = preflight.validate_plan(plan)
        self.assertTrue(report.valid)
        self.assertFalse(report.ready)
        self.assertIn("budget.cap", {issue["path"] for issue in report.issues})
        self.assertIn("ads[0]", {issue["path"] for issue in report.issues})

    def test_evergreen_daily_allows_missing_end_at_and_warns(self):
        plan = fixture("whatsapp-plan.json")
        plan["ad_sets"][0]["settings"].pop("end_at")
        report, budget = preflight.validate_plan(plan)
        self.assertTrue(report.ready, report.issues)
        self.assertIsNone(budget["scheduled_total_minor"])
        self.assertEqual(budget["scheduled_total_basis"], "evergreen_daily")
        self.assertEqual(budget["max_single_day_minor"], 7000)
        self.assertTrue(
            any(i["path"] == "ad_sets[0].settings.end_at" and i["severity"] == "warning" for i in report.issues)
        )

    def test_daily_short_flight_and_budget_sharing_exposure(self):
        plan = fixture("whatsapp-plan.json")
        plan["ad_sets"][0]["settings"]["end_at"] = "2027-01-04T00:00:00+00:00"  # 3 calendar days
        plan["budget"]["budget_sharing"] = True
        report, budget = preflight.validate_plan(plan)
        self.assertTrue(report.ready, report.issues)
        self.assertEqual(budget["max_single_day_minor"], 8400)  # 4000 * 2.10
        self.assertEqual(budget["weekly_cap_minor"], 33600)     # 4000 * 8.4
        self.assertEqual(budget["short_flight_exposure_minor"], 25200)  # min(8400*3, 33600)
        self.assertTrue(
            any("Short daily flight" in i["message"] and i["severity"] == "warning" for i in report.issues)
        )

    def test_policy_lint_runs_on_creative_copy(self):
        plan = fixture("ecommerce-plan.json")
        plan["creatives"][0]["settings"]["copy"]["primary"] = "Resultado garantido em 7 dias!"
        report, _budget = preflight.validate_plan(plan)
        self.assertFalse(report.valid)
        self.assertTrue(
            any(i["path"] == "creatives[0].settings.copy.primary" and i["severity"] == "error" for i in report.issues)
        )

        plan_med = fixture("ecommerce-plan.json")
        plan_med["creatives"][0]["settings"]["copy"]["primary"] = "Apenas hoje, confira a caneca de ceramica."
        plan_med["creatives"][0]["settings"]["copy"]["headline"] = "Últimas 3 unidades"
        report_med, _budget = preflight.validate_plan(plan_med)
        self.assertTrue(report_med.ready, report_med.issues)
        self.assertTrue(
            any(i["path"].startswith("creatives[0].settings.copy.") and i["severity"] == "warning" for i in report_med.issues)
        )

    def test_special_ad_categories_and_targeting_restrictions(self):
        plan = fixture("ecommerce-plan.json")
        plan["campaign"]["settings"]["special_ad_categories"] = ["TYPO_CATEGORY"]
        report, _ = preflight.validate_plan(plan)
        self.assertFalse(report.valid)
        self.assertIn("campaign.settings.special_ad_categories", {i["path"] for i in report.issues if i["severity"] == "error"})

        plan2 = fixture("ecommerce-plan.json")
        plan2["campaign"]["settings"]["special_ad_categories"] = ["FINANCIAL_PRODUCTS_SERVICES"]
        plan2["ad_sets"][0]["settings"]["targeting"] = {
            "geo_locations": {"countries": ["BR"], "zips": [{"key": "BR:01001"}]},
            "age_min": 21,
            "age_max": 45,
            "genders": [1],
            "lookalike_audiences": ["123456"],
        }
        plan2["creatives"][0]["creative_enhancements_policy"] = "allow_defaults"
        report2, _ = preflight.validate_plan(plan2)
        errors = {i["path"] for i in report2.issues if i["severity"] == "error"}
        self.assertTrue({
            "ad_sets[0].settings.targeting.age_max",
            "ad_sets[0].settings.targeting.genders",
            "ad_sets[0].settings.targeting.geo_locations.zips",
            "ad_sets[0].settings.targeting.lookalike",
            "creatives[0].settings.creative_enhancements_policy",
        }.issubset(errors))

    def test_legacy_standard_enhancements_rejected_and_unknown_goal_warns(self):
        plan = fixture("ecommerce-plan.json")
        plan["creatives"][0]["settings"]["standard_enhancements"] = {"enroll_status": "OPT_OUT"}
        plan["ad_sets"][0]["settings"]["optimization_goal"] = "CUSTOM_NEW_GOAL"
        report, _ = preflight.validate_plan(plan)
        self.assertFalse(report.valid)
        self.assertIn("creatives[0].settings.standard_enhancements", {i["path"] for i in report.issues if i["severity"] == "error"})
        self.assertIn("ad_sets[0].settings.optimization_goal", {i["path"] for i in report.issues if i["severity"] == "warning"})

    def test_website_purchase_requires_payment_confirmed_trigger_and_checks_url_params(self):
        plan = fixture("ecommerce-plan.json")
        plan["measurement"]["set"].pop("payment_confirmed_trigger")
        plan["ads"][0]["settings"]["url_parameters"] = "utm_source=meta"
        report, _ = preflight.validate_plan(plan)
        self.assertTrue(report.valid)
        self.assertFalse(report.ready)
        self.assertTrue(any(i["path"].endswith(".payment_confirmed_trigger") and i["severity"] == "pending" for i in report.issues))
        self.assertTrue(any(i["path"] == "ads[0].settings.url_parameters" and i["severity"] == "warning" for i in report.issues))

        plan["ads"][0]["settings"]["url_parameters"] = "cpf=12345678900&meta_ad_id={{ad.id}}"
        report_pii, _ = preflight.validate_plan(plan)
        self.assertFalse(report_pii.valid)
        self.assertTrue(any(i["path"] == "ads[0].settings.url_parameters" and i["severity"] == "error" for i in report_pii.issues))

    def test_unverified_site_evidence_and_malformed_url_block_live(self):
        plan = fixture("ecommerce-plan.json")
        plan["measurement"]["set"]["deduplication"]["state"] = "configured"
        plan["ad_sets"][0]["settings"]["destination"]["url"] = "https:///missing-host"
        report, _budget = preflight.validate_plan(plan)
        self.assertFalse(report.valid)
        self.assertFalse(report.ready)
        self.assertTrue(
            any(issue["path"].endswith(".deduplication") and issue["severity"] == "pending" for issue in report.issues)
        )

    def test_missing_tzdata_emits_explicit_warning_on_schedule_check(self):
        plan = fixture("ecommerce-plan.json")
        plan["account"]["timezone"] = "America/Sao_Paulo"
        plan["ad_sets"][0]["settings"]["start_at"] = "2027-01-01T00:00:00-03:00"
        plan["ad_sets"][0]["settings"]["end_at"] = "2027-01-08T00:00:00-03:00"
        with mock.patch("preflight.ZoneInfo", side_effect=ZoneInfoNotFoundError("no tz")), \
             mock.patch("launch_model.ZoneInfo", side_effect=ZoneInfoNotFoundError("no tz")), \
             mock.patch("preflight.tzdata_available", return_value=False), \
             mock.patch("launch_model.tzdata_available", return_value=False):
            report, _ = preflight.validate_plan(plan)
        self.assertTrue(report.ready, report.issues)
        self.assertTrue(
            any(i["path"] == "ad_sets[0].settings" and i["severity"] == "warning" and "tz" in i["message"].lower() for i in report.issues)
        )

    def test_whatsapp_cloud_api_and_incremental_attribution_and_new_destinations(self):
        # WhatsApp Cloud API requires ctwa_clid_capture + template_24_72h_ready
        wa = fixture("whatsapp-plan.json")
        wa["ad_sets"][0]["settings"]["destination"]["whatsapp_mode"] = "cloud_api"
        report, _ = preflight.validate_plan(wa)
        self.assertFalse(report.ready)
        pending_paths = {i["path"] for i in report.issues if i["severity"] == "pending"}
        self.assertIn("ad_sets[0].settings.measurement.ctwa_clid_capture", pending_paths)
        self.assertIn("ad_sets[0].settings.measurement.template_24_72h_ready", pending_paths)

        # Incremental attribution checks
        inc = fixture("ecommerce-plan.json")
        inc["ad_sets"][0]["settings"]["attribution_model"] = "incremental"
        inc["campaign"]["settings"]["bid_strategy"] = "COST_CAP"
        report_inc, _ = preflight.validate_plan(inc)
        self.assertFalse(report_inc.valid)
        self.assertIn("ad_sets[0].settings.attribution_model", {i["path"] for i in report_inc.issues if i["severity"] == "error"})
        inc["campaign"]["settings"]["bid_strategy"] = "LOWEST_COST_WITHOUT_CAP"
        report_inc_ok, _ = preflight.validate_plan(inc)
        self.assertTrue(report_inc_ok.ready, report_inc_ok.issues)
        self.assertTrue(any("immutable" in i["message"].lower() for i in report_inc_ok.issues if i["severity"] == "warning"))

        # Catalog / DPA creative without manual media array
        cat = fixture("ecommerce-plan.json")
        cat["ad_sets"][0]["settings"]["destination"] = {
            "type": "catalog",
            "catalog_id": "2000000001",
            "product_set_id": "2000000002",
            "dataset_id": "1000000002",
            "event": "Purchase",
        }
        cat["creatives"][0]["settings"].pop("media")
        cat["creatives"][0]["settings"]["product_set_id"] = "2000000002"
        cat["measurement"]["set"] = {
            "catalog_match_rate": {"state": "verified", "evidence_ref": "fixture/catalog_match"},
            "event_test": {"state": "verified", "evidence_ref": "fixture/event_test"},
            "value_currency": {"state": "verified", "evidence_ref": "fixture/value_currency"},
            "payment_confirmed_trigger": {"state": "verified", "evidence_ref": "fixture/payment_confirmed"},
        }
        report_cat, _ = preflight.validate_plan(cat)
        self.assertTrue(report_cat.ready, report_cat.issues)

        # Messenger destination
        msg = fixture("whatsapp-plan.json")
        msg["ad_sets"][0]["settings"]["destination"] = {"type": "messenger", "page_id": "1000000003"}
        msg["measurement"]["set"] = {
            k: {"state": "verified", "evidence_ref": f"fixture/{k}"}
            for k in ("conversation_test", "follow_up", "qualified_lead_and_sales")
        }
        self.assertTrue(preflight.validate_plan(msg)[0].ready)

        # Phone call destination
        call = fixture("whatsapp-plan.json")
        call["campaign"]["settings"]["objective"] = "OUTCOME_LEADS"
        call["ad_sets"][0]["settings"]["optimization_goal"] = "QUALITY_CALL"
        call["ad_sets"][0]["settings"]["destination"] = {
            "type": "phone_call",
            "page_id": "1000000003",
            "call_destination_ref": "business-phone/main-line",
        }
        call["measurement"]["set"] = {
            k: {"state": "verified", "evidence_ref": f"fixture/{k}"}
            for k in ("call_routing_test", "follow_up")
        }
        self.assertTrue(preflight.validate_plan(call)[0].ready)

    def test_form_requires_distinct_evidence(self):
        plan = fixture("whatsapp-plan.json")
        plan["campaign"]["settings"]["objective"] = "OUTCOME_LEADS"
        plan["ad_sets"][0]["settings"].update(
            optimization_goal="LEAD_GENERATION",
            destination={"type": "instant_form", "page_id": "1000000003", "form_id": "1000000012"},
        )
        checks = {
            key: {"state": "verified", "evidence_ref": "fixture/" + key}
            for key in ("lead_terms", "test_lead", "crm_delivery", "follow_up")
        }
        plan["measurement"]["set"] = checks
        self.assertTrue(preflight.validate_plan(plan)[0].ready)
        checks.pop("crm_delivery")
        self.assertFalse(preflight.validate_plan(plan)[0].ready)


class Doctor(unittest.TestCase):
    def test_no_connector_and_read_only_and_pillars(self):
        no_connector = doctor.diagnose(fixture("no-connector-capabilities.json"))
        self.assertEqual(no_connector["modes"]["plan"]["status"], "available")
        self.assertEqual(no_connector["modes"]["audit_live"]["status"], "blocked")
        self.assertIn("ffmpeg_available", no_connector["environment"])
        self.assertIn("node_available", no_connector["environment"])
        self.assertIn("npx_available", no_connector["environment"])
        self.assertIn("tzdata_available", no_connector["environment"])
        self.assertIn("Meta Business Suite", no_connector["governance"]["business_suite_path"])
        self.assertIn("Employee-role", no_connector["governance"]["authentication_note"])

        read_only = doctor.diagnose(fixture("read-only-capabilities.json"))
        self.assertEqual(read_only["modes"]["audit_live"]["status"], "available")
        self.assertEqual(read_only["modes"]["signals_audit"]["status"], "blocked")
        self.assertEqual(read_only["modes"]["experiments_live"]["status"], "blocked")
        self.assertEqual(read_only["modes"]["catalog_live"]["status"], "blocked")
        self.assertEqual(read_only["modes"]["create_draft"]["status"], "blocked")
        self.assertEqual(read_only["modes"]["activate"]["status"], "blocked")

    def test_native_rule_evidence_observed_tools_and_list_tools_cli(self):
        caps = fixture("read-only-capabilities.json")
        caps["permissions"]["manage"] = "granted"
        caps["native_rules"] = {"state": "no_active_rules", "evidence_ref": "fixture/native-rule-lookup"}
        self.assertEqual(doctor.diagnose(caps)["modes"]["activate"]["status"], "blocked")
        caps["tools"] = sorted(doctor.ACTIVATE | doctor.CREATE | doctor.SIGNALS | doctor.EXPERIMENTS | doctor.CATALOG)
        diag = doctor.diagnose(caps)
        self.assertEqual(diag["modes"]["activate"]["status"], "available")
        self.assertEqual(diag["modes"]["signals_audit"]["status"], "available")
        self.assertEqual(diag["modes"]["experiments_live"]["status"], "available")
        self.assertEqual(diag["modes"]["catalog_live"]["status"], "available")
        self.assertIn("business_suite_path", diag["native_rules"])

        caps["native_rules"] = {
            "state": "active",
            "evidence_ref": "fixture/native-rule-lookup",
            "rules": [{"action": "activate", "effect": "deny", "scope_ref": "fixture/account"}],
        }
        result = doctor.diagnose(caps)
        self.assertEqual(result["modes"]["activate"]["status"], "verify_scope")
        self.assertEqual(result["modes"]["create_draft"]["status"], "available")

        completed = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "doctor.py"), "--list-tools"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        inv = json.loads(completed.stdout)
        names = {t["name"] for t in inv["tools"]}
        self.assertTrue({"doctor", "preflight", "draft_diff", "run_journal", "snapshot_adapter", "plan_builder"}.issubset(names))

    def test_sensitive_extra_fields_are_rejected_without_echo(self):
        caps = fixture("read-only-capabilities.json")
        caps["credentials"] = "test-for-no-echo"
        with self.assertRaises(launch_model.ContractError) as caught:
            doctor.diagnose(caps)
        self.assertNotIn(caps["credentials"], str(caught.exception))


class Journal(unittest.TestCase):
    def setUp(self):
        self.plan = fixture("ecommerce-plan.json")
        self.journal = fixture("ecommerce-draft-journal.json")
        self.review = fixture("ecommerce-drafts.json")

    def test_exact_readback_and_budget_and_degrees_of_freedom_drift(self):
        result = draft_diff.compare(self.plan, self.review, self.journal)
        self.assertTrue(result["matches"])
        self.assertEqual(result["activation_ids"], {"campaign": "110", "set": "120", "ad": "140"})
        drift = draft_diff.compare(self.plan, fixture("ecommerce-budget-drift.json"), self.journal)
        self.assertFalse(drift["matches"])
        self.assertEqual(drift["issues"][0]["path"], "campaign.settings.budget.amount_minor")

        dof_drift = copy.deepcopy(self.review)
        dof_drift["objects"][2]["settings"]["degrees_of_freedom_spec"]["creative_features_spec"]["text_optimizations"]["enroll_status"] = "OPT_IN"
        dof_result = draft_diff.compare(self.plan, dof_drift, self.journal)
        self.assertFalse(dof_result["matches"])
        self.assertTrue(any("degrees_of_freedom_spec" in i["path"] for i in dof_result["issues"]))

    def test_account_hierarchy_missing_id_and_stale_preview_block(self):
        review = self.review
        review["account"]["currency"] = "USD"
        review["objects"][1]["parent_id"] = "999"
        review["objects"].pop(2)
        review["previews"][0]["creative_id"] = "999"
        result = draft_diff.compare(self.plan, review, self.journal)
        self.assertFalse(result["matches"])
        self.assertEqual(
            {item["path"] for item in result["issues"]},
            {"account", "set.parent_id", "creative", "ad.preview.feed"},
        )

    def test_cli_reconciles_interrupted_operation_in_saved_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            journal_path = Path(directory) / "journal.json"
            journal_path.write_text(json.dumps(fixture("ecommerce-interrupted-journal.json")), encoding="utf-8")
            args = [
                sys.executable, str(ROOT / "scripts" / "run_journal.py"), str(journal_path), "reconcile",
                str(FIXTURES / "ecommerce-plan.json"), "set", str(FIXTURES / "ecommerce-reconciliation.json"),
            ]
            completed = subprocess.run(args, capture_output=True, text=True, check=False)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertEqual(json.loads(completed.stdout)["id"], "120")
            record = launch_model.read_json(journal_path)
            self.assertEqual(record["objects"]["set"]["source"], "reconciled_readback")
            self.assertEqual(record["events"][-2]["action"], "create_uncertain")
            self.assertEqual(record["events"][-1]["action"], "object_id_recorded")

    def test_unresolved_multiple_names_and_missing_readback_block_retry(self):
        journal = fixture("ecommerce-interrupted-journal.json")
        journal["objects"]["set"].pop("candidate_id")
        recovery = fixture("ecommerce-reconciliation.json")
        recovery["objects"].append(dict(recovery["objects"][0], id="909"))
        result, code = run_journal.reconcile(journal, self.plan, "set", recovery)
        self.assertEqual((result["status"], code), ("unresolved", 1))
        with self.assertRaises(launch_model.ContractError):
            run_journal.reconcile(journal, self.plan, "set", recovery, retry_reference="fixture/retry")
        recovery["lookup"]["parent_id"] = "909"
        with self.assertRaises(launch_model.ContractError):
            run_journal.reconcile(journal, self.plan, "set", recovery)

    def test_zero_readback_requires_explicit_retry_clearance(self):
        journal = fixture("ecommerce-interrupted-journal.json")
        journal["objects"]["set"].pop("candidate_id")
        recovery = fixture("ecommerce-reconciliation.json")
        recovery["objects"] = []
        self.assertEqual(run_journal.reconcile(journal, self.plan, "set", recovery)[1], 1)
        with self.assertRaises(launch_model.ContractError):
            run_journal.begin_create(journal, self.plan, "set", recovery)
        result, code = run_journal.reconcile(journal, self.plan, "set", recovery, retry_reference="fixture/retry")
        self.assertEqual((result["status"], code), ("retry_cleared", 0))
        run_journal.begin_create(journal, self.plan, "set", current(recovery))
        self.assertEqual(journal["objects"]["set"]["state"], "creating")

    def test_new_preview_or_edited_plan_cannot_reuse_approval(self):
        run_journal.approve_activation(self.journal, self.plan, self.review, "fixture/activation-approval")
        result = draft_diff.compare(self.plan, self.review, self.journal)
        self.assertFalse(draft_diff.approval_matches(result, self.journal))
        changed_plan = copy.deepcopy(self.plan)
        changed_plan["creatives"][0]["settings"]["copy"]["headline"] = "Novo titulo"
        result = draft_diff.compare(changed_plan, current(self.review), self.journal)
        self.assertFalse(draft_diff.approval_matches(result, self.journal))
        old_preview = self.review["previews"][0]["evidence_ref"]
        self.review["previews"][0]["evidence_ref"] = "fixture/replacement-preview"
        result, code = run_journal.begin_activation(self.journal, self.plan, current(self.review))
        self.assertEqual((result["status"], code), ("blocked", 1))
        self.assertNotIn("activation_approval", self.journal)
        self.review["previews"][0]["evidence_ref"] = old_preview
        with self.assertRaises(launch_model.ContractError):
            run_journal.begin_activation(self.journal, self.plan, current(self.review))

    def test_p0_strict_active_confirmation_blocks_non_active_effective_statuses(self):
        run_journal.approve_activation(self.journal, self.plan, self.review, "fixture/activation-approval")
        result, code = run_journal.begin_activation(self.journal, self.plan, current(self.review))
        self.assertEqual((result["status"], code), ("activation_started", 0))
        with self.assertRaises(launch_model.ContractError):
            run_journal.begin_activation(self.journal, self.plan, current(self.review))
        run_journal.record_activation(self.journal, self.plan, "140", "PENDING_REVIEW", "fixture/response-ad")

        for row in self.review["objects"]:
            if row["kind"] != "creative":
                row["status"] = "ACTIVE"
                row["effective_status"] = "ACTIVE"

        # Pending statuses must fail confirmation with activation_state == "pending_activation"
        for pending_status in ("PUBLISHING", "PENDING_REVIEW", "IN_PROCESS"):
            with self.subTest(pending_status=pending_status):
                snap = copy.deepcopy(self.review)
                snap["objects"][-1]["effective_status"] = pending_status
                res, rc = run_journal.confirm_active(self.journal, self.plan, current(snap))
                self.assertEqual(rc, 1)
                self.assertFalse(res["matches"])
                self.assertFalse(res["activation_confirmed"])
                self.assertEqual(res["activation_state"], "pending_activation")

        # Blocked/failed/None statuses must fail confirmation with activation_state == "blocked_or_failed"
        for blocked_status in (
            "DISAPPROVED", "ERROR", "WITH_ISSUES", "PAUSED",
            "CAMPAIGN_PAUSED", "ADSET_PAUSED", "ARCHIVED", "DELETED", None,
        ):
            with self.subTest(blocked_status=blocked_status):
                snap = copy.deepcopy(self.review)
                snap["objects"][-1]["effective_status"] = blocked_status
                res, rc = run_journal.confirm_active(self.journal, self.plan, current(snap))
                self.assertEqual(rc, 1)
                self.assertFalse(res["matches"])
                self.assertFalse(res["activation_confirmed"])
                self.assertEqual(res["activation_state"], "blocked_or_failed")

        # Only when EVERY non-creative object has status == ACTIVE and effective_status == ACTIVE
        res, rc = run_journal.confirm_active(self.journal, self.plan, current(self.review))
        self.assertEqual(rc, 0)
        self.assertTrue(res["matches"])
        self.assertTrue(res["activation_confirmed"])
        self.assertEqual(res["activation_state"], "active")
        self.assertIn("confirmed_at", self.journal["activation"])

    def test_snapshot_before_edit_and_plan_rollback_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            journal_path = Path(directory) / "journal.json"
            journal_path.write_text(json.dumps(self.journal), encoding="utf-8")

            # Rolling back without a prior snapshot must fail cleanly (exit 2)
            fail = subprocess.run(
                [
                    sys.executable, str(ROOT / "scripts" / "run_journal.py"), str(journal_path),
                    "plan-rollback", str(FIXTURES / "ecommerce-plan.json"), "110",
                    "--evidence-ref", "fixture/no-snap",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(fail.returncode, 2)

            # Capture pre-edit snapshot
            snap_res = subprocess.run(
                [
                    sys.executable, str(ROOT / "scripts" / "run_journal.py"), str(journal_path),
                    "snapshot-before-edit", str(FIXTURES / "ecommerce-plan.json"), "110",
                    str(FIXTURES / "ecommerce-drafts.json"), "--evidence-ref", "fixture/pre-edit",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(snap_res.returncode, 0, snap_res.stdout + snap_res.stderr)
            self.assertEqual(json.loads(snap_res.stdout)["status"], "snapshot_recorded")

            # Plan rollback returns exact saved budget and settings
            rb_res = subprocess.run(
                [
                    sys.executable, str(ROOT / "scripts" / "run_journal.py"), str(journal_path),
                    "plan-rollback", str(FIXTURES / "ecommerce-plan.json"), "110",
                    "--evidence-ref", "fixture/rollback",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(rb_res.returncode, 0, rb_res.stdout + rb_res.stderr)
            payload = json.loads(rb_res.stdout)["rollback_payload"]
            self.assertEqual(payload["object_id"], "110")
            self.assertEqual(payload["status"], "PAUSED")
            self.assertEqual(payload["budget"], {"type": "total", "amount_minor": 35000})


class AdapterAndBuilder(unittest.TestCase):
    def test_snapshot_adapter_to_draft_diff_and_drift_detection(self):
        plan = fixture("ecommerce-plan.json")
        journal = fixture("ecommerce-draft-journal.json")
        raw = fixture("raw-mcp-readback.json")

        # Clean adaptation passes draft_diff without manual edits
        adapted = snapshot_adapter.adapt_snapshot(raw, scope="launch_review")
        res = draft_diff.compare(plan, adapted, journal)
        self.assertTrue(res["matches"], res["issues"])

        # Real budget drift (35000 -> 45000) & targeting drift & DISAPPROVED detected
        drifted_raw = copy.deepcopy(raw)
        drifted_raw["campaigns"]["data"][0]["lifetime_budget"] = "45000"
        drifted_raw["adsets"]["data"][0]["targeting"]["age_min"] = 18
        drifted_raw["ads"]["data"][0]["effective_status"] = "DISAPPROVED"
        drifted_snap = snapshot_adapter.adapt_snapshot(drifted_raw, scope="launch_review")
        drift_res = draft_diff.compare(plan, drifted_snap, journal)
        self.assertFalse(drift_res["matches"])
        paths = {i["path"] for i in drift_res["issues"]}
        self.assertIn("campaign.settings.budget.amount_minor", paths)
        self.assertIn("set.settings.targeting.age_min", paths)
        self.assertIn("ad.effective_status", paths)

    def test_snapshot_adapter_strips_extra_secrets_rejects_embedded_tokens_and_paging(self):
        raw = fixture("raw-mcp-readback.json")
        raw["access_token"] = "secret-outer-ignored"
        raw["campaigns"]["data"][0]["internal_owner_email"] = "owner@example.com"
        adapted = snapshot_adapter.adapt_snapshot(raw, scope="launch_review")
        serialized = json.dumps(adapted)
        self.assertNotIn("secret-outer-ignored", serialized)
        self.assertNotIn("owner@example.com", serialized)

        # Embedded token inside a retained field raises ContractError without echoing token
        bad_token = "EAA" + "A" * 24
        tainted = copy.deepcopy(raw)
        tainted["campaigns"]["data"][0]["name"] = f"Camp {bad_token}"
        with self.assertRaises(launch_model.ContractError) as caught:
            snapshot_adapter.adapt_snapshot(tainted, scope="launch_review")
        self.assertNotIn(bad_token, str(caught.exception))

        # Paging marks snapshot incomplete so draft_diff refuses it
        paged = copy.deepcopy(raw)
        paged["ads"]["paging"] = {"next": "https://graph.facebook.com/next"}
        incomplete = snapshot_adapter.adapt_snapshot(paged, scope="launch_review")
        self.assertFalse(incomplete["complete"])

        # Reconciliation lookup derived from --plan and --journal
        rec_raw = {
            "account": raw["account"],
            "observed_at": "2026-11-19T12:00:09+0000",
            "adsets": raw["adsets"],
            "previews": [],
        }
        rec_snap = snapshot_adapter.adapt_snapshot(
            rec_raw,
            scope="reconciliation",
            plan=fixture("ecommerce-plan.json"),
            journal=fixture("ecommerce-interrupted-journal.json"),
            lookup_key="set",
        )
        self.assertEqual(rec_snap["scope"], "reconciliation")
        self.assertEqual(rec_snap["lookup"]["parent_id"], "110")

    def test_plan_builder_generates_valid_website_whatsapp_and_instant_form_plans(self):
        # E-commerce brief matches ecommerce-plan.json digest identically
        ecom_plan = plan_builder.build_plan(fixture("ecommerce-brief.json"))
        report, _ = preflight.validate_plan(ecom_plan)
        self.assertTrue(report.ready, report.issues)
        self.assertEqual(launch_model.digest(ecom_plan), launch_model.digest(fixture("ecommerce-plan.json")))

        # WhatsApp Cloud API brief passes live preflight
        wa_plan = plan_builder.build_plan(fixture("whatsapp-brief.json"))
        report_wa, _ = preflight.validate_plan(wa_plan)
        self.assertTrue(report_wa.ready, report_wa.issues)

        # Instant form brief passes live preflight
        form_brief = fixture("whatsapp-brief.json")
        form_brief["objective"] = "OUTCOME_LEADS"
        form_brief["optimization_goal"] = "LEAD_GENERATION"
        form_brief["destination"] = {"type": "instant_form", "page_id": "1000000003", "form_id": "1000000012"}
        form_brief["measurement"] = {
            k: {"state": "verified", "evidence_ref": f"fixture/{k}"}
            for k in ("lead_terms", "test_lead", "crm_delivery", "follow_up")
        }
        form_plan = plan_builder.build_plan(form_brief)
        report_form, _ = preflight.validate_plan(form_plan)
        self.assertTrue(report_form.ready, report_form.issues)

        # HIGH policy lint copy rejected by plan_builder
        bad_brief = fixture("ecommerce-brief.json")
        bad_brief["creative"]["copy"]["primary"] = "Resultado garantido em 7 dias!"
        with self.assertRaises(launch_model.ContractError):
            plan_builder.build_plan(bad_brief)


if __name__ == "__main__":
    unittest.main()
