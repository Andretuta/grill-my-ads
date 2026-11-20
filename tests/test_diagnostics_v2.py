"""Comprehensive v2 unit and CLI tests for creative QA, Andromeda matrix, fatigue radar, weekly report, MDE power, and SRM test evaluation."""
from copy import deepcopy
from decimal import Decimal
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "diagnostics"
sys.path.insert(0, str(ROOT / "scripts"))

import creative_matrix
import creative_qa
import fatigue_radar
import test_eval
import test_plan
import weekly_report


def fixture(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8-sig"))


def make_png_bytes(width, height):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" + b"\x10\x20\x30" * width)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_jpeg_bytes(width, height, sof_marker=0xC0):
    # Minimal valid JPEG SOI + APP0 + SOFn + EOI
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof_payload = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    sof = bytes([0xFF, sof_marker]) + struct.pack(">H", len(sof_payload) + 2) + sof_payload
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def make_webp_vp8_bytes(width, height):
    payload = b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", width & 0x3FFF, height & 0x3FFF)
    chunk = b"VP8 " + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


def make_webp_vp8l_bytes(width, height):
    bits = ((width - 1) & 0x3FFF) | (((height - 1) & 0x3FFF) << 14)
    payload = b"\x2f" + struct.pack("<I", bits)
    chunk = b"VP8L" + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


def make_webp_vp8x_bytes(width, height):
    payload = b"\x00\x00\x00\x00" + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    chunk = b"VP8X" + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


class CreativeQAv2Tests(unittest.TestCase):
    def test_path_traversal_rejected_in_build_and_cli_exit_2(self):
        manifest = fixture("creative.json")
        manifest["concepts"][0]["videos"]["9:16"] = "../../SKILL.md"
        with patch.object(creative_qa.subprocess, "run") as ffprobe:
            with self.assertRaisesRegex(ValueError, "path traversal|diretório"):
                creative_qa.build(manifest, EXAMPLES, ffprobe="ffprobe")
        ffprobe.assert_not_called()

        with tempfile.TemporaryDirectory() as tmp:
            mpath = Path(tmp) / "bad.json"
            mpath.write_text(json.dumps(manifest), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "creative_qa.py"), "--manifest", str(mpath)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)

    def test_static_image_header_parsing_png_jpeg_webp(self):
        # Test real fixture PNG
        w, h, fmt = creative_qa.parse_image_dimensions(EXAMPLES / "sample-4x5.png")
        self.assertEqual((w, h, fmt), (1080, 1350, "png"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = [
                ("a.png", make_png_bytes(1080, 1350), (1080, 1350, "png")),
                ("b.jpg", make_jpeg_bytes(1080, 1920, 0xC0), (1080, 1920, "jpeg")),
                ("c.jpg", make_jpeg_bytes(1080, 1080, 0xC2), (1080, 1080, "jpeg")),
                ("d.webp", make_webp_vp8_bytes(1080, 1350), (1080, 1350, "webp")),
                ("e.webp", make_webp_vp8l_bytes(1080, 1920), (1080, 1920, "webp")),
                ("f.webp", make_webp_vp8x_bytes(1920, 1080), (1920, 1080, "webp")),
            ]
            for fname, blob, expected in cases:
                with self.subTest(fname=fname):
                    p = root / fname
                    p.write_bytes(blob)
                    self.assertEqual(creative_qa.parse_image_dimensions(p), expected)

            manifest = {
                "schema_version": 1,
                "concepts": [
                    {
                        "name": "Static Feed Card",
                        "placements": ["feed", "stories"],
                        "images": {"4:5": "a.png", "9:16": "e.webp"},
                        "copy": {
                            "primary": "A" * 140,
                            "headline": "B" * 45,
                            "description": "C" * 35,
                        },
                    }
                ],
            }
            report = creative_qa.build(manifest, root, lang="en")
            concept = report["concepts"][0]
            self.assertEqual(concept["placements"]["feed"]["status"], "matches_profile")
            self.assertEqual(concept["placements"]["stories"]["status"], "matches_profile")
            self.assertEqual(concept["placements"]["feed"]["asset_kind"], "image")
            # Length warnings for all 3 structured copy fields
            self.assertEqual({w["field"] for w in concept["length_warnings"]}, {"primary", "headline", "description"})

    def test_exact_official_safe_zones_and_duration_profiles_and_cosmetic_warning(self):
        manifest = fixture("creative.json")
        # Add a second concept sharing angle + format + spokesperson
        manifest["concepts"][0]["persona_or_spokesperson"] = "Fundadora"
        manifest["concepts"][0]["visual_format"] = "ugc_9x16"
        manifest["concepts"][0]["duration_profile"] = "ugc_long"
        dup = deepcopy(manifest["concepts"][0])
        dup["name"] = "Organização da bancada — mesma pessoa, só nova cor"
        manifest["concepts"].append(dup)

        probe_45s = {
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920, "sample_aspect_ratio": "1:1"},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
            "format": {"format_name": "mov,mp4", "duration": "45.0"},
        }
        with patch.object(creative_qa.subprocess, "run", return_value=subprocess.CompletedProcess(
            [], 0, stdout=json.dumps(probe_45s)
        )):
            report = creative_qa.build(manifest, EXAMPLES, ffprobe="ffprobe", lang="pt")

        c0 = report["concepts"][0]
        # 45s passes under ugc_long (20-60s)!
        self.assertEqual(c0["placements"]["reels"]["status"], "matches_profile")
        # Official Meta safe zones exact coordinates
        reels_sz = c0["placements"]["reels"]["safe_zone"]
        self.assertEqual((reels_sz["x"], reels_sz["y"], reels_sz["width"], reels_sz["height"]), (65, 269, 950, 979))
        self.assertEqual((reels_sz["top_pct"], reels_sz["bottom_pct"], reels_sz["side_pct"]), (14, 35, 6))
        self.assertIn("inferior direito", reels_sz["extra_warning"])
        feed_sz = c0["placements"]["feed"]["safe_zone"]
        self.assertEqual(feed_sz["profile_grid_safe_box"], {"x": 34, "y": 60, "width": 1012, "height": 1230})
        # Cosmetic iteration detected
        self.assertEqual(len(report["diversity_warnings"]), 1)
        self.assertEqual(report["diversity_warnings"][0]["code"], "possible_cosmetic_iteration")
        # Localized Portuguese lint hint
        hint = c0["text"]["captions"]["findings"][0]["hint"]
        self.assertIn("urgência", hint.lower())


class CreativeMatrixTests(unittest.TestCase):
    def test_healthy_matrix_fixture(self):
        report = creative_matrix.analyze(fixture("creative-matrix.json"))
        self.assertEqual(report["status"], "healthy")
        self.assertEqual(report["diversity_score"], 100.0)
        self.assertEqual(report["cosmetic_overlaps"], [])
        self.assertFalse(report["budget_signal"]["over_fragmented"])

    def test_detects_cosmetic_overlap_tofu_gap_and_budget_fragmentation(self):
        manifest = {
            "schema_version": 1,
            "campaign": {
                "audience_type": "broad",
                "currency": "BRL",
                "daily_budget": "30.00",
                "target_cpa": "80.00",
                "evaluation_days": 7,
            },
            "concepts": [
                {
                    "name": "C1", "awareness": "product_aware", "motivator": "save_money",
                    "angle": "desconto 20%", "format": "static_4x5", "hook_type": "offer_shock",
                    "persona": "comprador", "offer_lever": "discount",
                },
                {
                    "name": "C2", "awareness": "product_aware", "motivator": "save_money",
                    "angle": "desconto 20%", "format": "static_4x5", "hook_type": "offer_shock",
                    "persona": "comprador", "offer_lever": "guarantee",
                },
                {
                    "name": "C3", "awareness": "product_aware", "motivator": "save_money",
                    "angle": "frete gratis", "format": "static_4x5", "hook_type": "offer_shock",
                    "persona": "comprador",
                },
            ],
        }
        report = creative_matrix.analyze(manifest, lang="en")
        codes = {issue["code"] for issue in report["issues"]}
        self.assertIn("false_diversification", codes)
        self.assertIn("funnel_gap_missing_tofu", codes)
        self.assertIn("narrow_awareness_coverage", codes)
        self.assertIn("mono_format_portfolio", codes)
        self.assertIn("budget_over_fragmentation", codes)
        self.assertEqual(report["budget_signal"]["recommended_max_concepts"], 1)


class FatigueRadarTests(unittest.TestCase):
    def test_all_five_classifications_on_fixture(self):
        report = fatigue_radar.analyze(fixture("fatigue-series.json"))
        by_id = {ad["ad_id"]: ad for ad in report["ads"]}
        self.assertEqual(by_id["301"]["status"], "healthy")
        self.assertEqual(by_id["302"]["status"], "creative_fatigue")
        self.assertEqual(by_id["303"]["status"], "auction_inflation")
        self.assertEqual(by_id["304"]["status"], "landing_or_checkout_leak")
        self.assertEqual(by_id["305"]["status"], "insufficient_signal")
        self.assertEqual(report["summary_counts"], {
            "healthy": 1, "creative_fatigue": 1, "auction_inflation": 1,
            "landing_or_checkout_leak": 1, "insufficient_signal": 1,
        })

    def test_pure_metric_fatigue_without_native_flag_and_early_warning(self):
        data = fixture("fatigue-series.json")
        # Remove native flag on 302 — still creative_fatigue from frequency + hook/CTR drop
        data["ads"][1]["delivery_fatigue_status"] = None
        # Add Creative Limited on healthy 301
        data["ads"][0]["delivery_fatigue_status"] = "Creative Limited"
        report = fatigue_radar.analyze(data, lang="en")
        by_id = {ad["ad_id"]: ad for ad in report["ads"]}
        self.assertEqual(by_id["302"]["status"], "creative_fatigue")
        self.assertEqual(by_id["301"]["status"], "healthy")
        self.assertIn("Creative Limited", by_id["301"]["reasons"][0])


class WeeklyReportv2Tests(unittest.TestCase):
    def test_breakdown_mismatch_adds_explicit_issue_and_suppresses_deltas(self):
        prev = fixture("previous-week.json")
        curr = fixture("current-week.json")
        prev["breakdown"] = "none"
        prev["delivery"] = [
            {"goal": "compras_site", "spend": 2000, "impressions": 100000, "link_clicks": 1000,
             "results": 40, "attributed_revenue": 10000},
        ]
        report = weekly_report.build(prev, curr)
        self.assertTrue(any("breakdown" in msg for msg in report["delivery_comparison_issues"]))
        self.assertIsNone(report["goals"]["compras_site"]["delivery"]["delta"])
        # Observed totals still preserved
        self.assertEqual(report["goals"]["compras_site"]["delivery"]["current"]["results"], 40)

    def test_video_funnel_rates_native_fatigue_and_2026_attribution_break(self):
        prev = fixture("previous-week.json")
        curr = fixture("current-week.json")
        # Cross 2026-03-01 attribution break!
        prev["start"], prev["end"] = "2026-02-23", "2026-03-01"
        curr["start"], curr["end"] = "2026-03-02", "2026-03-08"
        prev["captured_at"] = "2026-03-10T12:00:00-03:00"
        curr["captured_at"] = "2026-03-18T12:00:00-03:00"
        prev["crm"] = None
        curr["crm"] = None
        prev["changes"] = []
        curr["changes"] = []

        # Add video + funnel + native fatigue metrics
        prev["delivery"][0].update({"landing_page_views": 400, "video_3s_views": 12000, "thruplays": 3600})
        prev["delivery"][1].update({"landing_page_views": 400, "video_3s_views": 8000, "thruplays": 2400})
        curr["delivery"][0].update({
            "landing_page_views": 700, "video_3s_views": 18000, "thruplays": 4500,
            "delivery_fatigue_status": "Creative Fatigue",
        })
        curr["delivery"][1].update({"landing_page_views": 80, "video_3s_views": 5000, "thruplays": 1000})

        report = weekly_report.build(prev, curr)
        sales = report["goals"]["compras_site"]
        # Recomputed from sums: (18000+5000)/(75000+25000) = 0.23; (4500+1000)/23000
        self.assertEqual(sales["delivery"]["current"]["hook_rate"], Decimal("0.23"))
        self.assertEqual(sales["delivery"]["current"]["hold_rate"], Decimal(5500) / Decimal(23000))
        self.assertEqual(sales["delivery"]["current"]["lpv_rate"], Decimal(780) / Decimal(1000))
        self.assertTrue(sales["attribution_warnings"])
        self.assertTrue(any("2026-03-01" in w for w in sales["attribution_warnings"]))
        self.assertEqual(sales["fatigue_flags"][0]["status"], "Creative Fatigue")
        self.assertTrue(any("Creative Fatigue" in a for a in sales["actions_for_review"]))


class TestPlanv2Tests(unittest.TestCase):
    def test_mde_accuracy_vs_textbook_quantiles_and_high_mde_warning(self):
        # Verify inverse normal against textbook z-quantiles
        self.assertAlmostEqual(test_plan.normal_ppf(0.975), 1.9599639845, places=7)
        self.assertAlmostEqual(test_plan.normal_ppf(0.80), 0.8416212335, places=7)

        # Textbook check: p0=0.05, n=10000, alpha=0.05, power=0.80 -> exact two-proportion MDE ~0.00898 (17.96% rel)
        mde = test_plan.solve_two_proportion_mde(0.05, 10000, alpha=0.05, power=0.80)
        # Verify by plugging mde_absolute back into z-test power equation (<0.5% accuracy!)
        p0 = 0.05
        p1 = p0 + mde["mde_absolute"]
        pbar = 0.5 * (p0 + p1)
        z_a = 1.9599639845
        z_b = 0.8416212335
        lhs = mde["mde_absolute"]
        rhs = z_a * math.sqrt(2 * pbar * (1 - pbar) / 10000) + z_b * math.sqrt((p0 * (1 - p0) + p1 * (1 - p1)) / 10000)
        self.assertLess(abs(lhs - rhs) / rhs, 0.005)
        self.assertAlmostEqual(mde["mde_relative"], 0.1796, delta=0.005)

        # High MDE warning when sample is small
        plan = fixture("test-plan.json")
        plan["forecast"]["baseline_rate"] = 0.03
        plan["forecast"]["expected_visitors_or_impressions_per_arm"] = 1000
        report = test_plan.build(plan)
        self.assertTrue(report["forecast"]["power_estimated"])
        self.assertGreater(report["forecast"]["power_analysis"]["mde_relative"], 0.30)
        self.assertTrue(any("MDE" in issue for issue in report["issues"]))

    def test_rejects_invalid_timezone_and_zero_budget(self):
        plan = fixture("test-plan.json")
        plan["window"]["timezone"] = "Mars/Olympus_Mons"
        with self.assertRaisesRegex(ValueError, "timezone"):
            test_plan.build(plan)

        plan2 = fixture("test-plan.json")
        plan2["budget"]["planned_total"] = "0"
        with self.assertRaisesRegex(ValueError, "maior que zero"):
            test_plan.build(plan2)

    def test_sme_vs_enterprise_incrementality_warning(self):
        plan = fixture("test-plan.json")
        plan["type"] = "incrementality"
        plan["primary_metric"]["source_kind"] = "business"
        plan["assignment"]["holdout"] = "10% holdout group"
        # Fixture has 2 arms * 2.4/day * 7d = 33.6 conv/week (< 100 -> SME warning)
        report = test_plan.build(plan)
        self.assertEqual(report["incrementality_eligibility"]["tier"], "sme_low_volume")
        self.assertTrue(any("100/semana" in issue for issue in report["issues"]))

        # Enterprise volume >= 100/week -> no SME warning
        for arm in plan["forecast"]["events_per_day_by_arm"].values():
            arm["low"], arm["high"] = 15, 20
        ent = test_plan.build(plan)
        self.assertEqual(ent["incrementality_eligibility"]["tier"], "enterprise_eligible")
        self.assertFalse(any("100/semana" in issue for issue in ent["issues"]))


class TestEvalTests(unittest.TestCase):
    def test_clean_winner_fixture_and_95_ci_accuracy(self):
        report = test_eval.evaluate(fixture("test-eval.json"))
        self.assertEqual(report["overall_verdict"], "winner")
        self.assertFalse(report["srm"]["srm_detected"])
        self.assertTrue(report["maturity"]["mature"])
        v = report["variants"][0]
        self.assertEqual(v["verdict"], "winner")
        # Control 75/2500 = 0.03, Variant 106/2520 = 0.042063 -> diff = +0.012063, Wald SE = 0.00525 -> 95% CI ~ [0.0018, 0.0224]
        self.assertAlmostEqual(v["absolute_lift"], 0.012063, places=5)
        self.assertGreater(v["ci_95_absolute"][0], 0.001)
        self.assertLess(v["ci_95_absolute"][0], 0.0025)
        self.assertGreater(v["ci_95_absolute"][1], 0.0215)
        self.assertLess(v["ci_95_absolute"][1], 0.0235)
        self.assertLess(v["p_value"], 0.025)

    def test_srm_60_40_detected_and_blocks_winner(self):
        data = fixture("test-eval.json")
        data["control"]["assigned_or_exposed"] = 1200
        data["control"]["conversions"] = 36
        data["variants"][0]["assigned_or_exposed"] = 800
        data["variants"][0]["conversions"] = 80  # huge apparent lift, MUST still be blocked by SRM!
        report = test_eval.evaluate(data)
        self.assertTrue(report["srm"]["srm_detected"])
        self.assertAlmostEqual(report["srm"]["chi2"], 80.0, places=4)
        self.assertLess(report["srm"]["p_value"], 1e-15)
        self.assertEqual(report["overall_verdict"], "srm_detected")
        self.assertEqual(report["variants"][0]["verdict"], "srm_detected")

    def test_chi2_sf_general_df_and_immature_readout(self):
        # Textbook chi2 critical value for df=3, alpha=0.05 is 7.814728
        self.assertAlmostEqual(test_eval.chi2_sf(7.814728, 3), 0.05, delta=0.0005)
        self.assertAlmostEqual(test_eval.chi2_sf(5.991465, 2), 0.05, delta=0.0005)

        data = fixture("test-eval.json")
        data["captured_at"] = "2026-11-22T18:00:00-03:00"  # before 2026-11-23
        report = test_eval.evaluate(data, lang="en")
        self.assertFalse(report["maturity"]["mature"])
        self.assertEqual(report["overall_verdict"], "immature")
        self.assertEqual(report["variants"][0]["verdict"], "immature")

    def test_cli_smoke_new_scripts_md_json_pt_en(self):
        cases = (
            ("creative_matrix.py", ["--manifest", str(EXAMPLES / "creative-matrix.json")], "Matriz de diversidade", "Creative Diversity Matrix"),
            ("fatigue_radar.py", ["--input", str(EXAMPLES / "fatigue-series.json")], "Radar de fadiga", "Creative Fatigue"),
            ("fatigue_radar.py", ["--series", str(EXAMPLES / "fatigue-series.json")], "Radar de fadiga", "Creative Fatigue"),
            ("test_eval.py", ["--input", str(EXAMPLES / "test-eval.json")], "vencedor", "winner"),
            ("test_eval.py", ["--results", str(EXAMPLES / "test-eval.json")], "vencedor", "winner"),
        )
        for script, args, pt_marker, en_marker in cases:
            with self.subTest(script=script):
                base = [sys.executable, str(ROOT / "scripts" / script), *args]
                pt_md = subprocess.check_output(base, encoding="utf-8")
                self.assertIn(pt_marker, pt_md)
                en_md = subprocess.check_output([*base, "--lang", "en"], encoding="utf-8")
                self.assertIn(en_marker, en_md)
                raw_json = subprocess.check_output([*base, "--format", "json"], encoding="utf-8")
                parsed = json.loads(raw_json)
                self.assertEqual(parsed["schema_version"], 1)


if __name__ == "__main__":
    unittest.main()
