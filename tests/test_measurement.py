"""Regression coverage for local measurement, evidence gates and Decimal billing."""

import csv
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import audit_score
import budget
import normalize_csv
import roi
import unit_economics


REPORT = {
    "source": "fixture", "currency": "BRL", "period_start": "2026-11-01", "period_end": "2026-11-07",
    "timezone": "America/Sao_Paulo", "event": "purchase", "attribution_window": "7d_click",
    "extracted_at": "2026-11-15T12:00:00-03:00", "granularity": "summary",
}
RULES = {
    "margin": "0.5", "tax": "0", "lag_days": 7, "min_days": 7, "min_results": 5,
    "min_coverage": "1", "min_zero_spend": 100,
}


def meta(ad="001", name="Offer", spend="150", **changes):
    return {**REPORT, "source": "Meta fixture", "account_id": "act_00123", "ad_id": ad, "ad_name": name,
            "spend": spend, "spend_basis": "media_exclusive", "meta_results": "11", **changes}


def biz(ad="001", results="10", revenue="500", **changes):
    return {**REPORT, "source": "CRM fixture", "account_id": "00123", "ad_id": ad,
            "results": results, "revenue": revenue, **changes}


def daily(date):
    return {"granularity": "daily", "row_start": date, "row_end": date}


def breakdown(date, dimension, value):
    return {"granularity": "breakdown", "row_start": date, "row_end": date,
            "breakdown_dimension": dimension, "breakdown_value": value}


