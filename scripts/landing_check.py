#!/usr/bin/env python3
"""Check HTTP redirects of a user-provided public landing URL and its tracking."""
import argparse
from collections import Counter
import http.client
import ipaddress
import socket
import ssl
import sys
from urllib.parse import parse_qsl, quote, unquote, urljoin, urlsplit

from _cli import SCHEMA_VERSION, configure_stdout, emit_json, is_public_host
from utm import EMAIL, KEYS, parse_destination

REDIRECTS = {301, 302, 303, 307, 308}
TUNNEL_PREFIXES = (ipaddress.ip_network("2001::/32"), ipaddress.ip_network("2002::/16"))
GLOBAL_V6 = ipaddress.ip_network("2000::/3")
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Observed redirects and manual checkout URLs legitimately carry ephemeral session/click params
# (code, token, session_id, sig, fbclid), which are ignored and never echoed; PII and credentials remain blocked.
OBSERVED_BLOCKED_KEYS = frozenset({
    "access_token", "api_key", "apikey", "auth", "authorization",
    "celular", "cnpj", "cpf", "email", "jwt", "nome", "password",
    "phone", "secret", "telefone", "whatsapp", "x-amz-signature",
})


def parse_observed_destination(url):
    """Validate an observed redirect or checkout URL while allowing benign session/click query params."""
    if not isinstance(url, str) or not url or "\\" in url:
        raise ValueError("Provide a valid observed destination URL.")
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
        raise ValueError("The destination resolves to a non-public host.")
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(key.casefold() in OBSERVED_BLOCKED_KEYS for key, _ in query):
        raise ValueError("Remove credentials and personal fields from the observed destination.")
    if EMAIL.search(unquote(parts.path + "?" + parts.query + "#" + parts.fragment)):
        raise ValueError("Remove personal data from the observed destination.")
    return parts


