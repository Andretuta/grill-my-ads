# Creative QA, creative matrix, fatigue radar, weekly reporting & experimentation

All diagnostic and experimentation utilities run offline in Python 3.9+ stdlib only, read UTF-8 JSON (`schema_version: 1`), and output Markdown or JSON (`--format md|json`, plus `--lang en|pt` where supported). Exit code `0` means the report ran cleanly (even with review items); exit code `2` means invalid input or security block (e.g. path traversal).

```sh
python scripts/creative_qa.py --manifest examples/diagnostics/creative.json
python scripts/creative_matrix.py --manifest examples/diagnostics/creative-matrix.json
python scripts/fatigue_radar.py --series examples/diagnostics/fatigue-series.json
python scripts/weekly_report.py --previous examples/diagnostics/previous-week.json --current examples/diagnostics/current-week.json
python scripts/test_plan.py --plan examples/diagnostics/test-plan.json
python scripts/test_eval.py --results examples/diagnostics/test-eval.json
```

---

## 1. Creative QA (`scripts/creative_qa.py` v2)

Inspects local videos (via `ffprobe` when on `PATH`), **static images in pure stdlib** (binary header parsing for PNG `IHDR`, JPEG `SOF0/1/2`, WebP `VP8/VP8L/VP8X` — zero Pillow dependency), copy lengths, text compliance (`policy_lint.py`), and placement safe zones.

- **Security boundary:** All `videos` and `images` paths must stay strictly inside the manifest directory (`resolved.relative_to(manifest_dir)` — path traversal like `../../` exits with code `2`).
- **Placement profiles & official Meta `SAFE_ZONES` (pixels):**

| Profile | Target Ratio / Size | Duration Default | Official Safe Zone Returned in Output |
|---|---|---|---|
| `reels`, `stories` | `9:16` · `1080×1920` | `9–20 s` (or `duration_profile`: `bumper` `3–8 s`, `ugc_long` `20–60 s`) | **`950 × 979 px`** (`x=65, y=269`, top 14% / 269 px, bottom 35% / 672 px, sides 6% / 65 px) + extra warning to keep hooks/captions clear of the **Reels bottom-right action stack** |
| `feed` | `4:5` · `1080×1350` | `≤ 30 s` (configurable via `duration_profile`) | Full frame in-feed; **`1012 × 1230 px`** (`x=34, y=60`) central safe box for Instagram 3:4 profile grid |
| `square_fallback` | `1:1` · `1080×1080` | `≤ 30 s` | ≥5% edge breathing room |

- **Additional checks:** Advisory Meta copy-length limits (`primary ≤ 125`, `headline ≤ 40`, `description ≤ 30`), `possible_cosmetic_iteration` alert when ≥2 concepts share angle + format + spokesperson, and `--lang pt|en` (default `pt` for backward compatibility). Always pair with visual `ads_get_ad_preview` review (rights, audio sync, claims, AI disclosure, destination).

---

## 2. Andromeda Creative Matrix (`scripts/creative_matrix.py`)

Evaluates concept portfolios before launch (`name`, `awareness` from `unaware` to `most_aware`, `motivator`, `angle`, `format`, `hook_type`, `persona`, `offer_lever`, plus optional `audience_type`, `daily_budget`, `target_cpa`, `evaluation_days`):
- **False diversification:** Computes pairwise attribute overlap; flags pairs with similarity **`> 0.75`** as cosmetic iterations likely to cluster under the same Andromeda/Entity ID signals.
- **Funnel coverage gap:** Flags `broad` / `cold` campaigns lacking `unaware` or `problem_aware` concepts (or <2 awareness levels across ≥3 concepts).
- **Budget-vs-variant fragmentation:** Checks `total_budget ÷ (target_cpa × concept_count)` and warns when too many variants dilute learning signal.

---

## 3. Per-Ad Fatigue & Funnel Leak Radar (`scripts/fatigue_radar.py`)

Ingests daily or weekly per-ad time series (`ad_id`, `spend`, `impressions`, `reach`, `frequency`, `link_clicks`, `landing_page_views`, `video_3s_views`, `thruplays`, `results`, `revenue`, and optional native `delivery_fatigue_status`: `Creative Limited` / `Creative Fatigue`). Compares each ad's recent window against **its own mature peak/baseline** (never arbitrary global cutoffs), recomputing every rate from summed numerators/denominators, and classifies into 1 of 5 states:
1. `healthy` — performance holds on mature signal.
2. `creative_fatigue` — rising frequency + declining Hook Rate / Link CTR while CPM stays stable, or confirmed native `Creative Fatigue`.
3. `auction_inflation` — rising CPM pushing CPA up while Hook, CTR, `LPV/link_clicks`, and CVR hold steady.
4. `landing_or_checkout_leak` — healthy CTR while `LPV/link_clicks` or `results/LPV` drops sharply.
5. `insufficient_signal` — below declared minimum impressions/spend/periods.

---

## 4. Weekly Report (`scripts/weekly_report.py` v2)

