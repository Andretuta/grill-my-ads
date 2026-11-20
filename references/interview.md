# The grill — adaptive interview design tree

Technique: Matt Pocock's `grilling` (rounds over a design tree), adapted into **3 profile tracks** so a R$ 40/day WhatsApp business never answers enterprise catalog questions while a scaling e-commerce store captures every margin, checkout, and signal lever upfront.

## How to run it
1. **Pick a track after T0 (Goal & Destination):**
   - **Track A — Quick Start Local / WhatsApp (~12 atomic questions):** Local service, clinic, delivery, or chat-closed sales with small-to-medium budgets.
   - **Track B — E-commerce / Website Checkout (~16 atomic questions):** Online store, infoproduct, SaaS, or landing-page lead funnel.
   - **Track C — Scale / Catalog / CRM (~20 atomic questions):** Multi-SKU DPA catalog, high-spend scaling, retargeting splits, CRM/CAPI integrations, or incrementality testing.
2. **Frontier = decisions whose prerequisites are settled.** Use the native question UI when available. Lead every question with one concrete recommendation and one reason — never "it depends". Offer free text for open numbers/budgets.
3. **Never ask facts you can look up** (ad account, Page, IG, pixel/dataset, past CPA, competitors, catalog). Pull them via MCP first (or via opt-in `--repo`), summarize what you found, and confirm only consequential inferences.
4. **Push back on weak answers (grill!):** vague audience, unknown margin, unrealistic CPA vs current funnel CVR, budget too fragmented for the number of variants, or firing `Purchase` on unpaid Pix orders.
5. **Confirm strategy artifacts in Round 5 (S1–S4)** after viability research, creative matrix/QA, and preflight.

---

## T0 — Track routing & verified context (always first, 3 atomic questions)
| ID | Question | Notes / why it matters |
|---|---|---|
| T0.1 | **What are you selling, at what price, and what does the buyer get?** | One clear sentence. |
| T0.2 | **What single primary business result do you want from Meta Ads?** (online sale, qualified lead, WhatsApp/DM conversation → sale, app install, awareness) | Drives ODAX objective. Push for ONE primary outcome. |
| T0.3 | **Where does that conversion actually happen?** (website checkout, WhatsApp/DM chat, instant form, phone call, app, physical store) | Selects **Track A** (WhatsApp/local), **Track B** (website/form), or **Track C** (multi-SKU catalog / CRM / scale). Also confirm ad account / Page / IG if >1 exists. |

---

