# `/grill-my-ads audit` — read-only account & signal audit

Checklist & scoring adapted from claude-ads (MIT, © 2026 agricidaniel / tododeia.com), upgraded for 2026 Meta architecture (Andromeda/GEM/Lattice, `advantage_state_info`, 2026 attribution windows, `Core Setup`, and DPA catalogs). **Strictly read-only:** no `create/update/activate/delete`. Every proposed action requires separate user approval.

---

## Steps
1. **Context:** `ads_get_ad_accounts` → select account (ask if >1). Pull `ads_insights_advertiser_context`.
2. **Pull live data** (validate fields via `ads_get_field_context` first; cap pagination and report truncation):
   - `ads_get_ad_entities level=campaign|adset|ad date_preset=last_28d` with spend, impressions, reach, frequency, link CTR, CPC, CPM, results, cost per result, `effective_status`, learning status, delivery fatigue flags (`Creative Limited` / `Creative Fatigue`), **`advantage_state_info`** (all 4 subfields), and attribution specs.
   - `ads_get_datasets` → `ads_get_dataset_details`, `ads_get_dataset_quality` (EMQ), `ads_get_dataset_stats`. Compare `server_last_fired_time` with `last_fired_time` and split events per day by `aggregation=event_source` to catch a server feed that stopped. Confirm Data Source Categories (`Core Setup`) if in Health & Wellness.
   - `ads_insights_performance_trend`, `ads_insights_anomaly_signal`, `ads_insights_industry_benchmark`, `ads_insights_auction_ranking_benchmarks`.
   - `ads_get_errors`, `ads_account_get_activity_logs` (filter specifically for the **5 deterministic learning-reset triggers**: targeting edits, creative adds/edits, optimization event changes, bid strategy changes, and pauses ≥7 days), `ads_get_opportunity_score`.
   - Creatives & Catalogs: `ads_get_creatives` (formats, count per ad set, `degrees_of_freedom_spec` opt-outs, age); for e-commerce DPA run `scripts/catalog_qa.py` alongside `ads_catalog_get_diagnostics` and `ads_catalog_get_dynamic_ads_health`.
3. **Evaluate every check** as `pass`, `warning`, `fail`, `unknown`, or `not_applicable`, recording `reason` and `source`. Include optional numeric **`fix_minutes`** (≤15 min on a `critical` or `high` failure surfaces it under **Quick wins**!).
4. **Build `checks.json`** and score with `python <skill-dir>/scripts/audit_score.py examples/audit/checks.json` (supports `--format md|json`).
   - **Important schema rule:** Compliance checks (`C01`–`C03`) are scored inside `"category": "structure"` (use `"category": "structure"` explicitly; `audit_score.py` also accepts `"compliance"` as an alias mapped into `"structure"` with an informative note).
5. **Present:** Score (provisional if any check is `unknown` or category missing), check & category coverage, Quick wins (`fix_minutes <= 15`), missing evidence, and prioritized recommendations. Save only to an explicitly agreed path.
   - No active campaigns? Skip to setup readiness (pixel/CAPI, EMQ, domain, Page/IG/WhatsApp, billing/taxes, catalog) and recommend `/grill-my-ads`.
6. **Optional field pass:** when the user asks which good practices the account applies, or wants the landing pages reviewed, run the unscored 19-heuristic [field playbook](field-playbook.md) after the score.

---

## Checks (`id` · `category` · `severity` · pass rule)

### Pixel / CAPI / Signal Resilience (`"category": "pixel_capi"`, weight 30%)
| ID | Sev | Pass rule |
|---|---|---|
| M01 | Critical | Test event observed on key pages/destinations with expected name, parameters, and **confirmed-payment trigger** (not firing `Purchase` on unpaid "Pix Gerado") |
| M02 | Critical | Server-side CAPI test event received (including **Business Messaging CAPI** with `ctwa_clid` for Cloud API WhatsApp where applicable) |
| M03 | Critical | Browser Pixel + server CAPI share matching `event_name` and `event_id` with verified deduplication |
| M04 | Critical | **EMQ audit:** core 4 identifiers (`em`, `ph` SHA-256; `fbc`, `fbp` **unhashed**) + `external_id` + end-user `client_ip_address`/`client_user_agent` (never cloud server IP) verified against diagnostics and account history |
| M05 | High | Domain verified in Business Manager and **Data Source Categories (`Core Setup`)** checked for unexpected Health & Wellness restrictions |
| M07 | High | Standard events used cleanly (`Purchase`, `Lead`, `LeadSubmitted`, `InitiateCheckout`) |
| M10 | Medium | Event freshness meets funnel lag SLA; for DPA/Catalog, `catalog_qa.py` confirms **≥90% `content_ids` match rate** and **≤20% out-of-stock** |
| M-SG1 | Critical | **Server feed alive:** `server_last_fired_time` keeps pace with `last_fired_time` and the daily `event_source` split shows no day where server events drop to zero while browser events continue (a site endpoint answering 2xx is not evidence that Meta received the event) |
| M-SG2 | High | **Optimization event means the outcome:** it fires on the confirmed result; when it fires on a tap (outbound or "join group" button), results are reconciled with the real outcome count and any `results > landing page views` is explained |

