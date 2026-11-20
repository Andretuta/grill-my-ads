# LGPD Zero-PII local audience hashing example (`audience_hash.py`)

Fictional Brazilian customer export demonstrating offline normalization, opt-out suppression, deduplication, ANPD/LGPD governance checks, and SHA-256 hashing for Meta `ads_update_custom_audience_users`. All emails (`@example.com`), phone numbers, names, and IDs are fictional.

## Files

| File | Purpose |
|---|---|
| [customers.csv](customers.csv) | 7 fictional customer rows: mixed Brazilian phone formats (`(11) 99999-8888`, `+5511999998888`, `011 96666-5555`, landline `(11) 3333-4444`), accented names/cities (`João`, `São Paulo`), 1 cross-format duplicate, 2 opt-out matches, and 1 mobile missing the 9th digit (`line 8`) |
| [opt-out.csv](opt-out.csv) | 2 fictional suppression entries: one uppercase email and one E.164 phone (`+5531977776666`) matching `(31) 97777-6666` in `customers.csv` |

## Run from the repository root

All commands below use a temporary folder (`tmp-privacy-demo`) and work on Linux, macOS, and Windows.

Create the temporary working folder:
```bash
python -c "from pathlib import Path; Path('tmp-privacy-demo').mkdir(exist_ok=True)"
```

### 1. Consent basis + opt-out suppression + hashed Meta payload (expected exit `0`)

```bash
python scripts/audience_hash.py --input examples/privacy/customers.csv --opt-out examples/privacy/opt-out.csv --default-country BR --legal-basis consent --consent-source checkout_marketing_optin_2026_v1 --retention-days 180 --output tmp-privacy-demo/audience-payload.json
```

What to inspect:
- `Suppressed via opt-out (pre-hash): 2` (matched across email case and Brazilian phone formatting before hashing).
- `Duplicate hashed records removed: 1` (rows 2 and 3 normalize identically to `5511999998888` and ASCII lowercase fields).
- `Hashed records ready for upload: 4`, with EMQ fill rates (`email: 100.0%`, `phone: 75.0%`, `external_id: 100.0%`, `zip: 75.0%`).
- `Row Diagnostics` reports **only** `line 8`, `field: phone`, `code: invalid_phone_br_missing_9th_digit` — zero raw PII appears anywhere in stdout, stderr, or `tmp-privacy-demo/audience-payload.json`.

### 2. Legitimate interest basis with ANPD 3-step LIA reference in JSON format (expected exit `0`)

```bash
python scripts/audience_hash.py --input examples/privacy/customers.csv --opt-out examples/privacy/opt-out.csv --default-country BR --legal-basis legitimate_interest --consent-source privacy_notice_2026_v1 --lia-ref LIA-2026-01 --retention-days 180 --format json
```

### 3. ANPD governance block: sensitive data + `legitimate_interest` (expected exit `2`)

Per the ANPD *Guia Orientativo de Legítimo Interesse* (LGPD Art. 5º II & Art. 11), sensitive personal data cannot rely on `legitimate_interest`:

```bash
python scripts/audience_hash.py --input examples/privacy/customers.csv --legal-basis legitimate_interest --consent-source privacy_notice_2026_v1 --lia-ref LIA-2026-01 --retention-days 90 --sensitive-data
```

### 4. Clean up temporary files

```bash
python -c "import shutil; shutil.rmtree('tmp-privacy-demo', ignore_errors=True)"
```

Related references: [Policy & compliance](../../references/policy-and-compliance.md) · [Guardrails](../../references/guardrails.md)