Compares two non-overlapping, same-length, same-start-weekday windows (`previous` and `current`) with identical `account_id`, `source`, `currency`, `timezone`, `report_time_basis`, `filters`, and `breakdown` (`none` | `platform` | `placement`).
- **Breakdown & maturity guardrails:** Explicitly flags mismatched `breakdown` granularities (`delivery_comparison_issues`), converts `captured_at` into `timezone` (with explicit warning if Windows lacks `tzdata`), and enforces unified full-calendar-day maturity (`end + lag_days + 1`).
- **Video, funnel & native fatigue metrics:** Accepts optional `reach`, `frequency`, `landing_page_views`, `video_3s_views`, `thruplays`, and `delivery_fatigue_status` (`Creative Limited` / `Creative Fatigue`), computing `hook_rate = video_3s_views / impressions`, `hold_rate = thruplays / video_3s_views`, and `lpv_rate = landing_page_views / link_clicks` from sums and surfacing native fatigue flags under review actions.
- **2026 Attribution Series-Break Alert:** Warns automatically if `attribution_window` uses deprecated `7d_view`/`28d_view` (removed Jan 12, 2026) or if the compared windows cross **`2026-03-01`** (Meta's split of Click-Through [link clicks only] vs 1-day Engage-Through incl. video ≥5 s) or `2026-01-12`.
- **CRM separation:** Optional `crm` block (`conversations`, `qualified_leads`, `opportunities`, `sales`, `revenue`) is kept strictly separate from Meta-attributed counts (exclude PII and chat transcripts).

---

## 5. Experiment Planning (`scripts/test_plan.py` v2) & Evaluation (`scripts/test_eval.py`)

### Test designs (`test_plan.py`)
| Type | Design & Interpretation |
|---|---|
| `single_variable` | Randomized control vs variants changing **one** identical variable (`fixed_settings` held constant). |
| `concept` | Randomized full-concept comparison (attribution applies to the complete bundle). |
| `incrementality` | Randomized exposed vs unexposed holdout (`assignment.holdout`) measured on `primary_metric.source_kind: "business"`. |
| `observational` | Non-randomized comparison (`assignment.method: "observational"`); generates hypotheses only. |

- **Validation & Stdlib MDE / Statistical Power:** Validates `window.timezone` (rejects invalid zones) and `planned_total > 0`. When `forecast` supplies `baseline_rate` and `expected_visitors_or_impressions_per_arm` (or `daily_exposure_by_arm`), computes two-proportion z-test **Minimum Detectable Effect (MDE)** at α=0.05 (two-sided), power=80% (`power_estimated: true`) using pure stdlib (`math.erf` + rational normal quantile) and warns whenever **relative MDE > 30%**.

### SME vs. Enterprise Incrementality Eligibility Matrix `[OF]` / `[ST]`
| Advertiser Scale (weekly conversions) | Native Meta Conversion Lift / GeoLift | Meta Incremental Attribution (ad set) | Practical Validated Proxy |
|---|---|---|---|
| **SME / Low volume (< ~100 conv./wk)** | **Typically ineligible / underpowered** (`test_plan.py` warns automatically). Wide confidence intervals make reads unusable; GeoLift also needs clean regional isolation. | Accessible *only if* `Sales`/`Engagement`/`Leads` + `Website`, **no cost/bid cap**, and advertiser accepts **immutability** after publishing ([Meta Help 2366718460372682](https://www.facebook.com/business/help/2366718460372682)). | Track **blended MER** + **new-customer MER** + structured **temporal holdout** (planned on/off or stepped spend test) reconciled via `roi.py`. |
| **Mid-market / Enterprise (≥ 100–300+ conv./wk)** | Confirm live eligibility via `ads_experiment_check_eligibility` before running Conversion Lift (`ads_experiment_lift_create_test`) or open-source [GeoLift](https://github.com/facebookincubator/GeoLift) / [Robyn](https://github.com/facebookexperimental/Robyn) MMM. | Strong candidate for randomized A/B comparison against standard 7d-click (note Haus 2026 benchmark divergence: DTC 1.38× vs omnichannel 1.02×). | Report incremental lift + uncertainty interval separately from attributed ROAS. |

### Observed Readout, SRM & 95% CI (`scripts/test_eval.py`)
Evaluates observed experiment outcomes (`control` + `variants` with `assigned_or_exposed`, `conversions`, expected traffic split, `end`, `conversion_lag_days`, `captured_at`, `timezone`):
1. **Maturity gate:** Checks `mature_after(end, lag_days)` in `timezone`; premature reads return verdict **`immature`**.
2. **Sample Ratio Mismatch (SRM) gate:** Runs a Chi-Square goodness-of-fit test against the expected split; **`p < 0.01`** returns **`srm_detected`** and blocks any winner declaration (broken randomization).
3. **Effect & 95% CI:** Computes conversion rates, absolute & relative lift, two-proportion z-score, two-sided p-value (`math.erfc`), and **95% confidence interval**, returning `winner`, `loser`, or `inconclusive`.
