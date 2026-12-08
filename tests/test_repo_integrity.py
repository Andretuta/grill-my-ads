"""Repository integrity tests: Markdown links, zero-orphan reachability, CLI/AST/reconfigure checks, golden outputs, and v2 fixture smokes."""

import ast
import json
import re
import subprocess
import sys
import tempfile
import unittest
from collections import deque
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
INLINE_CODE = re.compile(r"`[^`\n]+`")
MD_LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(([^)\n]+)\)")
MD_REF_DEF = re.compile(r"(?m)^[ ]{0,3}\[[^\]]+\]:[ \t]*(\S+)")
SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
HELPER_SCRIPTS = frozenset({"_cli.py", "launch_model.py"})


def strip_fenced_code(text):
    out = []
    fence = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if fence is None:
            match = re.match(r"^(`{3,}|~{3,})", stripped)
            if match:
                fence = match.group(1)
                continue
            out.append(line)
        else:
            if stripped.startswith(fence[0] * len(fence)) and not stripped.strip(fence[0]).strip():
                fence = None
    return "\n".join(out)


def extract_local_targets(text):
    cleaned = INLINE_CODE.sub("", strip_fenced_code(text))
    raw_targets = [m.group(1) for m in MD_LINK.finditer(cleaned)]
    raw_targets.extend(m.group(1) for m in MD_REF_DEF.finditer(cleaned))
    targets = []
    for raw in raw_targets:
        candidate = raw.strip()
        if candidate.startswith("<") and ">" in candidate:
            candidate = candidate[1:candidate.index(">")]
        else:
            candidate = candidate.split()[0]
        if not candidate or candidate.startswith("#") or SCHEME.match(candidate):
            continue
        path_part = unquote(candidate.split("#", 1)[0].split("?", 1)[0])
        if path_part:
            targets.append((candidate, path_part))
    return targets


def normalize_output(text):
    return text.replace("\r\n", "\n").rstrip("\n")


def run_cli(*args):
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _is_sys_stdout_attr(node, attr_name):
    return (
        isinstance(node, ast.Attribute)
        and node.attr == attr_name
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "stdout"
        and isinstance(node.value.value, ast.Name)
        and node.value.value.id == "sys"
    )


def _is_reconfigure_guard(if_node):
    test = if_node.test
    if not isinstance(test, ast.Call):
        return False
    if not (isinstance(test.func, ast.Name) and test.func.id == "hasattr" and len(test.args) == 2):
        return False
    first, second = test.args
    is_stdout = (
        isinstance(first, ast.Attribute)
        and first.attr == "stdout"
        and isinstance(first.value, ast.Name)
        and first.value.id == "sys"
    )
    is_reconf_str = isinstance(second, ast.Constant) and second.value == "reconfigure"
    return is_stdout and is_reconf_str


def _find_unguarded_reconfigure_lines(tree):
    unguarded = []

    def walk(node, guarded):
        if isinstance(node, ast.If) and _is_reconfigure_guard(node):
            for child in node.body:
                walk(child, True)
            for child in node.orelse:
                walk(child, guarded)
            return
        if isinstance(node, ast.Call) and _is_sys_stdout_attr(node.func, "reconfigure"):
            if not guarded:
                unguarded.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            walk(child, guarded)

    walk(tree, False)
    return unguarded


