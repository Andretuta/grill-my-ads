"""Tests for LGPD zero-PII audience hashing (V2-04) and DPA catalog QA (V2-10)."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audience_hash
import catalog_qa


def run_cli(*args):
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class AudienceHashTests(unittest.TestCase):
    def test_br_phone_e164_equivalence_and_meta_sha256(self):
        expected_norm = "5511999998888"
        expected_hash = sha256(expected_norm)
        variants = [
            "(11) 99999-8888",
            "011 999998888",
            "11999998888",
            "+5511999998888",
            "+55 (11) 99999-8888",
            "55 11 99999-8888",
            "0055 11 99999-8888",
            "+55 011 99999-8888",
        ]
        for raw in variants:
            with self.subTest(phone=raw):
                norm, err = audience_hash.normalize_phone(raw, default_country="BR")
                self.assertIsNone(err)
                self.assertEqual(norm, expected_norm)
                self.assertEqual(audience_hash.sha256_hex(norm), expected_hash)

        # Landline (8 digits starting with 2-5) and DDD 55 edge case
        landline, err = audience_hash.normalize_phone("(11) 3333-4444", default_country="BR")
        self.assertIsNone(err)
        self.assertEqual(landline, "551133334444")

        ddd55, err = audience_hash.normalize_phone("(55) 98888-7777", default_country="BR")
        self.assertIsNone(err)
        self.assertEqual(ddd55, "5555988887777")

        # Invalid BR phones: missing 9th digit on mobile, invalid DDD, letters
        _, err_missing9 = audience_hash.normalize_phone("(11) 9123-4567", default_country="BR")
        self.assertEqual(err_missing9, "invalid_phone_br_missing_9th_digit")

        _, err_ddd = audience_hash.normalize_phone("(00) 99999-8888", default_country="BR")
        self.assertEqual(err_ddd, "invalid_phone_br_ddd")

        _, err_ddd20 = audience_hash.normalize_phone("(20) 99999-8888", default_country="BR")
        self.assertEqual(err_ddd20, "invalid_phone_br_ddd")

        _, err_alpha = audience_hash.normalize_phone("tel-invalido", default_country="BR")
        self.assertEqual(err_alpha, "invalid_phone")

    def test_meta_field_normalizations_and_hashes(self):
        cases = [
            ("email", "  Ana.Silva@Example.COM  ", "ana.silva@example.com"),
            ("fn", "João ", "joao"),
            ("ln", "D'Ávila-Nunes", "davilanunes"),
            ("ct", "São Paulo", "saopaulo"),
            ("st", " SP ", "sp"),
            ("zp", "01310-100", "01310100"),
            ("country", " BR ", "br"),
            ("external_id", " CUST-1001 ", "cust1001"),
        ]
        for field, raw, expected in cases:
            with self.subTest(field=field):
                norm, err = audience_hash.normalize_field(field, raw, default_country="BR")
                self.assertIsNone(err)
                self.assertEqual(norm, expected)
                self.assertEqual(audience_hash.sha256_hex(norm), sha256(expected))

    def test_zero_pii_contract_across_all_outputs_and_invalid_rows(self):
        canary_tokens = [
            "zuleide.canary@example.com",
            "broken.canary@@invalid",
            "optout.canary@example.com",
            "99876-5432",
            "998765432",
            "9123-4567",
            "91234567",
            "97777-6666",
            "Zuleide",
            "Quaresma",
            "Florianopolis",
            "123.456.789-01",
            "98765432100",
            "CANARY-EXT-77",
        ]
        email_re = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.IGNORECASE)
        cpf_re = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
        br_phone_re = re.compile(r"(?:\+55|\(11\)|011)[\s.-]*9?\d{4}-?\d{4}")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            customers = tmp_dir / "customers.csv"
            opt_out = tmp_dir / "opt_out.csv"
            out_json = tmp_dir / "payload.json"

            # Include UTF-8 BOM, valid row, invalid row, opt-out row, and unrecognized CPF column.
            customers.write_text(
                "\ufeffemail,phone,fn,ln,ct,st,zp,country,external_id,cpf\n"
                "zuleide.canary@example.com,(11) 99876-5432,Zuleide,Quaresma,Florianopolis,SC,88010-001,BR,CANARY-EXT-77,123.456.789-01\n"
                "broken.canary@@invalid,(11) 9123-4567,Zuleide,Quaresma,Florianopolis,SC,1,BRASIL,!!!,98765432100\n"
                "optout.canary@example.com,(31) 97777-6666,Zuleide,Quaresma,Florianopolis,SC,88010-001,BR,CANARY-EXT-88,123.456.789-01\n",
                encoding="utf-8",
            )
            opt_out.write_text(
                "email,phone\n"
                "OPTOUT.CANARY@example.com,\n"
                ",bad-optout-phone-99876-5432\n",
                encoding="utf-8",
            )

            for fmt in ("md", "json"):
                res = run_cli(
                    "scripts/audience_hash.py",
                    "--input", str(customers),
                    "--opt-out", str(opt_out),
                    "--default-country", "BR",
                    "--legal-basis", "consent",
                    "--consent-source", "checkout_optin_2026_v1",
                    "--retention-days", "180",
                    "--output", str(out_json),
                    "--format", fmt,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                payload_text = out_json.read_text(encoding="utf-8")
                combined = "\n".join([res.stdout, res.stderr, payload_text])

                for token in canary_tokens:
                    self.assertNotIn(token, combined, f"Raw PII leaked ({fmt}): {token}")
                    self.assertNotIn(token.lower(), combined.lower(), f"Case-folded PII leaked ({fmt}): {token}")
                self.assertIsNone(email_re.search(combined), f"Email regex matched in {fmt} output")
                self.assertIsNone(cpf_re.search(combined), f"CPF regex matched in {fmt} output")
                self.assertIsNone(br_phone_re.search(combined), f"Phone regex matched in {fmt} output")

                payload = json.loads(payload_text)
                self.assertTrue(payload["zero_pii_verified"])
                self.assertEqual(payload["payload"]["is_raw"], False)
                # Ensure all emitted data cells are either empty or 64-char SHA-256 hex digests
                for row in payload["payload"]["data"]:
                    for cell in row:
                        self.assertTrue(cell == "" or bool(re.fullmatch(r"[0-9a-f]{64}", cell)), cell)
                # Verify row diagnostics carry ONLY line number, source, field, and error code
                self.assertTrue(any(d["line"] == 3 and d["code"] == "invalid_email" for d in payload["row_diagnostics"]))
                self.assertTrue(any(d["line"] == 3 and d["code"] == "invalid_phone_br_missing_9th_digit" for d in payload["row_diagnostics"]))
                for diag in payload["row_diagnostics"]:
                    self.assertEqual(set(diag.keys()), {"source", "line", "field", "code"})

            # Governance metadata containing raw PII must also be rejected without echoing it
            leak_attempt = run_cli(
                "scripts/audience_hash.py",
                "--input", str(customers),
                "--legal-basis", "consent",
                "--consent-source", "zuleide.canary@example.com",
                "--retention-days", "180",
            )
            self.assertEqual(leak_attempt.returncode, 2)
            self.assertNotIn("zuleide.canary@example.com", leak_attempt.stdout + leak_attempt.stderr)

    def test_opt_out_suppression_deduplication_and_tsv_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            tsv_file = tmp_dir / "customers.tsv"
            opt_out = tmp_dir / "opt_out.csv"
            out_json = tmp_dir / "audience.json"

            tsv_file.write_text(
                "email\tphone\texternal_id\n"
                "Alice@example.com\t(11) 99999-8888\tCUST-01\n"
                "alice@example.com\t011 999998888\tcust01\n"
                "bob@example.com\t+5511999998888\tCUST-02\n"
                "carol@example.com\t(21) 98888-7777\tCUST-03\n"
                "dave@example.com\t(31) 97777-6666\tCUST-04\n",
                encoding="utf-8",
            )
            opt_out.write_text(
                "email,phone,external_id\n"
                "BOB@example.com,,\n"
                ",+5521988887777,\n"
                ",,cust-04\n",
                encoding="utf-8",
            )

            res = run_cli(
                "scripts/audience_hash.py",
                "--input", str(tsv_file),
                "--opt-out", str(opt_out),
                "--default-country", "BR",
                "--legal-basis", "contract",
                "--consent-source", "service_contract_clause_9",
                "--retention-days", "90",
                "--output", str(out_json),
                "--format", "json",
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            stdout_summary = json.loads(res.stdout)
            self.assertEqual(stdout_summary["version"], 1)
            self.assertEqual(stdout_summary["schema_version"], 1)
            self.assertEqual(stdout_summary["summary"]["input_rows"], 5)
            self.assertEqual(stdout_summary["summary"]["suppressed_rows"], 3)
            self.assertEqual(
                stdout_summary["summary"]["suppressed_by_signal"],
                {"email": 1, "phone": 1, "external_id": 1},
            )
            self.assertEqual(stdout_summary["summary"]["duplicate_rows_removed"], 1)
            self.assertEqual(stdout_summary["summary"]["output_records"], 1)

            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["payload"]["schema"], ["EMAIL", "PHONE", "EXTERN_ID"])
            self.assertEqual(
                payload["payload"]["data"],
                [[sha256("alice@example.com"), sha256("5511999998888"), sha256("cust01")]],
            )

    def test_anpd_governance_gate_blocks_sensitive_legitimate_interest_and_missing_lia(self):
        sample_csv = ROOT / "examples" / "privacy" / "customers.csv"

        # 1. Sensitive data + legitimate_interest MUST block with exit 2 (even with --lia-ref)
        blocked_sensitive = run_cli(
            "scripts/audience_hash.py",
            "--input", str(sample_csv),
            "--legal-basis", "legitimate_interest",
            "--consent-source", "privacy_notice_2026_v1",
            "--lia-ref", "LIA-2026-01",
            "--retention-days", "180",
            "--sensitive-data",
        )
        self.assertEqual(blocked_sensitive.returncode, 2)
        self.assertIn("ANPD", blocked_sensitive.stderr)

        # 2. legitimate_interest without --lia-ref MUST block with exit 2
        blocked_no_lia = run_cli(
            "scripts/audience_hash.py",
            "--input", str(sample_csv),
            "--legal-basis", "legitimate_interest",
            "--consent-source", "privacy_notice_2026_v1",
            "--retention-days", "180",
        )
        self.assertEqual(blocked_no_lia.returncode, 2)
        self.assertIn("--lia-ref", blocked_no_lia.stderr)

        # 3. Non-positive retention-days MUST block with exit 2
        blocked_retention = run_cli(
            "scripts/audience_hash.py",
            "--input", str(sample_csv),
            "--legal-basis", "consent",
            "--consent-source", "checkout_optin_2026",
            "--retention-days", "0",
        )
        self.assertEqual(blocked_retention.returncode, 2)

        # 4. legitimate_interest WITH --lia-ref (non-sensitive) succeeds
        allowed_lia = run_cli(
            "scripts/audience_hash.py",
            "--input", str(sample_csv),
            "--opt-out", str(ROOT / "examples" / "privacy" / "opt-out.csv"),
            "--legal-basis", "legitimate_interest",
            "--consent-source", "privacy_notice_2026_v1",
            "--lia-ref", "LIA-2026-0115",
            "--retention-days", "180",
            "--format", "json",
        )
        self.assertEqual(allowed_lia.returncode, 0, allowed_lia.stdout + allowed_lia.stderr)
        data = json.loads(allowed_lia.stdout)
        self.assertEqual(data["governance"]["lia_ref"], "LIA-2026-0115")

        # 5. sensitive-data with explicit consent succeeds with LGPD Art. 11 warning
        sensitive_consent = run_cli(
            "scripts/audience_hash.py",
            "--input", str(sample_csv),
            "--legal-basis", "consent",
            "--consent-source", "explicit_art11_optin_2026",
            "--retention-days", "90",
            "--sensitive-data",
            "--format", "json",
        )
        self.assertEqual(sensitive_consent.returncode, 0, sensitive_consent.stdout + sensitive_consent.stderr)
        sc_data = json.loads(sensitive_consent.stdout)
        self.assertTrue(any("Art. 11" in w for w in sc_data["warnings"]))

    def test_privacy_example_fixtures_run_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "audience-payload.json"
            res = run_cli(
                "scripts/audience_hash.py",
                "--input", "examples/privacy/customers.csv",
                "--opt-out", "examples/privacy/opt-out.csv",
                "--default-country", "BR",
                "--legal-basis", "consent",
                "--consent-source", "checkout_marketing_optin_2026_v1",
                "--retention-days", "180",
                "--output", str(out_path),
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("Suppressed via opt-out (pre-hash) | 2", res.stdout)
            self.assertIn("Duplicate hashed records removed | 1", res.stdout)
            self.assertIn("**Hashed records ready for upload** | **4**", res.stdout)
            self.assertTrue(out_path.is_file())


class CatalogQATests(unittest.TestCase):
    def test_csv_tsv_and_xml_rss_and_atom_feeds(self):
        # 1. Example CSV feed
        csv_res = run_cli("scripts/catalog_qa.py", "--feed", "examples/catalog/feed.csv", "--format", "json")
        self.assertEqual(csv_res.returncode, 0, csv_res.stdout + csv_res.stderr)
        csv_report = json.loads(csv_res.stdout)
        self.assertEqual(csv_report["version"], 1)
        self.assertEqual(csv_report["schema_version"], 1)
        self.assertEqual(csv_report["status"], "pass")
        self.assertEqual(csv_report["feed_format"], "csv")
        self.assertEqual(csv_report["summary"]["total_items"], 10)
        self.assertEqual(csv_report["summary"]["out_of_stock_rate"], 0.1)

        # 2. Example RSS XML feed
        xml_res = run_cli("scripts/catalog_qa.py", "--feed", "examples/catalog/feed.xml", "--format", "json")
        self.assertEqual(xml_res.returncode, 0, xml_res.stdout + xml_res.stderr)
        xml_report = json.loads(xml_res.stdout)
        self.assertEqual(xml_report["status"], "pass")
        self.assertEqual(xml_report["feed_format"], "xml")
        self.assertEqual(xml_report["summary"]["total_items"], 5)
        self.assertEqual(xml_report["summary"]["out_of_stock_rate"], 0.2)
        self.assertEqual(xml_report["alerts"], [])

        # 3. TSV feed (with UTF-8 BOM) & Atom XML feed
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            tsv_feed = tmp_dir / "feed.tsv"
            tsv_feed.write_text(
                "\ufeffid\ttitle\tdescription\tavailability\tcondition\tprice\tlink\timage_link\tgtin\n"
                "TSV-1\tCaneca 1\tDescricao 1\tin stock\tnew\t99.90 BRL\thttps://shop.example.com/1\thttps://cdn.example.com/1.jpg\t7890001\n"
                "TSV-2\tCaneca 2\tDescricao 2\tpreorder\trefurbished\t149.90 BRL\thttps://shop.example.com/2\thttps://cdn.example.com/2.jpg\t7890002\n",
                encoding="utf-8",
            )
            tsv_report = catalog_qa.inspect_catalog(tsv_feed)
            self.assertEqual(tsv_report["status"], "pass")
            self.assertEqual(tsv_report["feed_format"], "tsv")
            self.assertEqual(tsv_report["summary"]["valid_items"], 2)

            atom_feed = tmp_dir / "atom.xml"
            atom_feed.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:g="http://base.google.com/ns/1.0">\n'
                '  <title>Catalog Atom</title>\n'
                '  <entry>\n'
                '    <g:id>ATOM-1</g:id>\n'
                '    <title>Produto Atom</title>\n'
                '    <g:description>Descricao Atom</g:description>\n'
                '    <g:availability>available for order</g:availability>\n'
                '    <g:condition>used</g:condition>\n'
                '    <g:price>250.00 BRL</g:price>\n'
                '    <link rel="alternate" href="https://shop.example.com/atom-1" />\n'
                '    <g:image_link>https://cdn.example.com/atom-1.jpg</g:image_link>\n'
                '    <g:mpn>MPN-001</g:mpn>\n'
                '  </entry>\n'
                '</feed>\n',
                encoding="utf-8",
            )
            atom_report = catalog_qa.inspect_catalog(atom_feed)
            self.assertEqual(atom_report["status"], "pass")
            self.assertEqual(atom_report["feed_format"], "xml")
            self.assertEqual(atom_report["summary"]["valid_items"], 1)

    def test_price_urls_duplicates_availability_and_out_of_stock_alerts(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_feed = Path(tmp) / "bad.csv"
            bad_feed.write_text(
                "id,title,description,availability,condition,price,link,image_link,brand\n"
                'SKU-1,Item 1,Desc 1,in stock,new,"199,90",https://shop.example.com/1,https://cdn.example.com/1.jpg,Marca\n'
                'SKU-1,Item Dup,Desc Dup,out of stock,new,"R$ 199,90",http://127.0.0.1/dup,https://localhost/dup.jpg,\n'
                'SKU-3,Item 3,Desc 3,out of stock,new,"199,90 BRL",https://shop.example.com/3?email=leak@example.com,https://cdn.example.com/3.jpg,Marca\n'
                'SKU-4,Item 4,Desc 4,in_stock,mint,199.90 BRL,https://shop.example.com/u/person@example.com,https://cdn.example.com/4.jpg,Marca\n',
                encoding="utf-8",
            )

            res = run_cli("scripts/catalog_qa.py", "--feed", str(bad_feed), "--format", "json")
            self.assertEqual(res.returncode, 1)
            # Zero PII echoed for URL email leaks
            self.assertNotIn("leak@example.com", res.stdout + res.stderr)
            self.assertNotIn("person@example.com", res.stdout + res.stderr)

            report = json.loads(res.stdout)
            self.assertEqual(report["status"], "fail")
            counts = report["issue_counts"]
            self.assertGreaterEqual(counts.get("invalid_price_missing_iso_currency", 0), 2)
            self.assertEqual(counts.get("invalid_price_decimal_comma"), 1)
            self.assertEqual(counts.get("duplicate_id"), 1)
            self.assertEqual(counts.get("missing_brand_or_gtin_mpn"), 1)
            self.assertEqual(counts.get("non_public_url"), 2)
            self.assertEqual(counts.get("url_contains_pii"), 2)
            self.assertEqual(counts.get("invalid_availability"), 1)
            self.assertEqual(counts.get("invalid_condition"), 1)

            # 2 of 4 items are out of stock -> 50% > 20% alert!
            alert_codes = {a["code"] for a in report["alerts"]}
            self.assertIn("high_out_of_stock_rate", alert_codes)
            self.assertEqual(report["summary"]["out_of_stock_rate"], 0.5)

    def test_catalog_match_rate_alert_below_90_percent_and_formats(self):
        # Example fixtures: 8/10 matched = 80% < 90% -> fail (exit 1)
        res = run_cli(
            "scripts/catalog_qa.py",
            "--feed", "examples/catalog/feed.csv",
            "--observed-content-ids", "examples/catalog/observed-content-ids.json",
            "--format", "json",
        )
        self.assertEqual(res.returncode, 1)
        report = json.loads(res.stdout)
        self.assertEqual(report["status"], "fail")
        cm = report["catalog_match"]
        self.assertEqual(cm["total_observed"], 10)
        self.assertEqual(cm["matched_observed"], 8)
        self.assertEqual(cm["match_rate"], 0.8)
        self.assertEqual(cm["unmatched_ids"], ["SKU-LEGACY-091", "SKU-LEGACY-092"])
        self.assertTrue(any(a["code"] == "low_catalog_match_rate" for a in report["alerts"]))

        # Markdown output should also list unmatched IDs cleanly
        md_res = run_cli(
            "scripts/catalog_qa.py",
            "--feed", "examples/catalog/feed.csv",
            "--observed-content-ids", "examples/catalog/observed-content-ids.json",
            "--format", "md",
        )
        self.assertEqual(md_res.returncode, 1)
        self.assertIn("SKU-LEGACY-091", md_res.stdout)
        self.assertIn("80.0%", md_res.stdout)

        # Newline & CSV observed IDs >= 90% pass cleanly (plus warn on out-of-stock observed ID)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            txt_ids = tmp_dir / "observed.txt"
            txt_ids.write_text(
                "# Pixel content_ids\nSKU-001\nSKU-002\nSKU-003\nSKU-004\nSKU-005\n"
                "SKU-006\nSKU-007\nSKU-008\nSKU-009\nSKU-010\n",
                encoding="utf-8",
            )
            txt_report = catalog_qa.inspect_catalog(
                ROOT / "examples" / "catalog" / "feed.csv",
                observed_content_ids_path=txt_ids,
            )
            self.assertEqual(txt_report["catalog_match"]["match_rate"], 1.0)
            self.assertEqual(txt_report["catalog_match"]["matched_out_of_stock_ids"], ["SKU-010"])
            self.assertEqual(txt_report["status"], "warn")

            csv_ids = tmp_dir / "observed.csv"
            csv_ids.write_text(
                "content_id,events\nSKU-001,10\nSKU-002,8\nSKU-003,6\nSKU-004,5\nSKU-005,4\n"
                "SKU-006,3\nSKU-007,2\nSKU-008,2\nSKU-009,1\nSKU-MISSING,1\n",
                encoding="utf-8",
            )
            csv_report = catalog_qa.inspect_catalog(
                ROOT / "examples" / "catalog" / "feed.csv",
                observed_content_ids_path=csv_ids,
            )
            self.assertEqual(csv_report["catalog_match"]["match_rate"], 0.9)
            self.assertEqual(csv_report["status"], "pass")

    def test_1000_sku_performance_under_one_second(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            big_feed = tmp_dir / "feed_1000.csv"
            obs_file = tmp_dir / "observed_200.json"

            lines = ["id,title,description,availability,condition,price,link,image_link,brand"]
            for idx in range(1, 1001):
                avail = "out of stock" if idx % 10 == 0 else "in stock"
                lines.append(
                    f"SKU-{idx:04d},Produto {idx},Descricao do produto {idx},{avail},new,"
                    f"{50 + (idx % 200)}.90 BRL,https://shop.example.com/p/{idx},"
                    f"https://cdn.example.com/img/{idx}.jpg,Casa Exemplo"
                )
            big_feed.write_text("\n".join(lines) + "\n", encoding="utf-8")
            obs_file.write_text(
                json.dumps([f"SKU-{idx:04d}" for idx in range(1, 201)]),
                encoding="utf-8",
            )

            started = time.perf_counter()
            report = catalog_qa.inspect_catalog(big_feed, observed_content_ids_path=obs_file)
            elapsed = time.perf_counter() - started

            self.assertLess(elapsed, 1.0, f"1,000-SKU feed took {elapsed:.3f}s (expected < 1.0s)")
            self.assertEqual(report["summary"]["total_items"], 1000)
            self.assertEqual(report["summary"]["valid_items"], 1000)
            self.assertEqual(report["summary"]["out_of_stock_rate"], 0.1)
            self.assertEqual(report["catalog_match"]["match_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()