class ROI(unittest.TestCase):
    def test_spend_segments_join_to_one_result_for_renamed_ad(self):
        report = roi.measure(
            [meta(name="Old", spend="100", **daily("2026-11-01")),
             meta(name="Renamed", spend="50", **daily("2026-11-02"))],
            [biz()], **RULES,
        )
        self.assertEqual(len(report["rows"]), 1)
        row = report["rows"][0]
        self.assertEqual((row["key"], row["results"], row["revenue"], row["cpa"]),
                         (("00123", "001"), 10, 500, 15))
        self.assertEqual(roi.fmt(row["roas"], x=True), "3.33x")
        self.assertEqual(report["totals"]["results"], 10)
        self.assertEqual(report["totals"]["revenue"], 500)

    def test_homonyms_are_distinct_by_account_and_ambiguous_without_id(self):
        meta_rows = [meta(), meta(account_id="1123")]
        report = roi.measure(meta_rows, [biz(), biz(account_id="1123")], **RULES)
        self.assertEqual([row["results"] for row in report["rows"]], [10, 10])
        self.assertEqual(report["coverage"]["ads"], 2)
        legacy = roi.measure(meta_rows, [{"key": "Offer", "results": "10"}], **RULES)
        self.assertEqual(legacy["business_gaps"][0]["reason"], "ambiguous_name")
        self.assertEqual(legacy["coverage"]["ads"], 0)

    def test_duplicate_rows_or_overlapping_scopes_are_rejected(self):
        day = meta(**daily("2026-11-01"))
        for rows in ([meta(), meta()], [day, day], [meta(), day]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "duplicate|mixed"):
                roi.measure(rows, [biz()], **RULES)
        with self.assertRaisesRegex(ValueError, "mixed breakdown dimensions"):
            roi.measure([meta(**breakdown("2026-11-01", "placement", "feed")),
                         meta(**breakdown("2026-11-01", "device", "mobile"))], [biz()], **RULES)
        with self.assertRaisesRegex(ValueError, "ambiguous key"):
            roi.measure([{"ad_name": "A", "spend": 10}, {"ad_name": "A", "spend": 5}], [])

    def test_zero_missing_lag_and_small_sample_have_different_states(self):
        missing = roi.measure([meta()], [], **RULES)
        self.assertIsNone(missing["rows"][0]["results"])
        self.assertEqual(missing["rows"][0]["state"], "missing")
        zero = roi.measure([meta()], [biz(results="0", revenue="0")], **RULES)
        self.assertEqual(zero["rows"][0]["state"], "zero")
        self.assertEqual(zero["rows"][0]["verdict"], "CUT/FIX (confirmed zero)")
        lag = roi.measure([meta()], [biz(results="0", revenue="0", extracted_at="2026-11-08T12:00:00-03:00")],
                          **RULES)
        self.assertEqual(lag["rows"][0]["state"], "delayed")
        self.assertEqual(lag["rows"][0]["verdict"], "HOLD (conversion lag)")
        single = roi.measure([meta(spend="4")], [biz(results="1", revenue="20")], **RULES)
        self.assertEqual(single["rows"][0]["state"], "small_sample")
        self.assertEqual(single["rows"][0]["verdict"], "HOLD (small or unspecified sample)")
        low_cost = roi.measure([meta(spend="20")], [biz(results="0", revenue="0")], **RULES)
        self.assertIn("HOLD", low_cost["rows"][0]["verdict"])

    def test_unified_full_calendar_day_lag_and_timezone_conversion(self):
        # period_end=2026-11-07, lag_days=7 -> mature_after=2026-11-15
        # 2026-11-14T23:55-03:00 is still delayed (only 6 full calendar days elapsed after Nov 7)
        too_early = roi.measure(
            [meta(timezone="-03:00", extracted_at="2026-11-14T23:55:00-03:00")],
            [biz(timezone="-03:00", extracted_at="2026-11-14T23:55:00-03:00")],
            **RULES,
        )
        self.assertEqual(too_early["rows"][0]["state"], "delayed")
        # 2026-11-15T01:30:00Z in -03:00 is 2026-11-14 22:30 -> still delayed!
        utc_night = roi.measure(
            [meta(timezone="-03:00", extracted_at="2026-11-15T01:30:00Z")],
            [biz(timezone="-03:00", extracted_at="2026-11-15T01:30:00Z")],
            **RULES,
        )
        self.assertEqual(utc_night["rows"][0]["state"], "delayed")
        # 2026-11-15T03:05:00Z in -03:00 is 2026-11-15 00:05 -> mature!
        utc_mature = roi.measure(
            [meta(timezone="-03:00", extracted_at="2026-11-15T03:05:00Z")],
            [biz(timezone="-03:00", extracted_at="2026-11-15T03:05:00Z")],
            **RULES,
        )
        self.assertEqual(utc_mature["rows"][0]["state"], "observed")
        self.assertEqual(utc_mature["rows"][0]["verdict"], "SCALE")

    def test_sparse_daily_business_cannot_prove_zero_for_window(self):
        report = roi.measure([meta()], [biz(results="0", revenue="0", **daily("2026-11-01"))], **RULES)
        self.assertEqual(report["rows"][0]["state"], "missing")
        self.assertEqual(report["meta_gaps"], ["00123/001"])

    def test_coverage_exposes_unattributed_and_business_without_meta(self):
        rows = [meta(), meta(ad="002", spend="50")]
        transactions = [biz(), biz(ad="", account_id="", results="3"), biz(ad="003", results="4")]
        report = roi.measure(rows, transactions, **RULES)
        self.assertEqual((report["coverage"]["ad_share"], report["coverage"]["spend_share"]),
                         (Decimal("0.5"), Decimal("0.75")))
        self.assertEqual(report["meta_gaps"], ["00123/002"])
        self.assertEqual([row["reason"] for row in report["business_gaps"]], ["unattributed", "unmatched_key"])
        self.assertIsNone(report["totals"]["cpa"])
        self.assertIn("unverified join coverage", report["rows"][0]["verdict"])

    def test_bidirectional_coverage_unlocks_verdicts_when_above_min_coverage(self):
        # 95 matched results + 5 unattributed = 95% business result coverage
        meta_rows = [meta(ad="001", spend="500"), meta(ad="002", spend="500")]
        biz_rows = [
            biz(ad="001", results="50", revenue="2500"),
            biz(ad="002", results="45", revenue="2250"),
            biz(ad="", account_id="", results="5", revenue="250"),
        ]
        # At min_coverage=0.9, 95% >= 90% -> verdicts emit normally while unattributed row stays visible!
        relaxed = roi.measure(meta_rows, biz_rows, **{**RULES, "min_coverage": "0.9"})
        self.assertEqual(relaxed["coverage"]["biz_result_share"], Decimal("0.95"))
        self.assertEqual(relaxed["rows"][0]["verdict"], "SCALE")
        self.assertEqual(relaxed["rows"][1]["verdict"], "SCALE")
        self.assertEqual(len(relaxed["business_gaps"]), 1)
        self.assertEqual(relaxed["business_gaps"][0]["reason"], "unattributed")
        # At min_coverage=1.0, 95% < 100% -> HOLD
        strict = roi.measure(meta_rows, biz_rows, **{**RULES, "min_coverage": "1"})
        self.assertEqual(strict["rows"][0]["verdict"], "HOLD (unverified join coverage)")
        self.assertIsNone(strict["totals"]["cpa"])

    def test_attribution_2026_warnings_emitted(self):
        report = roi.measure(
            [meta(period_start="2026-02-20", period_end="2026-03-05",
                  attribution_window="7d_view", extracted_at="2026-03-15T12:00:00-03:00")],
            [biz(period_start="2026-02-20", period_end="2026-03-05",
                 attribution_window="7d_view", extracted_at="2026-03-15T12:00:00-03:00")],
            **RULES,
        )
        joined = " ".join(report["warnings"])
        self.assertIn("2026-01-12", joined)
        self.assertIn("2026-03-01", joined)

    def test_period_currency_and_method_mismatches_are_rejected(self):
        for column, value in (("currency", "USD"), ("period_start", "2026-11-02"),
                              ("event", "lead"), ("attribution_window", "1d_click")):
            with self.subTest(column=column), self.assertRaisesRegex(ValueError, column):
                roi.measure([meta()], [biz(**{column: value})])
        with self.assertRaisesRegex(ValueError, "as_of"):
            roi.measure([meta()], [biz()], as_of="2026-11-12")

    def test_numeric_validation_and_optional_metrics(self):
        for key, value in (("spend", "-1"), ("spend", "nan"), ("meta_results", "inf")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                roi.measure([meta(**{key: value})], [biz()])
        for key, value in (("revenue", "-1"), ("results", "0.5"), ("retained", "11")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                roi.measure([meta()], [biz(**{key: value})])
        self.assertIsNone(roi.measure([meta()], [biz()], total_revenue=500)["mer"])
        self.assertEqual(roi.measure([meta()], [biz()], total_revenue=500, total_marketing_spend=200)["mer"],
                         Decimal("2.5"))
        self.assertIsNone(roi.measure([meta()], [biz(revenue="")])["rows"][0]["roas"])

    def test_inclusive_amount_is_not_grossed_up_again(self):
        report = roi.measure([meta(spend_basis="inclusive", spend="100")], [biz()],
                             tax="0.1215", tax_base="total")
        row = report["rows"][0]
        self.assertEqual(row["cost"], 100)
        self.assertEqual(roi.fmt(row["media"]), "87.85")
        with self.assertRaisesRegex(ValueError, "spend_basis"):
            roi.measure([meta(spend_basis="inclusive")], [biz()], tax="0.1215", billing="media_exclusive")

    def test_legacy_name_remains_available_without_action(self):
        rows, totals, breakeven, gaps = roi.build(
            [{"ad_name": "A", "spend": "R$ 1.000,00"}],
            [{"key": "A", "results": 10, "revenue": "4.000,00"}], margin=0.5)
        self.assertEqual((rows[0]["cpa"], totals["roas"], breakeven, gaps), (100, 4, 2, []))
        self.assertIn("HOLD", rows[0]["verdict"])


class CSVNormalization(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source = self.root / "source.csv"
        self.mapping = {
            "columns": {"account_id": "Conta", "ad_id": "Anúncio", "spend": "Valor", "currency": "Moeda"},
            "constants": {name: value for name, value in REPORT.items() if name != "currency"},
        }

    def write(self, contents):
        self.source.write_text(contents, encoding="utf-8-sig")

    def test_bom_semicolon_brazilian_decimal_and_text_ids(self):
        self.write("Conta;Anúncio;Valor;Moeda\nact_001234567890123456789;00000000123;1.234,56;BRL\n")
        rows, report = normalize_csv.normalize(self.source, "meta", self.mapping)
        self.assertEqual(report["diagnostics"], [])
        self.assertEqual(rows[0]["account_id"], "001234567890123456789")
        self.assertEqual(rows[0]["ad_id"], "00000000123")
        self.assertEqual(rows[0]["spend"], "1234.56")

    def test_currency_symbols_dash_tsv_rollup_and_scientific_id_error(self):
        # TSV with currency symbol, dash placeholder, Meta Graph API -0300 timestamp, and rollup row
        mapping = {
            "columns": {"account_id": "Conta", "ad_id": "Anúncio", "ad_name": "Nome",
                        "spend": "Valor", "meta_results": "Res"},
            "constants": {**REPORT, "extracted_at": "2026-11-15T12:00:00-0300"},
        }
        self.write(
            "Conta\tAnúncio\tNome\tValor\tRes\n"
            "act_001\t100\tAd1\tR$ 1.250,00\t-\n"
            "\t\tTotal\tR$ 1.250,00\t0\n"
        )
        rows, report = normalize_csv.normalize(self.source, "meta", mapping, skip_rollup_rows=True)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["spend"], "1250.00")
        self.assertEqual(rows[0]["meta_results"], "")
        self.assertEqual(report["rejected_lines"], [])
        self.assertTrue(any(d.get("reason") == "meta_summary_row" and d["line"] == 3 for d in report["diagnostics"]))

        # Excel scientific-notation corrupted ad_id rejected with actionable error
        self.write("Conta;Anúncio;Valor;Moeda\n001;1,20215E+17;100,00;BRL\n")
        rows_bad, report_bad = normalize_csv.normalize(self.source, "meta", self.mapping)
        self.assertEqual(rows_bad, [])
        self.assertEqual(report_bad["rejected_lines"], [2])
        self.assertIn("scientific notation", report_bad["diagnostics"][0]["message"])

    def test_bad_number_duplicate_currency_and_row_width_have_exact_lines(self):
        self.write("Conta;Anúncio;Valor;Moeda\n001;100;1.234,56;BRL\n001;100;200;BRL\n"
                   "001;200;200;USD\n001;300;1.20,00;BRL\n001;400;200;BRL;extra\n")
        rows, report = normalize_csv.normalize(self.source, "meta", self.mapping)
        self.assertEqual(len(rows), 1)
        self.assertEqual(report["rejected_lines"], [3, 4, 5, 6])
        self.assertEqual({item["file"] for item in report["diagnostics"]}, {str(self.source)})
        self.assertIn("currency", report["diagnostics"][0]["message"])
        self.assertEqual(report["diagnostics"][-1]["related_line"], 2)

    def test_cli_rejects_invalid_input_without_creating_partial_output(self):
        self.write("Conta;Anúncio;Valor;Moeda\n001;100;100;BRL\n001;100;101;BRL\n")
        mapping = self.root / "map.json"
        output = self.root / "canonical.csv"
        diagnostics = self.root / "issues.json"
        mapping.write_text(json.dumps(self.mapping), encoding="utf-8")
        args = ["--kind", "meta", "--input", str(self.source), "--map", str(mapping),
                "--output", str(output), "--diagnostics", str(diagnostics)]
        with redirect_stderr(io.StringIO()):
            self.assertEqual(normalize_csv.main(args), 2)
        self.assertFalse(output.exists())
        self.assertEqual(json.loads(diagnostics.read_text(encoding="utf-8"))["rejected_lines"], [3])
        self.write("Conta,Anúncio,Valor,Moeda\n001,100,100.25,BRL\n")
        self.assertEqual(normalize_csv.main(args), 0)
        with output.open(newline="", encoding="utf-8") as handle:
            self.assertEqual(next(csv.DictReader(handle))["spend"], "100.25")

    def test_business_without_key_is_retained_and_diagnosed(self):
        mapping = {"columns": {"results": "Vendas", "revenue": "Receita"}, "constants": REPORT, "delimiter": ";"}
        self.write("Vendas;Receita\n3;100,00\n")
        rows, report = normalize_csv.normalize(self.source, "biz", mapping)
        self.assertEqual(rows[0]["attribution_status"], "unattributed")
        self.assertEqual(report["diagnostics"][0]["severity"], "warning")


class AuditAndCosts(unittest.TestCase):
    def test_audit_combines_fixed_weights_and_withholds_grade(self):
        checks = [{"id": "P", "category": "pixel", "severity": "critical", "result": "fail"},
                  {"id": "S", "category": "structure", "severity": "low", "result": "pass"}]
        report = audit_score.evaluate(checks)
        self.assertEqual(report["score"], 40.0)
        self.assertEqual(report["coverage"]["category_weight"], 0.5)
        self.assertEqual(report["status"], "provisional")
        self.assertIsNone(report["grade"])

    def test_audit_distinguishes_unknown_and_not_applicable(self):
        checks = [
            {"id": "P", "category": "pixel", "severity": "critical", "result": "unknown"},
            {"id": "C", "category": "creative", "severity": "high", "result": "not_applicable"},
            {"id": "S", "category": "structure", "severity": "high", "result": "pass"},
        ]
        incomplete = audit_score.evaluate(checks)
        self.assertEqual(incomplete["coverage"]["valid"], 1)
        self.assertEqual(incomplete["coverage"]["checks"], 0.5)
        self.assertEqual(incomplete["coverage"]["not_applicable"], 1)
        self.assertEqual(audit_score.evaluate(checks[:2])["status"], "no_data")
        self.assertIsNone(audit_score.evaluate(checks[:2])["score"])

    def test_budget_guards_number_ranges_and_tax_basis(self):
        for invalid in ("NaN", "inf", "0", "-40"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                budget.min_daily(invalid)
        for call in (lambda: budget.ladder(100, 0.5, 3), lambda: budget.ladder(100, steps=0),
                     lambda: budget.gross(10, 1, tax_base="total"), lambda: budget.to_cents("-10")):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(budget.gross(100, "0.1215", prepaid=True)["media"], 89.17)
        self.assertEqual(budget.gross(100, "0.1215", amount_basis="paid", tax_base="total")["media"], 87.85)
        self.assertEqual(budget.to_minor_units("105.50", 0), 106)

    def test_unit_economics_first_payment_and_observed_retention(self):
        data = {
            "currency": "BRL", "acquisition_cost": 100,
            "first_payment": {"gross_revenue": 100, "refunds": 10, "fees": 10, "variable_costs": 20},
            "retention_type": "observed",
            "cohort": {"source": "fixture", "size": 200, "period_start": "2026-06-01", "period_end": "2026-06-30"},
            "retention": [{"month": 1, "retained_share": "0.80", "gross_revenue": 100,
                           "refunds": 5, "fees": 5, "variable_costs": 10}],
        }
        results = unit_economics.analyze(data)
        self.assertEqual(results["first_payment"]["max_cpa"], Decimal("60.00"))
        self.assertEqual(results["first_payment"]["breakeven_roas_net"], Decimal("1.50"))
        self.assertEqual(results["first_payment"]["breakeven_roas_gross"], Decimal("1.67"))
        self.assertEqual(results["retention"]["by_horizon"]["max_cpa"], Decimal("124.00"))
        self.assertEqual(results["retention"]["payback_month"], 1)
        data["retention"][0]["retained_share"] = 1.1
        with self.assertRaises(ValueError):
            unit_economics.analyze(data)

    def test_unit_economics_with_unprofitable_initial_payment(self):
        report = unit_economics.analyze({
            "currency": "BRL",
            "first_payment": {"gross_revenue": 100, "refunds": 20, "fees": 15, "variable_costs": 70},
        })
        self.assertEqual(report["first_payment"]["contribution"], Decimal("-5.00"))
        self.assertEqual(report["first_payment"]["max_cpa"], Decimal("0.00"))
        self.assertIsInstance(report["first_payment"]["max_cpa"], Decimal)
        self.assertIsNone(report["first_payment"]["breakeven_roas_net"])
        self.assertNotIn("retention", report)

    def test_unit_economics_br_payment_mix_and_billed_vs_media_cpa(self):
        report = unit_economics.analyze({
            "currency": "BRL",
            "billing_preset": "br-2026",
            "whatsapp_followup_cost_per_acquired": "2.00",
            "first_payment": {"gross_revenue": "200.00", "variable_costs": "80.00"},
            "payment_mix": [
                {"method": "pix", "share": "0.50", "fee_rate": "0.01", "expiration_or_unpaid_rate": "0.10"},
                {"method": "credit_card", "share": "0.50", "fee_rate": "0.04", "installment_anticipation_rate": "0.04"},
            ],
        })
        fp = report["first_payment"]
        self.assertGreater(fp["max_cpa_billed"], fp["max_cpa_media"])
        expected_media = budget.rounded(fp["max_cpa_billed"] * (Decimal("1") - Decimal("0.1215")))
        self.assertEqual(fp["max_cpa_media"], expected_media)
        self.assertTrue(report["warnings"])


if __name__ == "__main__":
    unittest.main()
