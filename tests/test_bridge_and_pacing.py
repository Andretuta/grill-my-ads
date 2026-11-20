"""Tests for _cli.py, meta_export_bridge.py (V2-02), and budget_pacing.py / unit_economics BR (V2-08)."""

import csv
from datetime import date
from decimal import Decimal
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "examples" / "roi" / "bridge"
sys.path.insert(0, str(ROOT / "scripts"))

import _cli
import budget_pacing
import meta_export_bridge


def run_cli(*args):
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


class SharedCliHelpers(unittest.TestCase):
    def test_parse_iso_datetime_python39_formats_and_rejects_naive(self):
        dt_z = _cli.parse_iso_datetime("2026-11-15T12:00:00z")
        self.assertEqual(dt_z.utcoffset().total_seconds(), 0)
        dt_graph = _cli.parse_iso_datetime("2026-11-15T12:00:00-0300")
        self.assertEqual(dt_graph.utcoffset().total_seconds(), -10800)
        dt_frac = _cli.parse_iso_datetime("2026-11-15T12:00:00.5+05:30")
        self.assertEqual(dt_frac.microsecond, 500000)
        dt_nano = _cli.parse_iso_datetime("2026-11-15T12:00:00.123456789Z")
        self.assertEqual(dt_nano.microsecond, 123456)
        with self.assertRaises(ValueError):
            _cli.parse_iso_datetime("2026-11-15T12:00:00")

    def test_local_date_timezone_conversion_and_invalid_tz(self):
        d, warn = _cli.local_date_with_warning("2026-11-16T01:00:00Z", "-03:00")
        self.assertEqual(d, date(2026, 11, 15))
        self.assertIsNone(warn)
        with self.assertRaises(ValueError):
            _cli.local_date_with_warning("2026-11-16T01:00:00Z", "Mars/Olympus_Mons")

    def test_mature_after_and_attribution_breaks(self):
        self.assertEqual(_cli.mature_after(date(2026, 11, 7), 7), date(2026, 11, 15))
        self.assertEqual(_cli.mature_after("2026-11-08", 7), date(2026, 11, 16))
        warnings = _cli.check_attribution_window("28d_view", "2026-01-01", "2026-03-10")
        self.assertEqual(len(warnings), 3)
        self.assertEqual(_cli.check_attribution_window("1d_engage_through", "2026-04-01", "2026-04-07"), [])

    def test_is_public_host(self):
        for good in ("example.com", "loja.example", "sub.dominio.com.br", "8.8.8.8"):
            self.assertTrue(_cli.is_public_host(good), good)
        for bad in ("localhost", "foo.localhost", "printer.local", "api.internal",
                    "127.0.0.1", "10.1.2.3", "192.168.1.1", "169.254.169.254",
                    "100.64.0.1", "::1", "[::1]", "bad..com", "singlelabel"):
            self.assertFalse(_cli.is_public_host(bad), bad)


class ExportBridgeTests(unittest.TestCase):
    def test_inspect_csv_detects_bom_semicolon_currency_dash_and_rollup(self):
        info = meta_export_bridge.inspect_csv(BRIDGE / "meta-ads-ptbr.csv")
        self.assertTrue(info["has_bom"])
        self.assertEqual(info["delimiter"], ";")
        self.assertEqual(info["decimal"], ",")
        self.assertEqual(info["suggested_preset"], "meta-ads-ptbr")
        self.assertIn("R$", info["detected_currency_symbols"])
        self.assertEqual(info["dash_placeholder_lines"], [4])
        self.assertEqual(info["rollup_lines"], [5])
        self.assertEqual(info["scientific_id_lines"], [])

    def test_all_six_real_shape_presets_normalize_in_one_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            cases = [
                ("meta-ads-ptbr", "meta-ads-ptbr.csv", ["--skip-rollup-rows"], 3),
                ("meta-ads-en", "meta-ads-en.csv", ["--skip-rollup-rows", "--currency", "USD", "--timezone", "UTC"], 2),
                ("hotmart", "hotmart-sales.csv", ["--account-id", "009876"], 3),
                ("kiwify", "kiwify-sales.csv", ["--account-id", "009876"], 2),
                ("shopify", "shopify-orders.csv", ["--account-id", "004567", "--currency", "USD", "--timezone", "UTC"], 2),
                ("kommo", "kommo-deals.csv", ["--account-id", "009876", "--stage", "Venda ganha"], 2),
            ]
            for preset, filename, extra, expected_rows in cases:
                with self.subTest(preset=preset):
                    csv_out = out / f"{preset}.csv"
                    diag_out = out / f"{preset}-diag.json"
                    completed = run_cli(
                        "scripts/meta_export_bridge.py",
                        "--preset", preset,
                        "--input", str(BRIDGE / filename),
                        "--output", str(csv_out),
                        "--diagnostics", str(diag_out),
                        "--period-start", "2026-11-01",
                        "--period-end", "2026-11-07",
                        "--extracted-at", "2026-11-16T12:00:00-03:00",
                        *extra,
                    )
                    self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
                    diag = json.loads(diag_out.read_text(encoding="utf-8"))
                    self.assertEqual(diag["rejected_lines"], [])
                    self.assertEqual(diag["accepted_rows"], expected_rows)
                    with csv_out.open(encoding="utf-8", newline="") as handle:
                        rows = list(csv.DictReader(handle))
                    self.assertEqual(len(rows), expected_rows)

            # Audit trail check: rollup row logged with meta_summary_row
            ptbr_diag = json.loads((out / "meta-ads-ptbr-diag.json").read_text(encoding="utf-8"))
            self.assertTrue(any(d.get("reason") == "meta_summary_row" for d in ptbr_diag["diagnostics"]))

            # End-to-end join: Meta PT-BR + Hotmart into roi.py with BR 2026 tax-base total
            roi_run = run_cli(
                "scripts/roi.py", "report",
                "--meta", str(out / "meta-ads-ptbr.csv"),
                "--biz", str(out / "hotmart.csv"),
                "--tax", "0.1215",
                "--tax-base", "total",
                "--margin", "0.70",
                "--lag-days", "7",
                "--min-days", "7",
                "--min-results", "2",
                "--min-coverage", "0.60",
                "--min-zero-spend", "100",
            )
            self.assertEqual(roi_run.returncode, 0, roi_run.stdout + roi_run.stderr)
            self.assertIn("12.15% of total", roi_run.stdout)
            self.assertIn("unattributed: 1 row(s)", roi_run.stdout)

    def test_scientific_notation_id_fails_with_exit_2_and_actionable_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_csv = root / "bad-hotmart.csv"
            bad_csv.write_text(
                "Status da Transação;Origem de Checkout (SRC);Valor de Compra\n"
                "Aprovado;1,20215E+17;R$ 497,00\n",
                encoding="utf-8-sig",
            )
            out_csv = root / "out.csv"
            diag = root / "diag.json"
            completed = run_cli(
                "scripts/meta_export_bridge.py",
                "--preset", "hotmart",
                "--input", str(bad_csv),
                "--output", str(out_csv),
                "--diagnostics", str(diag),
                "--account-id", "009876",
                "--period-start", "2026-11-01",
                "--period-end", "2026-11-07",
                "--extracted-at", "2026-11-16T12:00:00-03:00",
            )
            self.assertEqual(completed.returncode, 2)
            self.assertFalse(out_csv.exists())
            payload = json.loads(diag.read_text(encoding="utf-8"))
            self.assertEqual(payload["rejected_lines"], [2])
            self.assertIn("scientific notation", payload["diagnostics"][0]["message"])

    def test_custom_ad_id_regex_and_delimiter_extraction(self):
        self.assertEqual(meta_export_bridge.extract_ad_id("camp|adset|00991", ad_id_delimiter="|", ad_id_index=2), "00991")
        self.assertEqual(meta_export_bridge.extract_ad_id("src_x_ID778899_v2", ad_id_regex=r"ID(\d+)"), "778899")


