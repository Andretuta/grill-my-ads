# Export Bridge Examples (`meta_export_bridge.py`)

Sanitized fixtures modeled after real exports from **Meta Ads Manager (PT-BR and EN)**, **Hotmart**, **Kiwify**, **Shopify**, and **Kommo CRM**. All IDs, transactions and amounts are fictional, with zero personal data.

## Files

| Fixture | Preset | Demonstrates |
|---|---|---|
| [meta-ads-ptbr.csv](meta-ads-ptbr.csv) | `meta-ads-ptbr` | UTF-8 BOM, `;` delimiter, `R$` currency symbols, `-` placeholder cell, Meta summary rollup row |
| [meta-ads-en.csv](meta-ads-en.csv) | `meta-ads-en` | Comma CSV, `$` currency symbols, English headers, Meta `All` rollup row |
| [hotmart-sales.csv](hotmart-sales.csv) | `hotmart` | `ad_id` extraction from `Origem de Checkout (SRC)` (`meta\|camp_nov\|ad_00101`), filtering `Pix Expirado`/`Reembolsado`, retaining 1 unattributed row |
| [kiwify-sales.csv](kiwify-sales.csv) | `kiwify` | `ad_id` extraction from `Tracking src` (`fb_meta_ad_id=00101` & `ig\|broad\|00102`), filtering `waiting_payment` |
| [shopify-orders.csv](shopify-orders.csv) | `shopify` | `meta_ad_id` extraction from `Landing site` URL query, filtering `pending` orders |
| [kommo-deals.csv](kommo-deals.csv) | `kommo` | CRM stage filtering (`--stage "Venda ganha"`), BRL revenue aggregation by `meta_ad_id` |

## Run from the repository root

Inspect a raw export and emit a reviewable `map.json`:
```bash
python scripts/meta_export_bridge.py --inspect-csv examples/roi/bridge/meta-ads-ptbr.csv --format md
```

Normalize Meta PT-BR + Hotmart in one command each (into a temporary directory) and run `roi.py`:
```bash
python -c "from pathlib import Path; Path('tmp-bridge').mkdir(exist_ok=True)"
python scripts/meta_export_bridge.py --preset meta-ads-ptbr --input examples/roi/bridge/meta-ads-ptbr.csv --output tmp-bridge/meta-ptbr.csv --diagnostics tmp-bridge/meta-ptbr-diag.json --period-start 2026-11-01 --period-end 2026-11-07 --extracted-at 2026-11-16T12:00:00-03:00 --skip-rollup-rows
python scripts/meta_export_bridge.py --preset hotmart --input examples/roi/bridge/hotmart-sales.csv --output tmp-bridge/hotmart.csv --diagnostics tmp-bridge/hotmart-diag.json --account-id 009876 --period-start 2026-11-01 --period-end 2026-11-07 --extracted-at 2026-11-16T12:00:00-03:00
python scripts/roi.py report --meta tmp-bridge/meta-ptbr.csv --biz tmp-bridge/hotmart.csv --tax 0.1215 --tax-base total --margin 0.70 --lag-days 7 --min-days 7 --min-results 2 --min-coverage 0.75 --min-zero-spend 100
python -c "import shutil; shutil.rmtree('tmp-bridge', ignore_errors=True)"
```

Other presets (`meta-ads-en`, `kiwify`, `shopify`, `kommo`) follow the exact same pattern:
```bash
python -c "from pathlib import Path; Path('tmp-bridge').mkdir(exist_ok=True)"
python scripts/meta_export_bridge.py --preset meta-ads-en --input examples/roi/bridge/meta-ads-en.csv --output tmp-bridge/meta-en.csv --diagnostics tmp-bridge/meta-en-diag.json --currency USD --timezone UTC --period-start 2026-11-01 --period-end 2026-11-07 --extracted-at 2026-11-16T12:00:00Z --skip-rollup-rows
python scripts/meta_export_bridge.py --preset shopify --input examples/roi/bridge/shopify-orders.csv --output tmp-bridge/shopify.csv --diagnostics tmp-bridge/shopify-diag.json --account-id 004567 --currency USD --timezone UTC --period-start 2026-11-01 --period-end 2026-11-07 --extracted-at 2026-11-16T12:00:00Z
python scripts/meta_export_bridge.py --preset kiwify --input examples/roi/bridge/kiwify-sales.csv --output tmp-bridge/kiwify.csv --diagnostics tmp-bridge/kiwify-diag.json --account-id 009876 --period-start 2026-11-01 --period-end 2026-11-07 --extracted-at 2026-11-16T12:00:00-03:00
python scripts/meta_export_bridge.py --preset kommo --input examples/roi/bridge/kommo-deals.csv --output tmp-bridge/kommo.csv --diagnostics tmp-bridge/kommo-diag.json --account-id 009876 --stage "Venda ganha" --period-start 2026-11-01 --period-end 2026-11-07 --extracted-at 2026-11-16T12:00:00-03:00
python -c "import shutil; shutil.rmtree('tmp-bridge', ignore_errors=True)"
```
