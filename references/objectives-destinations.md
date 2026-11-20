# Viability tree: business goal → objective → destination

Valid combinations come from the live MCP `ads_create_ad_set` schema (authoritative). Always present **2–3 viable options** with blockers and one clear recommendation.

---

## 1. Decision table

| Business goal | ODAX Objective | `optimization_goal` | `destination_type` | CTA | Key Requirements | When to pick |
|---|---|---|---|---|---|---|
| **Online sales (website checkout)** | `OUTCOME_SALES` | `OFFSITE_CONVERSIONS` (`Purchase`) / `VALUE` | `WEBSITE` | `SHOP_NOW` / `BUY_NOW` | Pixel + CAPI (`Purchase` firing on **`paid`**, never "Pix Gerado") + `event_id` deduplication. *Planning scenario:* `(CPA × 50) ÷ 7` (`budget.py min`) — not a hard block. | Checkout tracks confirmed payments and budget supports steady conversion flow. |
| **Online sales (low budget / sparse purchases)** | `OUTCOME_SALES` or `OUTCOME_LEADS` | `OFFSITE_CONVERSIONS` on verified upper-funnel event (`InitiateCheckout` / `AddToCart` / `Lead`) | `WEBSITE` | `SHOP_NOW` | Pixel + CAPI with verified correlation to real paid sales. | Purchase volume is too sparse to leave *Learning Limited* even in 1 consolidated ad set. |
| **Multi-SKU e-commerce (Catalog / DPA)** | `OUTCOME_SALES` | `OFFSITE_CONVERSIONS` / `VALUE` | `WEBSITE` (+ `product_set_id`) | `SHOP_NOW` | Synced catalog + product set + Pixel/CAPI `content_ids` verified by `scripts/catalog_qa.py` (≥90% match rate, ≤20% out-of-stock). | Many SKUs, dynamic retargeting, or Advantage+ Catalog Ads (`ads_catalog_*`). |
| **Sales that close in WhatsApp / DM chat** | `OUTCOME_ENGAGEMENT`, `OUTCOME_LEADS`, or `OUTCOME_SALES` | `CONVERSATIONS` (starter/manual app) **or** `MESSAGING_PURCHASE_CONVERSION` / `LeadSubmitted` via **Business Messaging CAPI** (eligible Cloud API accounts) | `WHATSAPP` / `MESSENGER` / `INSTAGRAM_DIRECT` | `WHATSAPP_MESSAGE` / `MESSAGE_PAGE` | Linked Page + WABA number; fast reply SLA (<24h for 72h FEP, ideally <5 min); for Cloud API, persist **`ctwa_clid`** on 1st webhook `referral` and return `LeadSubmitted`/`Purchase` via CAPI. | High-touch sales, local services, Brazil/LatAm where buyers prefer chat. |
| **Leads via Instant Form** | `OUTCOME_LEADS` | `LEAD_GENERATION` / `QUALITY_LEAD` (Conversion Leads with CRM CAPI) | `ON_AD` (instant form) | `SIGN_UP` / `GET_QUOTE` / `APPLY_NOW` | Page Lead ToS accepted (`leadgen_tos_accepted`) + fast CRM follow-up. | No high-converting landing page yet, or mobile-first lead capture. |
| **Leads on landing page** | `OUTCOME_LEADS` | `OFFSITE_CONVERSIONS` (`Lead` / qualified event) | `WEBSITE` | `SIGN_UP` / `LEARN_MORE` | Pixel + CAPI `Lead` on confirmed submit + fast mobile LP (`landing_check.py`). | Higher-intent filtering needed via dedicated landing page. |
| **Traffic (content / community, no pixel)** | `OUTCOME_TRAFFIC` | `LANDING_PAGE_VIEWS` (preferred over `LINK_CLICKS`) | `WEBSITE` | `LEARN_MORE` / `SIGN_UP` | Fast mobile page. | No conversion tracking possible; cheap qualified page visits needed. |
| **Profile visits / followers** | `OUTCOME_TRAFFIC` / `OUTCOME_ENGAGEMENT` | `PROFILE_VISIT` / `VISIT_INSTAGRAM_PROFILE` | `INSTAGRAM_PROFILE` / `FACEBOOK_PAGE` | — | Connected IG/Page. | Creator or brand audience building. |
| **Video views / social proof / reach** | `OUTCOME_ENGAGEMENT` / `OUTCOME_AWARENESS` | `THRUPLAY` / `POST_ENGAGEMENT` / `REACH` / `AD_RECALL_LIFT` | `ON_VIDEO` / `ON_POST` / — | — | Video or existing post (`object_story_id`). | Seeding proof, local events, or top-of-funnel awareness. |
| **App installs / phone calls** | `OUTCOME_APP_PROMOTION` / `OUTCOME_LEADS` | `APP_INSTALLS` / `IN_APP_VALUE` / `QUALITY_CALL` | `APP` / `PHONE_CALL` | `INSTALL_MOBILE_APP` / `CALL_NOW` | Registered app + SDK, or staffed phone line. | Mobile app acquisition or urgent local calls. |

