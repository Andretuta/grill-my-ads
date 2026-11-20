# WhatsApp funnel ROI example (`normalize_csv.py` → `roi.py`)

Fictional Brazilian business: **Casa Pinho** (custom wood furniture sold via WhatsApp consultation, `BRL`, `America/Sao_Paulo`, period `2026-11-01` to `2026-11-07`, `7d_click` attribution cohort, extracted `2026-11-16`). All IDs, spend and CRM counts are fictional, and no personal data (names, phone numbers or chat logs) is included.

The raw CSVs mirror typical Brazilian exports: **UTF-8 with BOM**, semicolon (`;`) delimiter, PT-BR number formatting (`1.250,00`, `18.500,00`, `0,00`), `act_` account prefix and leading-zero IDs kept as text.

## Files

| File | Purpose |
|---|---|
| [raw-meta.csv](raw-meta.csv) | Raw Meta Ads export (3 ads, R$ 2.100,00 media spend, Meta-attributed conversations) |
| [meta-map.json](meta-map.json) | Maps `raw-meta.csv` for the **attributed conversations** report (includes `meta_results` and `event: "whatsapp_conversation"`) |
| [meta-qualified-map.json](meta-qualified-map.json) | Reuses `raw-meta.csv` for the **qualified leads** report (omits `meta_results` because Meta does not observe CRM qualification; `event: "whatsapp_qualified_lead"`) |
| [meta-sales-map.json](meta-sales-map.json) | Reuses `raw-meta.csv` for the **closed sales** report (omits `meta_results` because Meta does not observe offline CRM sales; `event: "whatsapp_sale"`) |
| [raw-crm-conversations.csv](raw-crm-conversations.csv) + [crm-conversations-map.json](crm-conversations-map.json) | CRM-attributed conversations by scoped ad ID |
| [raw-crm-qualified.csv](raw-crm-qualified.csv) + [crm-qualified-map.json](crm-qualified-map.json) | CRM qualified leads from the same cohort |
| [raw-crm-sales.csv](raw-crm-sales.csv) + [crm-sales-map.json](crm-sales-map.json) | CRM closed sales and gross revenue, plus **1 unattributed row** (`;;2;3.200,00`) to demonstrate join-coverage visibility and verdict holding |

> **Why three Meta mappings for one `raw-meta.csv`?** `roi.py` requires matching `event` metadata between Meta and business inputs and compares `Meta results` against `Business results` (`Meta/business`). Reusing `raw-meta.csv` with stage-specific mappings keeps each report on a single event and prevents dividing Meta conversations by CRM qualified leads or closed sales.

## Run from the repository root

All commands below use a temporary folder (`tmp-whatsapp-roi`) and work on Linux, macOS and Windows.

Create the temporary working folder:
```bash
python -c "from pathlib import Path; Path('tmp-whatsapp-roi').mkdir(exist_ok=True)"
```

### 1. Attributed conversations (cost per conversation)

```bash
python scripts/normalize_csv.py --kind meta --input examples/roi/whatsapp/raw-meta.csv --map examples/roi/whatsapp/meta-map.json --output tmp-whatsapp-roi/meta-conversations.csv --diagnostics tmp-whatsapp-roi/meta-conversations-diag.json
python scripts/normalize_csv.py --kind biz --input examples/roi/whatsapp/raw-crm-conversations.csv --map examples/roi/whatsapp/crm-conversations-map.json --output tmp-whatsapp-roi/crm-conversations.csv --diagnostics tmp-whatsapp-roi/crm-conversations-diag.json
python scripts/roi.py report --meta tmp-whatsapp-roi/meta-conversations.csv --biz tmp-whatsapp-roi/crm-conversations.csv --tax 0 --target-cpa 15 --lag-days 7 --min-days 7 --min-results 10 --min-coverage 1 --min-zero-spend 200
```

What to inspect:
- Join coverage is `3/3 ads (100.0%)`.
- Combined cost per attributed conversation is **BRL 10.50** (`2,100.00 / 200`), with Meta reporting `213` vs `200` CRM conversations (`1.05x`–`1.10x` per ad).
- Ad `009876/00102` appears cheapest at **BRL 7.50/conversation** (`KEEP`).

### 2. Qualified leads (cost per qualified lead)

