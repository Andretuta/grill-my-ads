# ROI by ad, export bridge, unit economics, and budget pacing

Compare **Meta media spend** (reconciled to actual billed cash cost) against **business-observed outcomes** (checkout or CRM). Confirm event definition, revenue basis, timezone, attribution cohort/window, conversion lag, billing tax basis, and decision thresholds before comparing sources. Run separate reports per funnel stage (e.g. WhatsApp conversations → qualified leads → paid sales) so every cost uses its own denominator.

---

## 1. Prepare inputs: 1-command bridge (`meta_export_bridge.py`) or manual `normalize_csv.py`

1. Export ad-level Meta spend preserving exact `account_id`, `ad_id` (as text — never let Excel turn 18-digit IDs into `1,20215E+17`), `ad_name`, `spend`, and `meta_results`.
2. Export business outcomes from checkout or CRM for the same period, currency, timezone, and event. Omit PII (names, phones, emails, CPF). Use explicit `0` for confirmed zero, blank for missing, keep rows with no join key as `unattributed`, and tag confirmed other channels as `non_meta`.
3. **Fast path — `scripts/meta_export_bridge.py` (zero hand-written `map.json`):**
   - Built-in `--preset` profiles for real exports: **`meta-ads-ptbr`**, **`meta-ads-en`**, **`hotmart`**, **`kiwify`**, **`eduzz`**, **`shopify`**, **`nuvemshop`**, **`rdstation`**, **`kommo`**.
   - Auto-inspect any unfamiliar CSV/TSV first with `--inspect-csv <file.csv>` (detects delimiter `,`/`;`/`\t`, UTF-8 BOM, decimals, embedded currency `R$`/`$`/`€`, `-`/`--` cells, Meta summary rollup rows, and Excel scientific-notation ID corruption, outputting a reviewable `map.json`).
   - Supports extracting `ad_id` from Brazilian infoproduct tracking fields (`src` / `sck` / `xcod`) and audited `--skip-rollup-rows` (logged in diagnostics as `meta_summary_row`).
4. **Manual path — `scripts/normalize_csv.py`:**
   ```bash
   python scripts/normalize_csv.py --kind meta --input meta-export.csv --map meta-map.json --output meta.csv --diagnostics meta-diagnostics.json
   python scripts/normalize_csv.py --kind biz --input crm-export.csv --map crm-map.json --output biz.csv --diagnostics crm-diagnostics.json
   ```
   `normalize_csv.py` handles UTF-8 BOM, `,`/`;`/`\t` delimiters, embedded currency symbols (`R$`, `$`, `€`), `-`/`--` cells, flags Excel scientific-notation IDs, converts timestamps safely for Python 3.9+, and emits 2026 attribution window warnings in diagnostics. Any rejected line exits with status `2` without overwriting prior output.

| Granularity | Required evidence |
|---|---|
| `summary` | Single row per scoped account + ad for the report period |
| `daily` | `row_start == row_end` per day; business days cover the entire declared window |
| `breakdown` | `row_start`, `row_end`, one `breakdown_dimension`, disjoint `breakdown_value` slices |

---

## 2. Read the ROI report (`scripts/roi.py`)

**Brazil BRL billing example (Jan 2026 pass-through: 12.15% *por dentro* = `--tax-base total` → 13.83% *por fora* on media):**

```bash
python scripts/roi.py report --meta examples/roi/meta.csv --biz examples/roi/biz.csv --margin 0.49 --tax 0.1215 --tax-base total --billing media_exclusive --lag-days 7 --min-days 7 --min-results 5 --min-coverage 0.9 --min-zero-spend 150
```