## Track A — Quick Start Local / WhatsApp (~12 questions total including T0)
| ID | Atomic Question | Why / follow-up |
|---|---|---|
| A1 | **How do you define a qualified lead and a closed sale in chat, and where are they logged?** | Separates conversation, qualified lead, and sale. |
| A2 | **What is your current chat close rate, typical time to close (lag days), and response SLA in minutes?** | Tests CPA viability; flags slow reply risk and 24h WhatsApp window. |
| A3 | **Are you using the basic WhatsApp Business app or WhatsApp Business Platform (Cloud API / CRM)?** | Cloud API unlocks `ctwa_clid` capture on 1st webhook + Conversions API for Business Messaging (`LeadSubmitted`/`Purchase`) and requires checking Oct 2026 message pricing. |
| A4 | **Who handles incoming chats, during which hours, and how many daily conversations can they absorb if volume doubles?** | Operational capacity gate before scaling spend. |
| A5 | **Gross margin per sale (or average deal profit) and repeat-purchase behavior?** | Computes breakeven CPA via `scripts/unit_economics.py`. |
| A6 | **Budget: daily or total (lifetime), exact amount, currency, timeframe, and hard ceiling?** | Never infer daily vs total. Model Meta's +75% daily flexibility (`scripts/budget_pacing.py`). |
| A7 | **How is your ad account billed (postpaid card vs prepaid Pix/boleto, local BRL vs USD) and how old is the account?** | Captures Brazil 12.15% por dentro (`--tax-base total` = 13.83% por fora), Daily Spending Limit (DSL) on new accounts, and prepaid Pix zero-balance pause risk. |
| A8 | **Target region/radius, language, and who are your best 3 real customers (trigger moment, main pain, #1 objection)?** | Feeds geo constraints and Andromeda creative hooks. |
| A9 | **What is your concrete offer & proof (price/bonus/guarantee, testimonials, demos) and what creative assets/production cadence can you sustain monthly?** | Prevents recommending 10 videos/month to a solo operator. |
| A10 | **Any restricted category (health, aesthetics, supplements, finance, employment, housing, gambling, politics), brand constraints on Advantage+ Creative AI edits, or AI-generated media?** | Drives `special_ad_categories`, granular `degrees_of_freedom_spec` opt-outs, Brazil compliance (CFM/ANVISA/SPA-MF), and `self_ai_disclosure`. |

---

## Track B — E-commerce / Website Checkout & Site Leads (~16 questions total including T0)
Ask **T0.1–T0.3**, **A5–A10** (skipping A1–A4 chat-only items unless WhatsApp is secondary), PLUS these website-specific atomic questions:

| ID | Atomic Question | Why / follow-up |
|---|---|---|
| B1 | **What exact business event is the source of truth, where is it stored, what is the conversion lag (days), and what join key links checkout/CRM to `meta_ad_id`?** | Required for `roi.py` / `meta_export_bridge.py` (`src`/`sck`/`xcod` or UTMs). |
| B2 | **What is your current site/landing conversion rate (CVR) and cart/checkout abandonment rate?** | Sanity-checks whether target CPA is realistic at expected CPC/CPM before spending. |
| B3 | **Checkout & payment mix (especially Brazil): split across Pix, credit card (installments/MDR/anticipation), and boleto; Pix discount and unpaid expiration rate?** | Feeds `scripts/unit_economics.py` (`payment_mix`). In Brazil, ~44% of generated Pix/boletos expire unpaid — directly changes breakeven ROAS. |
| B4 | **Confirm tracking trigger: does Pixel/CAPI `Purchase` fire ONLY on confirmed payment (`paid`), or on "Pix/Boleto generated" thank-you page?** | Critical Brazil guardrail (`payment_confirmed_trigger` in `preflight.py`). Firing `Purchase` on unpaid Pix corrupts Andromeda/GEM optimization. |
| B5 | **Is Pixel + Conversions API (CAPI) verified with deduplication (`event_id`) and core EMQ fields (`em`, `ph`, `fbc`, `fbp`, `client_ip_address`, `client_user_agent`)?** | Feeds `preflight.py` evidence and `references/tracking.md`. |
| B6 | **What is your destination URL, shipping/fulfillment capacity if order volume doubles, and customer awareness level?** | Feeds `landing_check.py`, operational capacity check, and Schwartz angle selection (`references/offer-and-awareness.md`). |
| B7 | **Do you have existing creators/UGC or brand ambassadors eligible for Partnership Ads (`facebook_partnership_ad`)?** | Partnership Ads run from creator handles consistently outperform brand-only UGC in Meta lift studies. |

---

## Track C — Scale / Catalog (DPA) / CRM (~20 questions total including T0)
Ask **Track B** PLUS these scaling, catalog, and audience governance questions:

| ID | Atomic Question | Why / follow-up |
|---|---|---|
| C1 | **Catalog & SKU strategy: how many active SKUs, hero SKU vs full catalog, feed platform (Shopify/Nuvemshop/VTEX/WooCommerce), and current out-of-stock rate?** | Feeds `scripts/catalog_qa.py` (flags >20% out-of-stock and Pixel `content_ids` match rate <90%). |
| C2 | **Prospecting vs retargeting split and existing-customer exclusions: are we optimizing purely for new-customer acquisition or also repeat buyers?** | Determines exclusions, customer lists, and whether to track new-customer MER alongside blended MER. |
| C3 | **First-party customer lists & LGPD/GDPR legal basis: list size, opt-out suppression list, legal basis (consent vs documented ANPD 3-step LIA for legitimate interest), and whether any data is sensitive?** | Mandatory gate before `scripts/audience_hash.py` (offline zero-PII SHA-256). |
| C4 | **Creative testing & measurement maturity: monthly creative bandwidth, current attribution window (noting Meta's Jan/Mar 2026 changes), and whether you want A/B creative tests or incrementality validation?** | Feeds `creative_matrix.py`, `fatigue_radar.py`, `test_plan.py` (MDE + SME vs Enterprise eligibility matrix), and `test_eval.py`. |

---

## Round 5 — Strategy & build confirmations (all tracks, after viability research)
| ID | Decision gate |
|---|---|
| S1 | Choose objective / optimization goal / destination option (A/B/C from viability table) |
| S2 | Approve creative concepts, format mix (static + video/UGC + Partnership Ads), Advantage+ Creative `degrees_of_freedom_spec` policy, and AI disclosure choice |
| S3 | Approve decision criteria (lag days, minimum evidence floors, pacing/fatigue review dates) |
| S4 | Approve validated `plan.json` (`preflight.py`) → create paused drafts only; separate approval required before activation |

## Repo-mode shortcuts (`--repo` only)
When [read-repo.md](read-repo.md) ran with explicit user permission, prefill T0.1, T0.3, B4–B6, A9–A10 from public code/copy and ask one consolidated confirmation round: *"I inferred X from `<file>` — correct?"*

## Push-back library
| Weak answer | Grill response |
|---|---|
| "Everyone is my customer" | "Under Andromeda/GEM, creative signals find the buyer. Who were your last 3 best buyers, what triggered them, and what objection almost stopped them?" |
| "I don't know my margin" | "Without contribution margin (after COGS, payment fees, Pix/card mix, shipping, and ad billing taxes) we cannot distinguish profitable scale from losing money faster. Give me price, unit cost, and payment mix — I'll run `unit_economics.py`." |
| Budget too low for 50 events/week | "At your expected CPA, weekly volume per ad set will be sparse. Let's consolidate into 1 campaign/1 ad set, extend the evaluation window, or test an earlier event only if its conversion rate to real sales is verified." |
| "Send to my homepage" | "Homepages leak intent and hide the offer. Which single-action landing page matches the ad promise — and can we run `landing_check.py` on it?" |
| "Only run polished studio videos" / "Only run raw UGC" | "Neither extreme is universal. Meta's Andromeda/Lattice rewards an **intentional format mix**: fast-clarity statics (offer/comparison) + native UGC demos + creator Partnership Ads where trust matters — matched to your real production bandwidth." |
| "Stack 10 detailed interests to narrow the audience" | "Under Advantage+ Audience, interests are treated as starting suggestions rather than hard fences. Use hard controls where they genuinely matter — geo, minimum age, language, Special Ad Category limits, and existing-customer exclusions — and let distinct creative angles segment demand." |
| "Our Pixel fires Purchase when the customer generates a Pix QR code" | "In Brazil, ~44% of generated Pix/boletos go unpaid. Firing `Purchase` on Pix generation trains Meta to find non-payers and inflates ROAS. Let's separate `PixGenerated`/`InitiateCheckout` from `Purchase` fired via server CAPI only on `paid`." |