class RepoIntegrity(unittest.TestCase):
    def test_all_local_markdown_links_resolve(self):
        broken = []
        checked = 0
        for md_file in sorted(ROOT.rglob("*.md")):
            if ".git" in md_file.parts or "__pycache__" in md_file.parts:
                continue
            content = md_file.read_text(encoding="utf-8")
            for raw, path_part in extract_local_targets(content):
                checked += 1
                target = (md_file.parent / path_part).resolve()
                try:
                    target.relative_to(ROOT)
                except ValueError:
                    broken.append(f"{md_file.relative_to(ROOT)} -> {raw} (escapes repo root)")
                    continue
                if not target.exists():
                    broken.append(f"{md_file.relative_to(ROOT)} -> {raw}")
        self.assertGreater(checked, 0)
        self.assertEqual(broken, [], "Broken local Markdown links:\n" + "\n".join(broken))

    def test_zero_orphaned_references_and_asset_markdown_from_skill(self):
        start = (ROOT / "SKILL.md").resolve()
        visited = {start}
        queue = deque([start])
        while queue:
            current = queue.popleft()
            content = current.read_text(encoding="utf-8")
            for _raw, path_part in extract_local_targets(content):
                target = (current.parent / path_part).resolve()
                try:
                    target.relative_to(ROOT)
                except ValueError:
                    continue
                if target.is_file() and target.suffix.lower() == ".md" and target not in visited:
                    visited.add(target)
                    queue.append(target)

        expected_docs = sorted((ROOT / "references").glob("*.md")) + sorted((ROOT / "assets").glob("*.md"))
        self.assertGreater(len(expected_docs), 0)
        orphans = [str(doc.relative_to(ROOT)) for doc in expected_docs if doc.resolve() not in visited]
        self.assertEqual(orphans, [], "Orphaned Markdown files unreachable from SKILL.md:\n" + "\n".join(orphans))

    def test_field_playbook_lists_19_heuristics_and_real_scripts(self):
        text = (ROOT / "references" / "field-playbook.md").read_text(encoding="utf-8")
        numbered = re.findall(r"(?m)^\| (\d{1,2}) \|", text)
        self.assertEqual(numbered, [str(n) for n in range(1, 20)])
        named_scripts = set(re.findall(r"`([a-z_]+\.py)`", text))
        self.assertGreater(len(named_scripts), 0)
        missing = sorted(name for name in named_scripts if not (ROOT / "scripts" / name).is_file())
        self.assertEqual(missing, [], f"field-playbook.md names scripts that do not exist: {missing}")

    def test_skill_md_conciseness(self):
        lines = (ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 80, f"SKILL.md has {len(lines)} lines (max 80)")

    def test_all_cli_scripts_help_python39_ast_and_reconfigure_guards(self):
        script_files = sorted((ROOT / "scripts").glob("*.py"))
        test_files = sorted((ROOT / "tests").glob("*.py"))
        self.assertGreater(len(script_files), 0)

        for py_file in script_files + test_files:
            with self.subTest(ast_py39=str(py_file.relative_to(ROOT))):
                src = py_file.read_text(encoding="utf-8")
                tree = ast.parse(src, filename=str(py_file), feature_version=(3, 9))
                if py_file.parent.name == "scripts":
                    unguarded = _find_unguarded_reconfigure_lines(tree)
                    self.assertEqual(
                        unguarded,
                        [],
                        f"Unguarded sys.stdout.reconfigure in {py_file.name} at lines {unguarded}",
                    )

        for script in script_files:
            if script.name in HELPER_SCRIPTS:
                continue
            with self.subTest(cli_help=script.name):
                completed = run_cli(str(script.relative_to(ROOT)), "--help")
                self.assertEqual(
                    completed.returncode,
                    0,
                    f"{script.name} --help failed (rc={completed.returncode}): {completed.stderr}",
                )

    def test_golden_outputs_match_live_scripts(self):
        cases = [
            (
                "examples/roi/expected-output.md",
                0,
                (
                    "scripts/roi.py", "report",
                    "--meta", "examples/roi/meta.csv",
                    "--biz", "examples/roi/biz.csv",
                    "--margin", "0.49",
                    "--tax", "0.1215",
                    "--tax-base", "total",
                    "--billing", "media_exclusive",
                    "--lag-days", "7",
                    "--min-days", "7",
                    "--min-results", "5",
                    "--min-coverage", "0.9",
                    "--min-zero-spend", "150",
                ),
            ),
            (
                "examples/audit/expected-output.md",
                0,
                ("scripts/audit_score.py", "examples/audit/checks.json"),
            ),
            (
                "examples/policy-lint-output.txt",
                1,
                ("scripts/policy_lint.py", "--file", "examples/copy.txt"),
            ),
        ]
        for golden_rel, expected_rc, args in cases:
            with self.subTest(golden=golden_rel):
                completed = run_cli(*args)
                self.assertEqual(
                    completed.returncode,
                    expected_rc,
                    f"Unexpected exit code for {args}: stderr={completed.stderr}",
                )
                expected = normalize_output((ROOT / golden_rel).read_text(encoding="utf-8"))
                actual = normalize_output(completed.stdout)
                self.assertEqual(actual, expected)

    def test_whatsapp_normalize_and_roi_end_to_end(self):
        wdir = ROOT / "examples" / "roi" / "whatsapp"
        for csv_name in (
            "raw-meta.csv",
            "raw-crm-conversations.csv",
            "raw-crm-qualified.csv",
            "raw-crm-sales.csv",
        ):
            raw_bytes = (wdir / csv_name).read_bytes()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"), f"{csv_name} should include UTF-8 BOM")

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)

            def normalize_fixture(kind, raw_csv, map_json, stem):
                csv_out = out / f"{stem}.csv"
                diag_out = out / f"{stem}-diag.json"
                completed = run_cli(
                    "scripts/normalize_csv.py",
                    "--kind", kind,
                    "--input", str(wdir / raw_csv),
                    "--map", str(wdir / map_json),
                    "--output", str(csv_out),
                    "--diagnostics", str(diag_out),
                )
                self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
                diag = json.loads(diag_out.read_text(encoding="utf-8"))
                self.assertEqual(diag["rejected_lines"], [])
                return csv_out, diag

            meta_conv, _ = normalize_fixture("meta", "raw-meta.csv", "meta-map.json", "meta-conv")
            crm_conv, _ = normalize_fixture("biz", "raw-crm-conversations.csv", "crm-conversations-map.json", "crm-conv")
            conv_roi = run_cli(
                "scripts/roi.py", "report",
                "--meta", str(meta_conv),
                "--biz", str(crm_conv),
                "--tax", "0",
                "--target-cpa", "15",
                "--lag-days", "7",
                "--min-days", "7",
                "--min-results", "10",
                "--min-coverage", "1",
                "--min-zero-spend", "200",
            )
            self.assertEqual(conv_roi.returncode, 0, conv_roi.stdout + conv_roi.stderr)
            self.assertIn("whatsapp_conversation", conv_roi.stdout)
            self.assertIn("| 009876/00101 |", conv_roi.stdout)
            self.assertIn("| 105 | 100 | 12.50 |", conv_roi.stdout)
            self.assertIn("| 86 | 80 | 7.50 |", conv_roi.stdout)
            self.assertIn("| 213 | 200 | 10.50 |", conv_roi.stdout)

            meta_qual, _ = normalize_fixture("meta", "raw-meta.csv", "meta-qualified-map.json", "meta-qual")
            crm_qual, _ = normalize_fixture("biz", "raw-crm-qualified.csv", "crm-qualified-map.json", "crm-qual")
            qual_roi = run_cli(
                "scripts/roi.py", "report",
                "--meta", str(meta_qual),
                "--biz", str(crm_qual),
                "--tax", "0",
                "--target-cpa", "35",
                "--lag-days", "7",
                "--min-days", "7",
                "--min-results", "5",
                "--min-coverage", "1",
                "--min-zero-spend", "200",
            )
            self.assertEqual(qual_roi.returncode, 0, qual_roi.stdout + qual_roi.stderr)
            self.assertIn("whatsapp_qualified_lead", qual_roi.stdout)
            self.assertIn("| — | 40 | 31.25 |", qual_roi.stdout)
            self.assertIn("| — | 12 | 50.00 |", qual_roi.stdout)
            self.assertIn("| — | 60 | 35.00 |", qual_roi.stdout)
            self.assertIn("WATCH", qual_roi.stdout)

            meta_sales, _ = normalize_fixture("meta", "raw-meta.csv", "meta-sales-map.json", "meta-sales")
            crm_sales, sales_diag = normalize_fixture("biz", "raw-crm-sales.csv", "crm-sales-map.json", "crm-sales")
            self.assertTrue(
                any(item["severity"] == "warning" and item["line"] == 5 for item in sales_diag["diagnostics"]),
                sales_diag,
            )
            sales_roi = run_cli(
                "scripts/roi.py", "report",
                "--meta", str(meta_sales),
                "--biz", str(crm_sales),
                "--margin", "0.40",
                "--tax", "0",
                "--lag-days", "7",
                "--min-days", "7",
                "--min-results", "5",
                "--min-coverage", "1",
                "--min-zero-spend", "200",
            )
            self.assertEqual(sales_roi.returncode, 0, sales_roi.stdout + sales_roi.stderr)
            self.assertIn("whatsapp_sale", sales_roi.stdout)
            self.assertIn("| — | 10 | 125.00 |", sales_roi.stdout)
            self.assertIn("| — | 3 | 200.00 |", sales_roi.stdout)
            self.assertIn("14.80x", sales_roi.stdout)
            self.assertIn("unattributed: 1 row(s) (line 5, 2 results)", sales_roi.stdout)
            self.assertIn("HOLD (unverified join coverage)", sales_roi.stdout)

    def test_v2_example_fixtures_smoke(self):
        # 1. Plan template & unit economics fixtures
        local_plan = run_cli("scripts/preflight.py", "assets/plan.template.json")
        self.assertEqual(local_plan.returncode, 0, local_plan.stdout + local_plan.stderr)
        plan_payload = json.loads(local_plan.stdout)
        self.assertTrue(plan_payload["valid"])
        self.assertFalse(plan_payload["live_ready"])
        self.assertTrue(any(item["severity"] == "pending" for item in plan_payload["issues"]))
        self.assertEqual(run_cli("scripts/preflight.py", "assets/plan.template.json", "--live").returncode, 1)

        ue = run_cli("scripts/unit_economics.py", "examples/roi/unit-economics.json")
        self.assertEqual(ue.returncode, 0, ue.stdout + ue.stderr)
        ue_payload = json.loads(ue.stdout)
        self.assertEqual(ue_payload["currency"], "BRL")
        self.assertEqual(ue_payload["first_payment"]["contribution"], "60.00")
        self.assertEqual(ue_payload["first_payment"]["max_cpa"], "60.00")
        self.assertEqual(ue_payload["retention"]["payback_month"], 1)

        ue_br = run_cli("scripts/unit_economics.py", "examples/roi/unit-economics-br.json")
        self.assertEqual(ue_br.returncode, 0, ue_br.stdout + ue_br.stderr)
        ue_br_payload = json.loads(ue_br.stdout)
        self.assertEqual(ue_br_payload["first_payment"]["max_cpa_billed"], "114.72")
        self.assertEqual(ue_br_payload["first_payment"]["max_cpa_media"], "100.78")

        pacing = run_cli("scripts/budget_pacing.py", "--input", "examples/roi/pacing.json", "--format", "json")
        self.assertEqual(pacing.returncode, 0, pacing.stdout + pacing.stderr)
        self.assertTrue(json.loads(pacing.stdout)["meta_exposure"]["ceiling_overshoot_risk"])

        # 2. Diagnostics v2 fixtures
        for label, cmd in (
            ("creative_matrix", ("scripts/creative_matrix.py", "--manifest", "examples/diagnostics/creative-matrix.json", "--format", "json")),
            ("fatigue_radar", ("scripts/fatigue_radar.py", "--input", "examples/diagnostics/fatigue-series.json", "--format", "json")),
            ("test_eval", ("scripts/test_eval.py", "--input", "examples/diagnostics/test-eval.json", "--format", "json")),
            ("ecommerce_brief", ("scripts/plan_builder.py", "examples/launch/ecommerce-brief.json", "--live")),
            ("whatsapp_brief", ("scripts/plan_builder.py", "examples/launch/whatsapp-brief.json", "--live")),
            ("catalog_csv", ("scripts/catalog_qa.py", "--feed", "examples/catalog/feed.csv", "--format", "json")),
            ("catalog_xml", ("scripts/catalog_qa.py", "--feed", "examples/catalog/feed.xml", "--format", "json")),
            ("bridge_inspect", ("scripts/meta_export_bridge.py", "--inspect-csv", "examples/roi/bridge/meta-ads-ptbr.csv", "--format", "json")),
        ):
            with self.subTest(smoke=label):
                completed = run_cli(*cmd)
                self.assertEqual(completed.returncode, 0, f"{label} failed: {completed.stdout}\n{completed.stderr}")
                json.loads(completed.stdout)

        # Catalog match-rate fixture intentionally fails (<90% match rate -> exit 1)
        cat_match = run_cli(
            "scripts/catalog_qa.py", "--feed", "examples/catalog/feed.csv",
            "--observed-content-ids", "examples/catalog/observed-content-ids.json", "--format", "json",
        )
        self.assertEqual(cat_match.returncode, 1, cat_match.stdout + cat_match.stderr)

        # 3. Fixtures requiring TemporaryDirectory outputs
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)

            # Bridge meta-ads-ptbr + hotmart
            r_b1 = run_cli(
                "scripts/meta_export_bridge.py", "--preset", "meta-ads-ptbr",
                "--input", "examples/roi/bridge/meta-ads-ptbr.csv",
                "--output", str(t / "meta-ptbr.csv"),
                "--diagnostics", str(t / "meta-ptbr-diag.json"),
                "--period-start", "2026-11-01", "--period-end", "2026-11-07",
                "--extracted-at", "2026-11-16T12:00:00-03:00", "--skip-rollup-rows",
            )
            self.assertEqual(r_b1.returncode, 0, r_b1.stdout + r_b1.stderr)
            r_b2 = run_cli(
                "scripts/meta_export_bridge.py", "--preset", "hotmart",
                "--input", "examples/roi/bridge/hotmart-sales.csv",
                "--output", str(t / "hotmart.csv"),
                "--diagnostics", str(t / "hotmart-diag.json"),
                "--account-id", "009876",
                "--period-start", "2026-11-01", "--period-end", "2026-11-07",
                "--extracted-at", "2026-11-16T12:00:00-03:00",
            )
            self.assertEqual(r_b2.returncode, 0, r_b2.stdout + r_b2.stderr)

            # Privacy LGPD audience_hash
            r_priv = run_cli(
                "scripts/audience_hash.py",
                "--input", "examples/privacy/customers.csv",
                "--opt-out", "examples/privacy/opt-out.csv",
                "--default-country", "BR",
                "--legal-basis", "consent",
                "--consent-source", "checkout_marketing_optin_2026_v1",
                "--retention-days", "180",
                "--output", str(t / "audience-payload.json"),
                "--format", "json",
            )
            self.assertEqual(r_priv.returncode, 0, r_priv.stdout + r_priv.stderr)
            self.assertTrue((t / "audience-payload.json").exists())

            # Launch snapshot_adapter + draft_diff
            snap_out = t / "adapted-snapshot.json"
            r_adapt = run_cli(
                "scripts/snapshot_adapter.py",
                "--input", "examples/launch/raw-mcp-readback.json",
                "--scope", "launch_review",
                "--output", str(snap_out),
            )
            self.assertEqual(r_adapt.returncode, 0, r_adapt.stdout + r_adapt.stderr)
            r_diff = run_cli(
                "scripts/draft_diff.py",
                "examples/launch/ecommerce-plan.json",
                str(snap_out),
                "examples/launch/ecommerce-draft-journal.json",
            )
            self.assertEqual(r_diff.returncode, 0, r_diff.stdout + r_diff.stderr)
            self.assertTrue(json.loads(r_diff.stdout)["matches"])


if __name__ == "__main__":
    unittest.main()
