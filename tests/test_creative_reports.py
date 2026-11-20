"""Offline regression tests for local creative, experiment, and weekly diagnostics."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "diagnostics"
sys.path.insert(0, str(ROOT / "scripts"))

import creative_qa
import test_plan
import weekly_report


def fixture(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8-sig"))


class CreativeQA(unittest.TestCase):
    def test_text_lint_without_ffprobe(self):
        report = creative_qa.build(fixture("creative.json"), EXAMPLES)
        self.assertFalse(report["ffprobe_available"])
        concept = report["concepts"][0]
        self.assertEqual(concept["placements"]["reels"]["status"], "unverified")
        self.assertEqual(concept["placements"]["feed"]["status"], "missing")
        self.assertEqual(concept["text"]["captions"]["findings"][0]["rule"], "fake-urgency")
        self.assertTrue(report["human_review"])

    def test_rotation_crop_and_size_from_probe_metadata(self):
        probe = {
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080,
                 "sample_aspect_ratio": "1:1", "side_data_list": [{"rotation": -90}]},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
            "format": {"format_name": "mov,mp4", "duration": "12.0"},
        }
        with patch.object(creative_qa.subprocess, "run", return_value=subprocess.CompletedProcess(
            [], 0, stdout=json.dumps(probe)
        )) as ffprobe:
            report = creative_qa.build(fixture("creative.json"), EXAMPLES, ffprobe="ffprobe")
        concept = report["concepts"][0]
        self.assertEqual(concept["media"]["9:16"]["metadata"]["oriented_dimensions"], [1080, 1920])
        self.assertEqual(concept["placements"]["reels"]["status"], "review")
        self.assertEqual(concept["placements"]["feed"]["status"], "missing")
        crop = concept["placements"]["feed"]["center_crop"]
        self.assertEqual(tuple(crop[k] for k in ("x", "y", "width", "height")), (0, 285, 1080, 1350))
        self.assertIn("-protocol_whitelist", ffprobe.call_args.args[0])
        self.assertEqual(creative_qa.center_crop((720, 1280), creative_qa.aspect("4:5")),
                         {"x": 0, "y": 190, "width": 720, "height": 900})

    def test_profile_reports_missing_audio_small_video_and_excess_size(self):
        metadata = {"oriented_dimensions": [720, 1280], "pixel_ratio": "1:1", "display_ratio": "9:16",
                    "rotation_degrees": 0, "video_codec": "vp9", "audio_codecs": [], "container": "webm",
                    "duration_seconds": 5, "size_bytes": 100}
        checked = creative_qa.check_placement(creative_qa.PROFILES["reels"],
                                              {"status": "inspected", "metadata": metadata}, max_size_bytes=50)
        self.assertEqual(checked["status"], "review")
        self.assertEqual(len(checked["issues"]), 5)

    def test_remote_video_rejected_before_probe(self):
        manifest = fixture("creative.json")
        manifest["concepts"][0]["videos"]["9:16"] = "https://example.invalid/creative.mp4"
        with patch.object(creative_qa.subprocess, "run") as ffprobe:
            with self.assertRaisesRegex(ValueError, "caminhos locais"):
                creative_qa.build(manifest, EXAMPLES, ffprobe="ffprobe")
        ffprobe.assert_not_called()


class ExperimentPlan(unittest.TestCase):
    def setUp(self):
        self.plan = fixture("test-plan.json")

    def test_lag_eligibility_budget_and_projected_volume(self):
        self.plan["budget"]["maximum_total"] = 2000
        report = test_plan.build(self.plan)
        self.assertEqual(report["window"]["exposure_days"], 14)
        self.assertEqual(report["window"]["first_mature_read"], "2026-11-23")
        self.assertFalse(report["budget"]["within_ceiling"])
        self.assertEqual(report["status"], "review")
        self.assertFalse(report["forecast"]["power_estimated"])
        for arm in report["forecast"]["arms"].values():
            self.assertEqual((arm["projected_events_low"], arm["projected_events_high"]), ("16.8", "33.6"))
            self.assertEqual(arm["volume"], "range_crosses_goal")

    def test_bundle_rejected_for_single_variable_but_valid_for_concept(self):
        self.plan["variants"][0]["changes"]["cta"] = "Conheça os tamanhos"
        with self.assertRaisesRegex(ValueError, "mesmo campo"):
            test_plan.build(self.plan)
        self.plan["type"] = "concept"
        self.assertIn("conjunto do conceito", test_plan.build(self.plan)["interpretation"][0])

    def test_incrementality_requires_business_outcome_and_holdout(self):
        self.plan["type"] = "incrementality"
        with self.assertRaisesRegex(ValueError, "source_kind=business"):
            test_plan.build(self.plan)
        self.plan["primary_metric"]["source_kind"] = "business"
        with self.assertRaisesRegex(ValueError, "holdout"):
            test_plan.build(self.plan)
        self.plan["assignment"]["holdout"] = "Grupo de controle excluído da entrega dos anúncios do teste."
        self.assertIn("holdout", test_plan.build(self.plan)["assignment"])

    def test_observational_rejects_randomized_label(self):
        self.plan["type"] = "observational"
        with self.assertRaisesRegex(ValueError, "assignment.method"):
            test_plan.build(self.plan)
        self.plan["assignment"]["method"] = "observational"
        self.assertIn("formular hipóteses", test_plan.build(self.plan)["interpretation"][0])


class WeeklyReport(unittest.TestCase):
    def setUp(self):
        self.previous = fixture("previous-week.json")
        self.current = fixture("current-week.json")

    def build(self):
        return weekly_report.build(self.previous, self.current)

    def report(self, goal="compras_site"):
        return self.build()["goals"][goal]

    def test_totals_recalculate_rates_and_keep_goals_and_crm_separate(self):
        sales = self.report()
        wa = self.report("conversas_whatsapp")
        self.assertEqual(sales["delivery"]["previous"]["cpa"], 50)
        self.assertEqual(sales["delivery"]["current"]["cpa"], 60)
        self.assertEqual(sales["delivery"]["current"]["link_ctr"], Decimal("0.01"))
        self.assertEqual(sales["delivery"]["delta"]["cpm"], 4)
        self.assertEqual(sales["current_targets"], {"cpa": "missed", "roas": "missed"})
        self.assertIn("CPM mais alto", sales["actions_for_review"][0])
        self.assertEqual(wa["delivery"]["current"]["cpa"], Decimal("6.8"))
        self.assertIsNone(wa["delivery"]["current"]["attributed_revenue"])
        self.assertEqual(wa["crm"]["current"]["sales"], 4)
        self.assertEqual(wa["crm"]["current"]["revenue"], 1800)
        self.assertIn("qualificação", wa["actions_for_review"][0])

    def test_multiple_placements_roll_once_into_platform_and_goal(self):
        extra = {"goal": "compras_site", "platform": "instagram", "placement": "stories", "spend": 100,
                 "impressions": 1000, "link_clicks": 5, "results": 0, "attributed_revenue": 0}
        self.current["delivery"].append(extra)
        sales = self.report()
        self.assertEqual(sales["delivery"]["current"]["spend"], 2500)
        self.assertEqual(sales["delivery"]["current"]["link_ctr"], Decimal(1005) / 101000)
        instagram = sales["splits"]["platform"][1]
        self.assertEqual(instagram["scope"], ["instagram"])
        self.assertEqual(instagram["current"]["spend"], 1900)
        new_placement = sales["splits"]["placement"][-1]
        self.assertIsNone(new_placement["previous"]["spend"])
        self.assertIsNone(new_placement["delta"])

    def test_duplicates_including_case_variants_and_mixed_grain_rejected(self):
        duplicate = deepcopy(self.current["delivery"][0])
        duplicate["platform"] = "Instagram"
        self.current["delivery"].append(duplicate)
        with self.assertRaisesRegex(ValueError, "duplicada"):
            self.build()
        duplicate["placement"] = "TOTAL"
        with self.assertRaisesRegex(ValueError, "linha de total"):
            self.build()
        del duplicate["placement"]
        with self.assertRaisesRegex(ValueError, "placement"):
            self.build()
        self.current["breakdown"] = "none"
        with self.assertRaisesRegex(ValueError, "granularidade"):
            self.build()

    def test_window_scope_changes_remove_delta(self):
        for field, value in (
            ("currency", "USD"), ("timezone", "UTC"), ("end", "2026-11-07"), ("report_time_basis", "conversion_date"),
            ("filters", {"country": "AR"}), ("start", "2026-10-26"),
        ):
            with self.subTest(field=field):
                current = {**self.current, field: value}
                report = weekly_report.build(self.previous, current)["goals"]["compras_site"]["delivery"]
                self.assertIsNone(report["delta"])
                self.assertTrue(report["comparison_issues"])
                self.assertEqual(report["current"]["results"], 40)

    def test_attribution_mismatch_only_invalidates_affected_ad_goal(self):
        self.current["goals"]["conversas_whatsapp"]["attribution_window"] = "1d_click"
        self.assertIsNone(self.report("conversas_whatsapp")["delivery"]["delta"])
        self.assertIsNotNone(self.report("conversas_whatsapp")["crm"]["delta"])
        self.assertIsNotNone(self.report()["delivery"]["delta"])

    def test_lag_is_independent_for_ads_and_crm(self):
        self.current["captured_at"] = "2026-11-15T12:00:00-03:00"
        wa = self.report("conversas_whatsapp")
        self.assertEqual(wa["current_evidence"], "provisional")
        self.assertEqual(wa["current_targets"], {})
        self.assertIsNone(wa["delivery"]["delta"])
        self.assertIsNotNone(wa["crm"]["delta"])

    def test_missing_zero_and_low_delivery_get_distinct_statuses(self):
        for row in self.current["delivery"][:2]:
            row["results"] = 0
        self.assertEqual(self.report()["current_evidence"], "zero_observed_results")
        self.assertIsNone(self.report()["delivery"]["current"]["cpa"])
        self.current["delivery"][0]["results"] = None
        self.assertEqual(self.report()["current_evidence"], "missing_results")
        self.assertIn("results", self.report()["delivery"]["missing_current_fields"])
        self.current["goals"]["compras_site"]["minimum_impressions"] = 110000
        self.assertEqual(self.report()["current_evidence"], "low_delivery")

    def test_smoke_cli_markdown_and_json(self):
        cases = (
            ("creative_qa.py", ["--manifest", "creative.json"], "Diagnóstico de criativos"),
            ("creative_matrix.py", ["--manifest", "creative-matrix.json"], "Matriz de diversidade"),
            ("fatigue_radar.py", ["--input", "fatigue-series.json"], "Radar de fadiga"),
            ("test_plan.py", ["--plan", "test-plan.json"], "A/B com uma variável"),
            ("test_eval.py", ["--input", "test-eval.json"], "Teste A/B de gancho"),
            ("weekly_report.py", ["--previous", "previous-week.json", "--current", "current-week.json"],
             "Relatório semanal de anúncios"),
        )
        for script, args, title in cases:
            with self.subTest(script=script):
                expanded = [str(EXAMPLES / arg) if arg.endswith(".json") else arg for arg in args]
                command = [sys.executable, str(ROOT / "scripts" / script), *expanded]
                md = subprocess.check_output(command, encoding="utf-8")
                self.assertIn(title, md)
                data = subprocess.check_output([*command, "--format", "json"], encoding="utf-8")
                self.assertEqual(json.loads(data)["schema_version"], 1)


if __name__ == "__main__":
    unittest.main()