def public_addresses(host, port):
    addresses = []
    for family, kind, protocol, _, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(address[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if (not ip.is_global or ip.is_multicast or ip.is_reserved
                or (ip.version == 6 and (ip not in GLOBAL_V6 or any(ip in prefix for prefix in TUNNEL_PREFIXES)))):
            raise ValueError("The destination resolves to a non-public address.")
        entry = (family, kind, protocol, address)
        if entry not in addresses:
            addresses.append(entry)
    if not addresses:
        raise OSError("There are no public addresses for the destination.")
    return addresses


def fetch_status(parts, timeout, *, user_agent=DEFAULT_USER_AGENT):
    """Pin the resolved public address while preserving TLS hostname verification."""
    host = parts.hostname.encode("idna").decode("ascii")
    expected_port = 443 if parts.scheme == "https" else 80
    port = parts.port or expected_port
    if port != expected_port:
        raise ValueError("Use the standard port for HTTP or HTTPS.")
    addresses = public_addresses(host, port)
    sock = None
    for family, kind, protocol, address in addresses[:3]:
        candidate = socket.socket(family, kind, protocol)
        try:
            candidate.settimeout(timeout)
            candidate.connect(address)
            sock = candidate
            break
        except OSError:
            candidate.close()
    if sock is None:
        raise OSError("Could not connect to a resolved public address.")
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        if parts.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        connection.sock = sock
        path = quote(parts.path or "/", safe="/%:!$&'()*+,;=@~")
        if parts.query:
            path += "?" + quote(parts.query, safe="=&%:!$'()*+,;/?@~")
        host_header = f"[{host}]" if ":" in host else host
        connection.request("GET", path, headers={
            "Host": host_header,
            "User-Agent": user_agent,
            "Connection": "close",
        })
        response = connection.getresponse()
        try:
            return response.status, response.getheader("Location")
        finally:
            response.close()
    finally:
        connection.close()
        sock.close()


def _tracked_keyset(extra_tracking_keys):
    keys = {key.casefold() for key in KEYS}
    if extra_tracking_keys:
        if isinstance(extra_tracking_keys, str):
            raw_keys = [item.strip() for item in extra_tracking_keys.split(",") if item.strip()]
        else:
            raw_keys = [str(item).strip() for item in extra_tracking_keys if str(item).strip()]
        for item in raw_keys:
            if item.casefold() in OBSERVED_BLOCKED_KEYS:
                raise ValueError(f"Tracking key {item!r} cannot be a personal or secret field.")
            keys.add(item.casefold())
    return frozenset(keys)


def tracking(parts, tracked_keys=None):
    allowed = KEYS if tracked_keys is None else tracked_keys
    return Counter(
        (key.casefold(), value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.casefold() in allowed
    )


def missing_tracking(expected, actual):
    return sorted({key for key, _ in (expected - actual)})


def site_and_path(parts):
    return f"{parts.scheme}://{parts.netloc}{parts.path or '/'}"


def check(url, *, observed_checkout=None, timeout=5.0, max_redirects=6, fetch=None,
          extra_tracking_keys=None, user_agent=DEFAULT_USER_AGENT):
    if not 0 < timeout <= 30 or not 0 <= max_redirects <= 10:
        raise ValueError("Use a timeout of 0–30 seconds and 0–10 redirects.")
    tracked_keys = _tracked_keyset(extra_tracking_keys)
    fetcher = fetch if fetch is not None else (lambda parts, to: fetch_status(parts, to, user_agent=user_agent))
    current = parse_destination(url)
    expected = tracking(current, tracked_keys)
    steps = []
    seen = set()
    for redirect_count in range(max_redirects + 1):
        if current.geturl() in seen:
            raise ValueError("A redirect loop was detected.")
        seen.add(current.geturl())
        status, location = fetcher(current, timeout)
        steps.append({"destination": site_and_path(current), "status": status,
                      "missing_or_changed": missing_tracking(expected, tracking(current, tracked_keys))})
        if status not in REDIRECTS:
            break
        if not location or redirect_count == max_redirects:
            raise ValueError("The redirect chain ended without a destination or exceeded the limit.")
        redirected = parse_observed_destination(urljoin(current.geturl(), location))
        if current.scheme == "https" and redirected.scheme == "http":
            raise ValueError("A redirect downgrades HTTPS to HTTP.")
        current = redirected

    result = {
        "schema_version": SCHEMA_VERSION,
        "steps": steps,
        "final_destination": site_and_path(current),
        "http_ok": 200 <= status < 300,
        "tracking_observed": bool(expected),
        "tracked_keys_checked": sorted({key for key, _ in expected}),
        "tracking_preserved_to_landing": not steps[-1]["missing_or_changed"] if expected else None,
        "checkout": {"status": "not_observed"},
    }
    if observed_checkout:
        checkout = parse_observed_destination(observed_checkout)
        missing = missing_tracking(expected, tracking(checkout, tracked_keys))
        result["checkout"] = {
            "status": "manual_url_comparison",
            "destination": site_and_path(checkout),
            "missing_or_changed": missing,
            "tracking_preserved": not missing if expected else None,
        }
    return result


def main(argv=None):
    configure_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Public landing URL with non-personal sample tracking parameters.")
    parser.add_argument("--observed-checkout", help="Optional checkout URL from a manual test. Makes no checkout request.")
    parser.add_argument("--extra-tracking-keys", help="Comma-separated extra tracking keys to verify (e.g. src,sck,xcod).")
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, help="HTTP User-Agent header.")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--max-redirects", type=int, default=6)
    args = parser.parse_args(argv)
    try:
        report = check(
            args.url,
            observed_checkout=args.observed_checkout,
            timeout=args.timeout,
            max_redirects=args.max_redirects,
            extra_tracking_keys=args.extra_tracking_keys,
            user_agent=args.user_agent,
        )
    except ValueError as exc:
        parser.error(str(exc))
    except ssl.SSLError:
        parser.error("TLS verification failed.")
    except (OSError, http.client.HTTPException):
        parser.error("The destination could not be reached or returned an invalid response.")
    print(emit_json(report))
    return int(not report["http_ok"] or report["tracking_preserved_to_landing"] is False
               or report["checkout"].get("tracking_preserved") is False)


if __name__ == "__main__":
    sys.exit(main())
