import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import landing_check
import policy_lint
import utm


class TrackingTests(unittest.TestCase):
    def test_dynamic_source_and_stable_ad_id_preserve_partner_query(self):
        url = utm.build("https://example.com/offer?ref=x&code=PIX10&utm_campaign=old&tag=a&tag=b#top")
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        self.assertEqual(query["utm_source"], ["{{site_source_name}}"])
        self.assertEqual(query["utm_campaign"], ["{{campaign.name}}"])
        self.assertEqual(query["meta_ad_id"], ["{{ad.id}}"])
        self.assertEqual(query["code"], ["PIX10"])
        self.assertEqual(query["tag"], ["a", "b"])
        self.assertEqual(parts.fragment, "top")

    def test_invalid_scheme_host_and_sensitive_inputs(self):
        for url in (
            "ftp://example.com/p", "https:///offer", "https://bad..com",
            "http://127.0.0.1/offer", "http://localhost/offer", "https://10.0.0.1/offer",
            "https://service.internal/offer", "https://name@example.com/",
            "https://example.com/?access_token=private",
            "https://example.com/?cpf=12345678900",
            "https://example.com/?telefone=11999998888",
            "https://example.com/?whatsapp=5511999998888",
            "https://example.com/?ref=person%40example.com",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                utm.build(url)

    def test_keep_existing_utm_in_the_destination_not_the_tracking_field(self):
        link = "https://example.com/?utm_source=partner&custom=value"
        tracking = utm.build(link, preserve_utm=True, parameters_only=True)
        self.assertNotIn("utm_source", tracking)
        self.assertIn("meta_ad_id={{ad.id}}", tracking)
        with self.assertRaises(ValueError):
            utm.build(link, parameters_only=True)

    def test_reports_redirect_that_loses_tracking_and_rechecks_checkout_offline(self):
        requested = []

        def fetch(parts, _timeout):
            requested.append(parts.hostname)
            if len(requested) == 1:
                return 302, "https://shop.example/offer?meta_ad_id=42"
            return 200, None

        result = landing_check.check(
            "https://www.example/?meta_ad_id=42&utm_source=fb",
            observed_checkout="https://checkout.example/?meta_ad_id=42&utm_source=fb",
            fetch=fetch,
        )
        self.assertEqual(requested, ["www.example", "shop.example"])
        self.assertEqual(result["steps"][-1]["missing_or_changed"], ["utm_source"])
        self.assertTrue(result["checkout"]["tracking_preserved"])
        self.assertNotIn("meta_ad_id=42", str(result))

    def test_observed_checkout_allows_session_click_params_and_extra_tracking_keys(self):
        calls = []

        def fetch(parts, _timeout):
            calls.append(parts.hostname)
            if len(calls) == 1:
                return 302, "https://shop.example/p?UTM_SOURCE=ig&META_AD_ID=42&src=hot_42&sck=s1&fbclid=IwAR123&session_id=abc"
            return 200, None

        result = landing_check.check(
            "https://www.example/?utm_source=ig&meta_ad_id=42&src=hot_42&sck=s1&code=PIX10",
            observed_checkout="https://pay.hotmart.example/check?utm_source=ig&meta_ad_id=42&src=hot_42&sck=s1&token=chk99&sig=ok",
            extra_tracking_keys="src,sck,xcod",
            fetch=fetch,
        )
        self.assertTrue(result["http_ok"])
        self.assertTrue(result["tracking_preserved_to_landing"])
        self.assertTrue(result["checkout"]["tracking_preserved"])
        self.assertNotIn("IwAR123", str(result))
        self.assertNotIn("chk99", str(result))

        # Still blocks PII in observed checkout
        with self.assertRaises(ValueError):
            landing_check.check(
                "https://www.example/?utm_source=ig",
                observed_checkout="https://checkout.example/?utm_source=ig&cpf=12345678900",
                fetch=lambda *_: (200, None),
            )

    def test_landing_blocks_private_resolution_and_tls_downgrade(self):
        with patch.object(socket, "getaddrinfo", return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 443))]):
            with self.assertRaisesRegex(ValueError, "non-public"):
                landing_check.public_addresses("shop.example", 443)
        with self.assertRaisesRegex(ValueError, "downgrades"):
            landing_check.check("https://shop.example",
                                fetch=lambda *_: (301, "http://shop.example"))

    def test_refund_terms_do_not_hide_a_separate_guaranteed_outcome(self):
        issues = policy_lint.lint("Reembolso garantido em 7 dias. Resultado garantido!")
        self.assertIn("commercial-guarantee", {finding["rule"] for finding in issues})
        self.assertEqual([x["rule"] for x in issues if x["severity"] == "HIGH"], ["guaranteed-results"])


if __name__ == "__main__":
    unittest.main()