class BudgetPacingTests(unittest.TestCase):
    def test_overshoot_risk_standard_and_budget_sharing_and_pix_recharge(self):
        report = budget_pacing.analyze_pacing({
            "currency": "BRL",
            "as_of": "2026-11-26",
            "spend_to_date": "4900.00",
            "days_elapsed": 26,
            "total_days": 30,
            "target_total": "6000.00",
            "daily_budget": "250.00",
            "budget_sharing": False,
            "prepaid_balance": "450.00",
            "daily_tax_rate": "0.1215",
            "tax_base": "total",
            "safety_buffer_days": 2,
        })
        exp = report["meta_exposure"]
        self.assertEqual(exp["max_single_day_spend"], Decimal("437.50"))
        self.assertEqual(exp["weekly_cap"], Decimal("1750.00"))
        self.assertEqual(exp["max_total_exposure"], Decimal("6650.00"))
        self.assertTrue(exp["ceiling_overshoot_risk"])
        self.assertEqual(exp["max_overshoot_amount"], Decimal("650.00"))

        pre = report["prepaid"]
        self.assertEqual(pre["critical_recharge_date"], "2026-11-26")
        self.assertEqual(pre["top_up_media_needed"], Decimal("550.00"))
        self.assertEqual(pre["top_up_gross_deposit_needed"], Decimal("626.07"))

        # Budget sharing raises multipliers to 2.10x/day and 8.4x/week
        shared = budget_pacing.analyze_pacing({
            "currency": "BRL",
            "spend_to_date": "0",
            "days_elapsed": 0,
            "total_days": 7,
            "target_total": "700",
            "daily_budget": "100",
            "budget_sharing": True,
        })
        self.assertEqual(shared["meta_exposure"]["max_single_day_spend"], Decimal("210.00"))
        self.assertEqual(shared["meta_exposure"]["weekly_cap"], Decimal("840.00"))
        self.assertTrue(shared["meta_exposure"]["ceiling_overshoot_risk"])

    def test_pacing_and_unit_economics_br_fixtures_cli_smoke(self):
        r_pace = run_cli("scripts/budget_pacing.py", "--input", "examples/roi/pacing.json", "--format", "json")
        self.assertEqual(r_pace.returncode, 0, r_pace.stderr)
        pace_json = json.loads(r_pace.stdout)
        self.assertEqual(pace_json["schema_version"], 1)
        self.assertTrue(pace_json["meta_exposure"]["ceiling_overshoot_risk"])

        r_ue = run_cli("scripts/unit_economics.py", "examples/roi/unit-economics-br.json", "--format", "json")
        self.assertEqual(r_ue.returncode, 0, r_ue.stderr)
        ue_json = json.loads(r_ue.stdout)
        self.assertEqual(ue_json["schema_version"], 1)
        self.assertEqual(ue_json["first_payment"]["max_cpa_billed"], "114.72")
        self.assertEqual(ue_json["first_payment"]["max_cpa_media"], "100.78")


if __name__ == "__main__":
    unittest.main()