---

## 2. Critical platform rules & guardrails (2025–2026) `[OF]`

- **Unified Advantage+ (Marketing API v25.0+):** Legacy Advantage+ Shopping/App APIs (`AUTOMATED_SHOPPING_ADS`, `SMART_APP_PROMOTION`, `existing_customer_budget_percentage`) are gone. Build standard ODAX campaigns with CBO + Advantage+ Audience + Advantage+ Placements and inspect `advantage_state_info`.
- **Pixel requirement:** `OUTCOME_SALES` + `WEBSITE` without a pixel/dataset is rejected by Meta.
- **WhatsApp pricing & CAPI:** Under July 2025 / October 2026 pricing, Utility templates inside 24h CSW are billed per delivery (free only during an active **72h Free Entry Point** triggered by an eligible business reply within 24h; approved templates required for hours 24–72). Whenever possible on Cloud API, capture `ctwa_clid` on the 1st webhook and send `LeadSubmitted`/`Purchase` back via **Conversions API for Business Messaging** (see [tracking.md](tracking.md) and [regional-brazil.md](regional-brazil.md)).
- **Incremental Attribution option (`attribution_model: "incremental"`):**
  - Uses Meta's lift-trained ML models to optimize for causal conversions ([Meta Help ID 2366718460372682](https://www.facebook.com/business/help/2366718460372682)).
  - **Strict eligibility (enforced in `preflight.py`):** Allowed **only** for `OUTCOME_SALES`, `OUTCOME_ENGAGEMENT`, or `OUTCOME_LEADS` with `WEBSITE` (or Website+App); **no custom bid/cost caps** (`LOWEST_COST_WITHOUT_CAP` only); **immutable once published** (cannot be toggled off/on later on the same ad set).

---

## 3. How to research viability (Phase 3)

1. `ads_library_search` for 3–5 competitors / niche keywords: observe destination, offer hooks, and creative formats (ad longevity is an observed clue, not proof of ROAS).
2. Check live account facts via MCP: pixel/dataset quality (`ads_get_dataset_quality`), event stats (`ads_get_dataset_stats`), catalog health (`catalog_qa.py`), Lead ToS, linked IG/WhatsApp, past comparable CPA/ROAS.
3. Model budget and volume scenario with `scripts/budget.py min --cpa <comparable CPA>` and `scripts/unit_economics.py` (including Brazil `payment_mix` & `12.15%` `--tax-base total` billing tax when in BRL). Check market context in [benchmarks.md](benchmarks.md).
4. Present options table to the user for explicit choice (`S1`):

| Option | Objective / goal / destination | Expected cost (range, source & sample) | Pros | Cons | Missing / Blockers |
|---|---|---|---|---|---|
| **A (recommended)** | … | … | … | … | … |
| **B** | … | … | … | … | … |