### Creative (`"category": "creative"`, weight 30%)
| ID | Sev | Pass rule |
|---|---|---|
| M25 | Critical | Intentional format mix (static + video/UGC + Partnership Ads where eligible) suits planned placements and budget |
| M26 | High | Active creative variant count matches budget capacity (`creative_matrix.py` budget-vs-signal check) |
| M27 | High | 9:16 assets present for Reels/Stories respecting **official `950×979 px` safe zone** (bottom 35%/672px & Reels bottom-right stack) and 4:5 for Feed (`creative_qa.py`) |
| M28 | Critical | **Native fatigue flags** (`Creative Limited` / `Creative Fatigue`) and per-ad decay (`fatigue_radar.py`) reviewed on mature delivery |
| M29 | High | Hook Rate (`3s/imp`) & Hold Rate (`ThruPlay/3s`) evaluated from summed totals against the ad's own baseline and equivalent formats |
| M31 | High | Native UGC and creator Partnership Ads (`facebook_partnership_ad`) evaluated alongside brand assets |
| M-AN1 | Critical | Concepts genuinely diverse under Andromeda/GEM (pairwise similarity ≤0.75 in `creative_matrix.py`; no cosmetic-only iterations; TOFU coverage for broad campaigns) |
| M-CR1 | High | Refresh cadence matches format lifespan (Reels 7–14d vs static 14–28d at scale) and real production bandwidth |
| M-CR2 | High | Prospecting frequency interpreted jointly with spend, CPM, placement mix, and business CPA (`fatigue_radar.py`) |
| M-CR4 | High | Link CTR and `LPV / link_clicks` compared to account's comparable baseline (isolating page leak vs ad fatigue) |

### Structure & Compliance (`"category": "structure"`, weight 20%)
| ID | Sev | Pass rule |
|---|---|---|
| M11 | High | Account consolidation / segmentation justified; `advantage_state_info` (all 4 subfields) inspected rather than assumed |
| M12 | High | CBO/ABO and daily vs lifetime structure fit budget and pacing (`budget_pacing.py`, accounting for +75% daily / 7× weekly flexibility) |
| M13 | Critical | Delivery and *Learning Limited* status reviewed in context |
| M14 | High | Activity logs show no needless resets across the **5 deterministic learning-reset triggers** (targeting, creative, optimization event, bid strategy, pause ≥7 days incl. prepaid Pix stockouts) |
| M17 | High | Budget supports a documented volume scenario (`budget.py min`) and real billed cost incl. regional taxes (`--tax-base total` in Brazil) |
| M18 | High | ODAX objective and destination match the verified business outcome |
| M33 | Medium | Advantage+ Placements active (`advantage_placement_state: ENABLED`) unless manual exclusions are evidence-backed |
| M35 | High | **2026 Attribution hygiene:** active windows use supported specs (no deprecated `7d_view`/`28d_view`), Click-Through vs 1-day Engage-Through (video ≥5s) documented, and pre/post March 2026 comparisons flagged |
| M36 | High | Bid strategy sane (no bid/cost cap starving delivery; no cap conflicts with Incremental Attribution) |
| M39 | Medium | Consistent UTMs (`meta_ad_id={{ad.id}}`) verified through checkout (`landing_check.py`) with zero PII in URLs |
| M40 | Medium | Testing goals and SME vs Enterprise incrementality eligibility reviewed (`test_plan.py` / `ads_experiment_check_eligibility`) |
| M-ST1 | High | Approved spend ceiling and billing basis (media vs invoiced total) reconciled with cash economics |
| C01 | Critical | `"category": "structure"` — Special Ad Category declared & targeting compliant (plus Brazil Bets SPA/MF 1.964/2026 & financial verification where applicable) |
| C02 | High | `"category": "structure"` — Zero `policy_lint.py` HIGH findings on active copy; Advantage+ Creative granular `degrees_of_freedom_spec` opt-outs confirmed for regulated brands |
| C03 | Medium | `"category": "structure"` — AI provenance and `self_ai_disclosure` decided against live account schema |

### Audience (`"category": "audience"`, weight 20%)
| ID | Sev | Pass rule |
|---|---|---|
| M19 | High | Audience overlap reviewed for redundant auction competition vs intentional separation |
| M21 | Medium | Lookalike inputs are eligible and aligned with real business value (not unpaid Pix/low-quality leads) |
| M22 | Medium | Advantage+ Audience state (`advantage_audience_state`) tested or intentionally constrained with documented reason |
| M23 | High | Prospecting exclusions (recent buyers / active subscribers) match acquisition vs retention strategy |
| M24 | High | First-party lists fresh, hashed offline via `audience_hash.py` with documented legal basis (consent or ANPD 3-step LIA; zero sensitive data on legitimate interest) and opt-out suppression |

---

## Scoring rules (`scripts/audit_score.py`)

Within each category, points (`pass=1`, `warning=0.5`, `fail=0`) are weighted by severity (`critical=5`, `high=3`, `medium=1.5`, `low=0.5`). Categories combine at **30% pixel_capi / 30% creative / 20% structure / 20% audience** (normalized over eligible scored categories). Any `unknown` check or missing category makes the score **provisional** and withholds the letter grade (`A ≥ 90`, `B ≥ 75`, `C ≥ 60`, `D ≥ 40`, `F < 40`). Quick wins list `critical`/`high` failures with `fix_minutes <= 15`.
