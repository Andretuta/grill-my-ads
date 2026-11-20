# Account structure, learning phase, pacing, fatigue, and scaling

`[OF]` Meta official documentation / engineering · `[ST]` large-sample study · `[PR]` practitioner heuristic (always label defaults and treat as hypotheses to test against account data).

---

## 1. Meta's AI stack & Performance 5 `[OF]`

Meta's ad delivery relies on **Andromeda** (Oct 2026: GPU/MTIA co-designed candidate retrieval at >1B ads/sec, +2.4% FB conversions, +6% recall), **GEM** (Nov 2025 – Oct 2026: LLM-scale foundation recommendation model & Sequence Learning, +18.9% conversions and +12% CTR globally), and **Lattice** (unified cross-surface auction ranking). Official links in [sources.md](sources.md).

**Meta Performance 5 pillars** ([Performance Marketing Hub](https://www.facebook.com/business/ads/performance-marketing)):
1. **Simplify account structure:** Fewer campaigns/ad sets so spend consolidates out of learning (Meta's published Performance 5 case summaries cite lower cost per purchase when <20% of spend sits in learning — directional platform data, not an account guarantee).
2. **Diversify creative:** Genuinely distinct concepts (angle, awareness, persona, format) so Andromeda and GEM Sequence Learning can match micro-audiences. Validate portfolios with `scripts/creative_matrix.py`.
3. **Conversions API (CAPI) + Pixel:** High EMQ (`em`, `ph`, `fbc`, `fbp`) with `event_id` deduplication — and Business Messaging CAPI (`ctwa_clid`) for WhatsApp.
4. **Creator / Partnership content:** Run creator UGC through `facebook_partnership_ad` (Meta's regional lift studies report −45% median cost per incremental purchase and +35% median incremental ROAS when allocating ~30% of spend to Partnership Ads).
5. **Validate results:** Match tests to account scale (see [creative-testing.md](creative-testing.md)).

---

## 2. Learning phase & deterministic reset triggers `[OF]`

- **Exit threshold:** Meta's official guideline is roughly **50 optimization events per ad set within 7 days** ([About the Learning Phase, ID 112167992830700](https://www.facebook.com/business/help/112167992830700)). Failure triggers *Learning Limited*.
- **Planning math (`scripts/budget.py min --cpa X`):** `(expected CPA × 50) ÷ 7` is a **planning scenario**, not a hard launch blocker. When budget is too low for 50 purchases/week, consolidate into 1 ad set, lengthen the evaluation window, or optimize for an earlier funnel event *only if* its conversion rate to real sales is verified.
- **The 5 deterministic significant edits that ALWAYS reset learning `[OF]`:**
  1. Changing targeting/audience.
  2. Changing ad creative or adding a new ad to the ad set.
  3. Changing the optimization event.
  4. Changing the bid strategy.
  5. **Pausing the ad set for 7 consecutive days or longer** (watch prepaid Pix zero-balance pauses!).
- **Budget/bid edits (magnitude-dependent `[OF]` vs. 20% heuristic `[PR]`):** Meta evaluates budget/bid resets by relative magnitude rather than a fixed universal percentage. The **15–20% every 48–72h** cap is a conservative `[PR]` heuristic; for small starter budgets (e.g., R$ 30 → R$ 50/day), use `scripts/budget.py ladder --allow-aggressive-step` while logging the learning-reset risk.

---

## 3. Daily budget flexibility (+75% / 7×) & pacing `[OF]`

Meta treats a **daily budget** as a weekly delivery average, **not** a strict single-day ceiling ([About Daily Budgets, ID 1725302974308722](https://en-gb.facebook.com/business/help/1725302974308722)):
- **Standard daily budget:** Meta can spend **up to +75% above daily budget (175%)** on any high-opportunity day, capped at **7× daily budget** across a **Sunday–Saturday calendar week**.
- **With Ad Set Budget Sharing enabled:** Up to **210%** on a single day and **8.4×** across the calendar week.
- **Short-flight risk (<7 days):** A 3-day promo at R$ 100/day (`daily`, `hard_total: false`) can legitimately spend up to **R$ 525** (3 × R$ 175) instead of R$ 300. `scripts/preflight.py` computes `max_single_day_minor` and `short_flight_exposure_minor`; use `scripts/budget_pacing.py` to track monthly ceiling overshoot risk and prepaid Pix recharge deadlines. For strict totals, use `total` (lifetime) budgets or a verified spend-cap mechanism.

---

## 4. Campaign structures by stage `[PR]`

| Stage | Structure | Budget & Testing Pattern |
|---|---|---|
| **Starter (< ~R$ 100 / US$ 30 per day)** | 1 consolidated CBO campaign (`advantage_state_info` Advantage+ ON) · 1 broad ad set · 3–5 genuinely distinct concepts (mix of static + video/UGC) | All spend in one ad set to maximize signal density. |
| **Structured Testing** | Dedicated testing campaign (ABO or CBO with per-concept minimum signal check via `creative_matrix.py`) using **Flexible Ad Format** or isolated single-variable / concept A/B tests (`test_plan.py`) | Allocate budget so each arm meets agreed minimum impressions/conversions and acceptable MDE before judging. |
| **Scaling** | Consolidated Advantage+ Sales/Leads CBO; promote proven winners using the **same `object_story_id` / post ID** to retain social proof | Vertical steps (`budget.py ladder`) + horizontal injection of new concepts/awareness levels + Partnership Ads. |

*Phase split starting reference `[PR]` (borghei paid-ads, MIT):* testing 40/40/20 → optimization 60/25/15 → scaling 70/20/10 (proven / iteration / new concepts). Adjust to real production capacity.

---

## 5. Baseline-relative investigation signals & creative fatigue

**Never pause or scale on arbitrary global thresholds.** Always confirm: (1) mature data (`end + lag_days + 1` in report timezone), (2) equivalent objective/attribution window (checking for the **March 2026** attribution break), (3) sufficient delivery sample, and (4) business checkout/CRM economics (`scripts/roi.py`).

Use `scripts/fatigue_radar.py` to compare every ad against **its own mature baseline/peak** and decompose CPA increases into the exact root cause:

| Diagnostic State (`fatigue_radar.py`) | Empirical Pattern | Next Investigation / Action Proposal |
|---|---|---|
| **`creative_fatigue`** | Rising prospecting frequency (early erosion often begins ~2.5+, sharper decay past 4+ exposures `[PR]`) + falling Hook Rate or Link CTR while CPM stays stable, **OR** Meta's native Delivery status flags **`Creative Limited`** (CPA rising <2× historical) / **`Creative Fatigue`** (**≥2× historical CPA** `[OF]`). | Rotate in genuinely new concepts (new angle/hook/spokesperson). Note typical format lifespans at scale `[PR]`: **Reels/short video 7–14 days** vs **Feed static/carousel 14–28 days** (governed by spend velocity ÷ reach, not calendar days alone). |
| **`auction_inflation`** | CPM jumps sharply while Hook Rate, Link CTR, `LPV/link_clicks`, and CVR remain stable. | Open platform & placement breakdown (`weekly_report.py`) before blaming creative; check seasonality, auction overlap, or placement mix shift. |
| **`landing_or_checkout_leak`** | Link CTR stays healthy while `LPV / link_clicks` drops (slow mobile page / broken redirect) or `results / LPV` drops (checkout/Pix friction, out-of-stock, broken CAPI). | Run `landing_check.py`, verify Pixel/CAPI test events & `payment_confirmed_trigger`, audit checkout speed & `catalog_qa.py`. |
| **`insufficient_signal`** | Impressions, spend, or conversions below agreed minimum floors or within lag window. | Wait for maturity or consolidate spend; do not call winners/losers early. |
| **`healthy`** | Economics meet or beat margin-based CPA/ROAS target on mature, high-coverage data. | Propose controlled vertical budget step (`budget.py ladder` + `budget_pacing.py`) or horizontal concept expansion; wait for explicit user approval. |

**Video creative diagnostic references `[ST]` (directional context only — Motion 578,750 creatives / 6,015 accounts, Sep 2025–Jan 2026, classified by spend concentration rather than net ROAS; Triple Whale >41,000 mostly US DTC brands):**
- **Hook Rate (`3s video views ÷ impressions`):** `<20%` weak · `20–30%` average · `≥30%` strong.
- **Hold Rate (`ThruPlays ÷ 3s video views` — always declare denominator):** `<10%` weak · `10–20%` average · `≥25%` strong.
- **Creative Hit Rate:** Only **~3.8%** (small accounts) to **~8.2%** (enterprise) of tested creatives become scalable winners — proving why disciplined creative testing cadence beats ad-set tinkering.

---

## 6. Scaling guardrails & naming convention

- **Vertical scaling:** Model steps with `budget.py ladder` and verify monthly ceiling/prepaid balance via `budget_pacing.py`. Snapshot active objects via `run_journal.py snapshot-before-edit` before live edits.
- **Horizontal scaling:** Add distinct concepts, awareness levels, formats (static + UGC + Partnership Ads), and validated offers into the consolidated campaign.
- **Cost cap / Bid cap:** Only with validated historical CPA (often 10–25% above target CPA `[PR]`); remember custom bid caps are **incompatible with Incremental Attribution**.
- **Never duplicate an ad set just to "reset" it** — it splits signal and competes with itself; never change audience + creative + budget simultaneously.
- **Naming convention:**
  - Campaign: `<Brand> | <Objective> | <Audience> | <YYYY-MM>` (e.g. `Acme | SALES | BR-Broad | 2026-11`)
  - Ad set: `<Brand> | <Geo/Audience> | <Goal>`
  - Ad: `<Brand> | <Format> | <Angle> | <Awareness> | v<n>` (e.g. `Acme | VID9x16 | SaveTime | ProblemAware | v1`)
