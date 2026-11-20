#!/usr/bin/env python3
"""Build a URL or tracking field for a Meta ad using the Python standard library."""
import argparse
import re
import sys
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from _cli import SCHEMA_VERSION, configure_stdout, emit_json, is_public_host

TEMPLATE = [
    ("utm_source", "{{site_source_name}}"), ("utm_medium", "paid_social"),
    ("utm_campaign", "{{campaign.name}}"), ("utm_term", "{{adset.name}}"),
    ("utm_content", "{{ad.name}}"), ("utm_id", "{{campaign.id}}"),
    ("meta_ad_id", "{{ad.id}}"), ("placement", "{{placement}}"),
]
KEYS = frozenset(key for key, _ in TEMPLATE)
SENSITIVE_KEYS = frozenset({
    "access_token", "api_key", "apikey", "auth", "authorization",
    "celular", "cnpj", "cpf", "email", "fbclid", "fbp", "gclid", "jwt",
    "nome", "password", "phone", "secret", "session", "session_id",
    "signature", "sig", "telefone", "token", "whatsapp", "x-amz-signature",
})
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.I)


def parse_destination(url):
    if not isinstance(url, str) or not url or "\\" in url:
        raise ValueError("Provide a valid destination URL.")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise ValueError("Use percent encoding for spaces and remove control characters.")
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise ValueError("Invalid destination host or port.") from exc
    if (parts.scheme not in {"http", "https"} or not hostname
            or parts.username is not None or parts.password is not None
            or (port is not None and port < 1)):
        raise ValueError("Use an HTTP(S) destination with a valid host and no embedded credentials.")
    if not is_public_host(hostname):
        raise ValueError("Invalid or non-public destination host. Use a public domain or routable IP.")
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(key.casefold() in SENSITIVE_KEYS for key, _ in query):
        raise ValueError("Remove credentials, click identifiers and personal fields from the destination.")
    if EMAIL.search(unquote(parts.path + "?" + parts.query + "#" + parts.fragment)):
        raise ValueError("Remove personal data from the destination.")
    return parts


def build(url, source="{{site_source_name}}", *, preserve_utm=False, parameters_only=False):
    parts = parse_destination(url)
    if not re.fullmatch(r"(?:[\w.-]{1,50}|\{\{site_source_name\}\})", source):
        raise ValueError("Use a short static source or {{site_source_name}}.")
    existing = parse_qsl(parts.query, keep_blank_values=True)
    managed = [(key, value) for key, value in existing if key.casefold() in KEYS]
    keep = {key.casefold() for key, _ in managed} if preserve_utm else set()
    if preserve_utm:
        if len(keep) != len(managed) or any(key != key.casefold() for key, _ in managed):
            raise ValueError("Resolve duplicate tracking parameters and use lowercase keys before preserving them.")
        if any(key == "meta_ad_id" and value != "{{ad.id}}" for key, value in managed):
            raise ValueError("The existing meta_ad_id must be {{ad.id}}. Remove it or allow replacement.")
    elif parameters_only and managed:
        raise ValueError("Remove existing tracking keys or use --preserve-utm to avoid duplicates.")
    query = [] if parameters_only else [
        (key, value) for key, value in existing if preserve_utm or key.casefold() not in KEYS
    ]
    query.extend((key, source if key == "utm_source" else value) for key, value in TEMPLATE if key not in keep)
    result = urlencode(query, safe="{}.")
    if parameters_only:
        return result
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", result, parts.fragment))


def selftest():
    url = build("example.com/offer?ref=x&code=PIX10&utm_source=old")
    assert url.startswith("https://example.com/offer?ref=x&code=PIX10&utm_source={{site_source_name}}&utm_medium=paid_social")
    assert "utm_content={{ad.name}}" in url and "meta_ad_id={{ad.id}}" in url and "old" not in url
    for bad in ("http://127.0.0.1/offer", "http://localhost/offer", "https://example.com/?cpf=123"):
        try:
            build(bad)
            raise AssertionError(f"Expected rejection for {bad}")
        except ValueError:
            pass
    print("utm.py selftest OK")


def main(argv=None):
    configure_stdout()
    if argv is None and "--selftest" in sys.argv:
        return selftest()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--source", default="{{site_source_name}}")
    parser.add_argument("--preserve-utm", action="store_true")
    parser.add_argument("--parameters-only", action="store_true", help="Print only additions for the Meta tracking field.")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.url:
        parser.error("provide a destination URL or --selftest")
    try:
        output = build(args.url, args.source, preserve_utm=args.preserve_utm, parameters_only=args.parameters_only)
    except ValueError as exc:
        parser.error(str(exc))
    if args.format == "json":
        print(emit_json({
            "schema_version": SCHEMA_VERSION,
            "mode": "parameters_only" if args.parameters_only else "full_url",
            "source": args.source,
            "output": output,
        }))
    else:
        print(output)


if __name__ == "__main__":
    main()