```bash
python scripts/normalize_csv.py --kind meta --input examples/roi/whatsapp/raw-meta.csv --map examples/roi/whatsapp/meta-qualified-map.json --output tmp-whatsapp-roi/meta-qualified.csv --diagnostics tmp-whatsapp-roi/meta-qualified-diag.json
python scripts/normalize_csv.py --kind biz --input examples/roi/whatsapp/raw-crm-qualified.csv --map examples/roi/whatsapp/crm-qualified-map.json --output tmp-whatsapp-roi/crm-qualified.csv --diagnostics tmp-whatsapp-roi/crm-qualified-diag.json
python scripts/roi.py report --meta tmp-whatsapp-roi/meta-qualified.csv --biz tmp-whatsapp-roi/crm-qualified.csv --tax 0 --target-cpa 35 --lag-days 7 --min-days 7 --min-results 5 --min-coverage 1 --min-zero-spend 200
```

What to inspect:
- Combined cost per qualified lead is **BRL 35.00** (`2,100.00 / 60`).
- Ad `009876/00102` — the cheapest by conversation — is the **most expensive** by qualified lead at **BRL 50.00** (`WATCH`), while `009876/00101` (`40` qualified leads) and `009876/00103` (`8` qualified leads) both run at **BRL 31.25** (`KEEP`).
- `Meta results` and `Meta/business` stay `—` because Meta did not observe CRM qualification.

### 3. Closed sales and revenue (cost per sale + coverage gate)

```bash
python scripts/normalize_csv.py --kind meta --input examples/roi/whatsapp/raw-meta.csv --map examples/roi/whatsapp/meta-sales-map.json --output tmp-whatsapp-roi/meta-sales.csv --diagnostics tmp-whatsapp-roi/meta-sales-diag.json
python scripts/normalize_csv.py --kind biz --input examples/roi/whatsapp/raw-crm-sales.csv --map examples/roi/whatsapp/crm-sales-map.json --output tmp-whatsapp-roi/crm-sales.csv --diagnostics tmp-whatsapp-roi/crm-sales-diag.json
python scripts/roi.py report --meta tmp-whatsapp-roi/meta-sales.csv --biz tmp-whatsapp-roi/crm-sales.csv --margin 0.40 --tax 0 --lag-days 7 --min-days 7 --min-results 5 --min-coverage 1 --min-zero-spend 200
```

What to inspect:
- `tmp-whatsapp-roi/crm-sales-diag.json` exits `0` with a `warning` on line 5 (`"business row has no scoped attribution key"`), preserving the unattributed row rather than silently dropping it.
- Ad-level numbers remain visible: `009876/00101` at **BRL 125.00/sale** (`14.80x` ROAS, `observed`), `009876/00102` at **BRL 200.00/sale** (`7.50x` ROAS, `small_sample`), and `009876/00103` with confirmed **0 sales** (`zero`).
- `roi.py` computes bidirectional join coverage (`3/3 ads (100.0%)`, `100.0% spend`, and `13/15 business results (86.7%)`). Because `--min-coverage 1` requires `100%` on all three shares, `roi.py` suppresses combined CPA/ROAS/Contribution (`—`) and holds all verdicts (`HOLD (unverified join coverage)`). If the advertiser explicitly accepts `80%` minimum join coverage (`--min-coverage 0.8`), directional verdicts unlock while `Business records outside the join` still transparently reports `unattributed: 1 row(s) (line 5, 2 results)`.

### 4. Clean up temporary files

```bash
python -c "import shutil; shutil.rmtree('tmp-whatsapp-roi', ignore_errors=True)"
```

## Interpreting stage-to-stage rates and billing

- **Separate denominators:** Cost per conversation (`BRL 10.50`), cost per qualified lead (`BRL 35.00`) and cost per sale (`BRL 125.00` / `BRL 200.00` on attributed rows) answer different operational questions and must never be blended.
- **Stage-to-stage rates:** Because all three exports share the same cohort (`2026-11-01` to `2026-11-07`, `7d_click`, `America/Sao_Paulo`, extracted `2026-11-16`), attributed conversation-to-qualified rates can be compared (`00101`: `40/100 = 40.0%`; `00102`: `12/80 = 15.0%`; `00103`: `8/20 = 40.0%`). Do not finalize overall qualified-to-sale rates until the 2 unattributed sales are resolved.
- **Billing note:** `--tax 0` with `spend_basis: "media_exclusive"` is an illustrative confirmed zero-extra-fee input. For live Brazilian BRL accounts billed by *Facebook Serviços Online do Brasil* from 2026 onward (~12.15% PIS/COFINS + ISS *por dentro* = ~13.83% *por fora*), confirm the exact rate on your NFS-e and pass `--tax 0.1215 --tax-base total` (or `--billing inclusive` if your export already contains final billed amounts). See [ROI reference](../../../references/roi.md) and [Regional notes: Brazil](../../../references/regional-brazil.md).
