# DPA product feed & Catalog Match QA example (`catalog_qa.py`)

Fictional Brazilian e-commerce catalog (**Casa Exemplo**, `BRL`, `https://shop.example.com`) demonstrating Meta Commerce / Google Merchant feed validation across CSV and XML formats, plus Pixel/CAPI `content_ids` Catalog Match Rate auditing. All SKUs, URLs, and GTINs are fictional.

## Files

| File | Purpose |
|---|---|
| [feed.csv](feed.csv) | 10-SKU CSV product feed (`9 in stock`, `1 out of stock` = `10.0%`), ISO `BRL` prices, public `example.com` URLs |
| [feed.xml](feed.xml) | 5-SKU RSS 2.0 / Google Merchant XML (`g:` namespace) product feed (`4 in stock`, `1 out of stock` = `20.0%`) |
| [observed-content-ids.json](observed-content-ids.json) | 10 observed Pixel/CAPI `content_ids`: 8 match `feed.csv` and 2 legacy IDs (`SKU-LEGACY-091`, `SKU-LEGACY-092`) are unmatched (`80.0%` match rate) |

## Run from the repository root

### 1. Validate CSV product feed (expected exit `0`, `PASS`)

```bash
python scripts/catalog_qa.py --feed examples/catalog/feed.csv
```

### 2. Validate RSS/Google Merchant XML product feed as JSON (expected exit `0`, `PASS`)

```bash
python scripts/catalog_qa.py --feed examples/catalog/feed.xml --format json
```

### 3. Validate CSV feed + Pixel/CAPI Catalog Match Rate (expected exit `1`, `FAIL`)

```bash
python scripts/catalog_qa.py --feed examples/catalog/feed.csv --observed-content-ids examples/catalog/observed-content-ids.json
```

What to inspect:
- Feed schema validation passes (`10/10` valid items, `10.0%` out of stock <= `20.0%`).
- `Catalog Match Rate` is `80.0%` (`8/10`), below the `90.0%` DPA threshold, triggering `low_catalog_match_rate` and listing the 2 unmatched IDs (`SKU-LEGACY-091`, `SKU-LEGACY-092`).

Related references: [Objectives & destinations](../../references/objectives-destinations.md) · [Tracking](../../references/tracking.md)
