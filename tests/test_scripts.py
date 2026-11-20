"""Tests for scripts/ (stdlib unittest).  Run: python -m unittest discover tests"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import audit_score  # noqa: E402
import budget  # noqa: E402
import policy_lint  # noqa: E402
import roi  # noqa: E402
import utm  # noqa: E402


class SelfTests(unittest.TestCase):
    def test_selftests(self):
        for mod in (audit_score, budget, policy_lint, roi, utm):
            with self.subTest(mod.__name__), redirect_stdout(io.StringIO()):
                mod.selftest()


class Budget(unittest.TestCase):
    def test_cents_rounds_half_up(self):
        self.assertEqual(budget.to_cents("0.005"), 1)
        self.assertEqual(budget.to_cents(19.99), 1999)

    def test_ladder_length_and_growth(self):
        steps = budget.ladder(50, 0.2, 6)
        self.assertEqual(len(steps), 6)
        self.assertEqual(steps[-1], (5, 124.42))

    def test_br_2026_tax_preset_and_exposure_and_aggressive_ladder(self):
        self.assertEqual(
            budget.gross(1000, "0.1215", amount_basis="paid", tax_base="total"),
            {"media": 878.50, "tax": 121.50, "paid": 1000.00},
        )
        self.assertEqual(
            budget.gross(1000, "0.1215", amount_basis="media", tax_base="total"),
            {"media": 1000.00, "tax": 138.30, "paid": 1138.30},
        )
        buf = io.StringIO()
        with redirect_stdout(buf):
            budget.main(["gross", "--amount", "1000", "--preset", "br-2026", "--prepaid", "--format", "json"])
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["media"], "878.50")
        self.assertEqual(payload["paid"], "1000.00")
        self.assertEqual(payload["tax_base"], "total")

        exp = budget.daily_exposure(100, 4)
        self.assertEqual(exp["max_single_day"], Decimal("175.00"))
        self.assertEqual(exp["weekly_cap"], Decimal("700.00"))
        self.assertEqual(exp["max_window_exposure"], Decimal("700.00"))
        exp_shared = budget.daily_exposure(100, 3, budget_sharing=True)
        self.assertEqual(exp_shared["max_single_day"], Decimal("210.00"))
        self.assertEqual(exp_shared["weekly_cap"], Decimal("840.00"))
        self.assertEqual(exp_shared["max_window_exposure"], Decimal("630.00"))

        buf = io.StringIO()
        with redirect_stdout(buf):
            budget.main(["ladder", "--start", "30", "--step", "0.5", "--steps", "3",
                         "--allow-aggressive-step", "--format", "json"])
        ladder_payload = json.loads(buf.getvalue())
        self.assertEqual(len(ladder_payload["steps"]), 3)
        self.assertTrue(ladder_payload["warnings"])


class AuditScore(unittest.TestCase):
    def test_all_na_has_no_score(self):
        total, grade, cats, quick = audit_score.score(
            [{"id": "x", "category": "pixel", "severity": "high", "result": "na"}])
        self.assertEqual((total, grade[0], cats, quick), (None, None, {}, []))

    def test_slow_fix_is_not_quick_win(self):
        checks = [{"id": "a", "category": "pixel", "severity": "critical", "result": "fail", "fix_minutes": 60}]
        self.assertEqual(audit_score.score(checks)[3], [])

    def test_compliance_alias_maps_to_structure_and_json_output(self):
        report = audit_score.evaluate([
            {"id": "C01", "category": "compliance", "severity": "critical", "result": "pass"},
            {"id": "M01", "category": "pixel", "severity": "critical", "result": "pass"},
        ])
        self.assertEqual(report["categories"]["structure"]["valid"], 1)
        self.assertTrue(any("compliance" in note for note in report["notes"]))

        completed = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "audit_score.py"),
             str(ROOT / "examples" / "audit" / "checks.json"), "--format", "json"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["status"], "provisional")


class Roi(unittest.TestCase):
    def test_breakeven_rejects_bad_margin(self):
        for m in (0, -0.1, 1.5):
            with self.assertRaises(ValueError):
                roi.breakeven(m)

    def test_num_formats(self):
        self.assertEqual(roi.num(""), 0.0)
        self.assertEqual(roi.num("12,5"), 12.5)

    def test_verdict_watch_band(self):
        self.assertEqual(roi.verdict(None, None, 25, 20), "WATCH")
        self.assertEqual(roi.verdict(None, None, 31, 20), "CUT/FIX")


class PolicyLint(unittest.TestCase):
    def test_platform_endorsement_flagged(self):
        rules = {f["rule"] for f in policy_lint.lint("Instagram approved method")}
        self.assertIn("platform-brand", rules)

    def test_clean_copy_has_no_findings(self):
        self.assertEqual(policy_lint.lint("Frete grátis para todo o Brasil."), [])

    def test_br_rules_satisfaction_guarantee_lengths_and_bom_json(self):
        # Commercial satisfaction guarantee should NOT trigger HIGH
        sat = policy_lint.lint("Satisfação garantida ou seu dinheiro de volta em 7 dias.")
        self.assertEqual([f for f in sat if f["severity"] == "HIGH"], [])
        self.assertEqual({f["rule"] for f in sat}, {"commercial-guarantee"})

        # BR gambling without warning or with gain promise -> HIGH gambling-br
        bet_gain = policy_lint.lint("Dobre a banca com green todo dia nas apostas esportivas")
        self.assertTrue(any(f["rule"] == "gambling-br" and f["severity"] == "HIGH" for f in bet_gain))
        bet_no_warn = policy_lint.lint("Aposte na melhor casa de apostas com odds competitivas")
        self.assertTrue(any(f["rule"] == "gambling-br" and f["severity"] == "HIGH" for f in bet_no_warn))
        bet_ok_warn = policy_lint.lint(
            "Apostas esportivas 18+. Ministério da Fazenda adverte: Aposta não é investimento."
        )
        self.assertEqual([f for f in bet_ok_warn if f["severity"] == "HIGH"], [])

        # ANVISA health claim, BR personal attributes, BR income promise, ALL-CAPS
        self.assertIn("health-claim-br", {f["rule"] for f in policy_lint.lint("Cápsula seca barriga aprovado pela ANVISA")})
        self.assertIn("personal-attribute", {f["rule"] for f in policy_lint.lint("Você sofre com insônia ou calvície?")})
        self.assertIn("personal-attribute", {f["rule"] for f in policy_lint.lint("Está com o nome sujo no Serasa?")})
        self.assertIn("get-rich", {f["rule"] for f in policy_lint.lint("Ganhe R$ 5.000 por mês trabalhando de casa")})
        self.assertIn("sensational", {f["rule"] for f in policy_lint.lint("O MELHOR PRODUTO DO BRASIL")})

        # Length checks + UTF-8 BOM file + JSON output
        long_copy = "Primary: " + ("x" * 130) + "\nHeadline: " + ("y" * 45) + "\nDescription: " + ("z" * 35)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bom-copy.txt"
            p.write_text(long_copy, encoding="utf-8-sig")
            completed = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "policy_lint.py"),
                 "--file", str(p), "--check-lengths", "--format", "json"],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(completed.returncode, 0)
            payload = json.loads(completed.stdout)
            rules = {f["rule"] for f in payload["ads"][0]["findings"]}
            self.assertEqual(rules, {"length-primary", "length-headline", "length-description"})


class Utm(unittest.TestCase):
    def test_custom_source_and_fragment_kept(self):
        u = utm.build("https://x.com/p#top", source="instagram")
        self.assertIn("utm_source=instagram", u)
        self.assertTrue(u.endswith("#top"))

    def test_bare_domain_gets_root_path(self):
        self.assertTrue(utm.build("x.com").startswith("https://x.com/?"))

    def test_json_format_and_coupon_code_allowed(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            utm.main(["https://loja.example/oferta?code=PIX10", "--format", "json"])
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["schema_version"], 1)
        self.assertIn("code=PIX10", payload["output"])


if __name__ == "__main__":
    unittest.main()