Supports `--format md|json` (default `md`). Check [regional-brazil.md](regional-brazil.md) and confirm the exact billing rate on the account's real **NFS-e**:
- `--billing media_exclusive`: input spend excludes taxes/fees (standard Meta Ads Manager export).
  - `--tax-base total` **(Brazil 2026 standard — *por dentro*)**: `paid = media ÷ (1 − rate)` (R$ 1,000 media → R$ 1,138.30 billed; R$ 1,000 prepaid Pix → R$ 878.50 media).
  - `--tax-base media` (*por fora* additive fee): `paid = media × (1 + rate)`.
- `--billing inclusive`: input spend is already the billed cash total (tax is never added again).

| Metric | Meaning |
|---|---|
| **CPA** | Billed cash cost ÷ observed business results |
| **ROAS** | Observed business revenue ÷ billed cash cost |
| **Breakeven ROAS** | `1 ÷ contribution margin` (on identical revenue basis) |
| **Contribution after ads** | `Observed revenue × contribution margin − billed cost` |
| **Cost / retained** | Billed cost ÷ customers still meeting the retention definition |
| **Meta / business** | Meta-attributed results ÷ observed business results (where metadata align) |
| **MER** | Total business revenue ÷ total all-channel marketing spend (`--total-revenue` + `--total-marketing-spend`) |

### Coverage, maturity & 2026 attribution guardrails
- **Bidirectional join coverage (`--min-coverage`):** `roi.py` checks **all three** ratios against `--min-coverage`: Meta ad-count share, Meta spend share, **and** business result share (`matched_results ÷ (matched_results + unattributed_and_unmatched_results)`). One small unattributed CRM row no longer blocks verdicts when overall bidirectional coverage meets `--min-coverage` (while still reporting every gap transparently).
- **Unified maturity rule:** Converts `extracted_at` into `timezone` (warning if Windows lacks `tzdata`) and requires `period_end + lag_days + 1` full calendar days before issuing directional verdicts (`SCALE` at ROAS ≥ 1.25× breakeven, `KEEP` at breakeven to <1.25×, `CUT/FIX` below breakeven; or CPA-based `KEEP` / `WATCH` / `CUT/FIX` when revenue/margin are absent).
- **2026 Attribution Series-Break Warning:** Automatically warns if `attribution_window` uses deprecated `7d_view`/`28d_view` (removed Jan 12, 2026) or spans **`2026-03-01`** (Meta's Click-Through vs 1-day Engage-Through / 5s video split).

---

## 3. Unit economics with Brazil payment mix (`scripts/unit_economics.py` v2)

```bash
python scripts/unit_economics.py examples/roi/unit-economics.json --format md
```

Supports both simple single-checkout inputs and detailed **`payment_mix`** arrays (e.g. `pix`, `credit_card`, `boleto` with `share`, `fee_rate`, `installment_anticipation_rate`, `expiration_or_unpaid_rate`, `refund_rate`), optional `whatsapp_followup_cost_per_acquired`, and **`ad_billing_tax_rate` + `tax_base`** (e.g. `0.1215` + `"total"` for Brazil), returning cleanly rounded **`max_cpa_billed`** (cash) and **`max_cpa_media`** (Ads Manager target) plus gross/net breakeven ROAS and subscription LTV:CAC / payback month.

---

## 4. Budget pacing, +75% daily flexibility & Pix recharge risk (`scripts/budget_pacing.py`)

```bash
python scripts/budget_pacing.py --input examples/roi/pacing.json --format md
```

Tracks `spend_to_date`, `days_elapsed`, `total_days`, `target_total`, `daily_budget`, `budget_sharing`, and `prepaid_balance` (with `daily_tax_rate`, `tax_base`, and `safety_buffer_days`). Projects end-of-period spend, models **Meta's +75% daily / 7× weekly cap** (or **210% daily / 8.4× weekly** with budget sharing) to flag monthly ceiling overshoot risk, and calculates the **critical prepaid Pix recharge date** so accounts never hit zero balance and reset learning. Also pair with `scripts/budget.py gross --preset br-2026` and `scripts/budget.py ladder --allow-aggressive-step`.
