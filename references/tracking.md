# Tracking, signal resilience, and measurement evidence

Start from the advertiser's real business outcome. Track where it is recorded, when it matures (`end + lag_days + 1` full calendar days in the report timezone), and how it joins back to the ad. Keep **platform attribution**, **checkout/CRM outcomes**, and **measured incremental lift** strictly separate.

---

## 1. Website links, UTMs, and landing validation

- Run `python <skill-dir>/scripts/utm.py https://example.com/offer` for a full destination URL, or `--parameters-only` for the ad's `url_parameters` field (choose one place so keys never duplicate). Public host enforcement blocks `localhost` and private IPs; BR PII keys (`cpf`, `cnpj`, `telefone`, `whatsapp`, `nome`, `celular`) and credentials are rejected while valid offer params like `?code=PIX10` are permitted.
- Default tracking captures `utm_source={{site_source_name}}`, `utm_id={{campaign.id}}`, and `meta_ad_id={{ad.id}}` alongside campaign/adset/ad/placement macros. Store account IDs and ad IDs as **text** in the CRM/checkout (prevents Excel scientific-notation truncation).
- Run `python <skill-dir>/scripts/landing_check.py "https://example.com/offer?utm_source=fb&meta_ad_id=123"` to verify redirects and parameter retention. For Brazilian infoproduct checkouts (Hotmart, Kiwify, Eduzz), pass `--extra-tracking-keys src,sck,xcod` and optionally `--observed-checkout "<non-personal checkout URL>"` to check tracking continuity across domains. Follow up with an authorized browser test for JS-built checkouts, consent banners, and live events.
- Keep PII, access tokens, and click IDs out of test URLs and reports ([GA4 manual campaign data](https://support.google.com/analytics/answer/14264492?hl=en) · [GA4 privacy](https://support.google.com/analytics/answer/6366371?hl=en)).

---

## 2. Conversions API (CAPI) & Event Match Quality (EMQ) parameter tiers `[OF]`

When sending browser Pixel + server CAPI events together, deduplicate with matching `event_name` and `event_id` ([Meta deduplication guide](https://developers.facebook.com/documentation/ads-commerce/conversions-api/deduplicate-pixel-and-server-events)). Meta scores **Event Match Quality (1–10)** using weighted `user_data` tiers ([Customer Information Parameters](https://developers.facebook.com/docs/marketing-api/conversions-api/parameters/customer-information-parameters)):

| EMQ Priority | Parameters | Normalization & Hashing Rule | Why it matters / common bugs |
|---|---|---|---|
| **High** | `em` (email) | Trim, lowercase, **SHA-256 required** | Strongest deterministic user match. |
| **High** | `fbc` (click ID) | Format `fb.1.<ms>.<fbclid>` — **NEVER hash** | Bridges ad click to server conversion; hashing `fbc` destroys attribution. |
| **Medium** | `ph` (phone) | Digits only, E.164 with country code (BR: `55` + DDD + number), **SHA-256 required** | Biggest incremental EMQ lift alongside email. |
| **Medium** | `fbp` (browser ID) | Format `fb.1.<ms>.<random>` — **NEVER hash** | Probabilistic cross-page continuity when email is absent. |
| **Medium** | `external_id` | Persistent CRM/user ID (hashing recommended) | Survives cookie clearing & cross-device sessions (SaaS/e-commerce logins). |
| **Medium** | `db`, `country`, `fb_login_id` | `db`/`country` SHA-256; `fb_login_id` **never hash** | Secondary deterministic signals. |
| **Low (stacking)** | `fn`, `ln`, `ct`, `st`, `zp`, `lead_id` | Names & geo **SHA-256**; `lead_id` **never hash** | Disambiguates matches to push EMQ into 7–9+ range. |
| **Browser context** | `client_ip_address`, `client_user_agent` | **NEVER hash** — pass **end-user** IP/UA, **never** cloud server IP | Sending the server's own IP breaks probabilistic matching and can flag anomalous traffic. |

- **Offline Custom Audience hashing:** Before uploading first-party lists via `ads_update_custom_audience_users`, hash locally with `scripts/audience_hash.py` (normalizes BR phones, applies `--opt-out`, enforces LGPD/ANPD legal basis + LIA ref, zero raw PII ever printed).
- **Dynamic Product Ads (DPA) catalog signal:** Validate feed health and Pixel/CAPI `content_ids` alignment with `scripts/catalog_qa.py --observed-content-ids <file>` (target **≥90% Catalog Match Rate** and **≤20% out-of-stock**).

---

## 3. Anti-"Pix Gerado" rule (`payment_confirmed_trigger`)

In Brazil and other async-payment markets (Pix, boleto, OXXO), **~44% of generated Pix/boleto attempts never settle** (see [regional-brazil.md](regional-brazil.md)).
- **NEVER** fire standard `Purchase` on the "QR Code / Boleto generated" order-confirmation page. Doing so feeds Andromeda/GEM massive false-positive conversion signals and inflates apparent ROAS.
- **Correct architecture:** Fire `InitiateCheckout` (or custom `PixGenerated`) when the QR code is created, and dispatch **`Purchase`** exclusively via **server-side CAPI webhook on confirmed settlement (`paid`)** with matching `currency` and `value`. Record this check in `preflight.py` under `payment_confirmed_trigger`.

---

## 4. Conversions API for Business Messaging (Click-to-WhatsApp CAPI) `[OF]`

Do not stop at "conversations started" when running Click-to-WhatsApp ads on the WhatsApp Business Platform (Cloud API). Feed real business milestones back to Meta via `POST https://graph.facebook.com/v26.0/{DATASET_ID}/events` ([Business Messaging CAPI](https://developers.facebook.com/docs/marketing-api/conversions-api/conversions-api-for-business-messaging)):

- **Required payload fields:**
  - `action_source`: `"business_messaging"`
  - `messaging_channel`: `"whatsapp"` (or `"messenger"` / `"instagram"`)
  - `user_data.ctwa_clid`: Click ID captured from the ad (**NEVER hash**)
  - `user_data.whatsapp_business_account_id`: WABA ID
  - Standard events: **`LeadSubmitted`** (qualified lead) and **`Purchase`** (with `custom_data: {"currency": "BRL", "value": ...}`)
  - Required token permission: `whatsapp_business_manage_events`
- **Critical webhook requirement:** Meta sends `ctwa_clid` **ONLY inside the `referral` object of the very first incoming user message webhook** ([Cloud API Webhook Reference](https://developers.facebook.com/docs/whatsapp/cloud-api/webhooks/reference/text-messages)). Your CRM/backend must persist `ctwa_clid` immediately on message #1 or server-side attribution is permanently lost.

---

## 5. Preflight evidence checklist by destination

| Destination | What to verify before `--live` | Required evidence in `plan.json` / `preflight.py` |
|---|---|---|
| **Website purchase / lead** | Public URL (`landing_check.py`), UTMs through checkout, test event name + value/currency, Pixel+CAPI `event_id` deduplication, EMQ core parameters, and **confirmed-payment trigger** (not Pix/boleto generated). | `utm_capture`, `event_source`, `event_test`, `deduplication` (if `browser_and_server`), `value_currency` + `payment_confirmed_trigger` (for `Purchase`). |
| **Instant form** | Correct Page + `leadgen_tos_accepted`, consent text, test lead delivery to CRM, qualified-lead mapping, and CRM CAPI feedback loop where supported ([Lead Ads](https://developers.facebook.com/docs/marketing-api/guides/lead-ads/)). | `lead_terms`, `test_lead`, `crm_delivery`, `follow_up`. |
| **WhatsApp (`manual_app` vs `cloud_api`)** | Linked WABA/Page number, click-to-message test, response SLA (<24h for 72h FEP, ideally <5 min), approved 24–72h template, qualified-lead/sale definitions, plus `ctwa_clid` webhook capture & CAPI event test when using `cloud_api`. | `linked_destination`, `conversation_test`, `follow_up`, `qualified_lead_and_sales`; for `cloud_api` also `ctwa_clid_capture` and `template_24_72h_ready`. |
| **Catalog / DPA, Messenger, IG Direct, App, Phone** | Active catalog (`catalog_qa.py` match rate ≥90%), SDK/app registration, or verified inbox/phone coverage per live connector schema. | Record destination-specific evidence and mark untested items `pending`. |

---

## 6. 2026 Attribution Window Reform & series-break guardrails `[OF]`

Two major Meta measurement changes in 2026 break naive historical comparisons ([Out-of-Cycle Changes](https://developers.facebook.com/docs/marketing-apis/out-of-cycle-changes/) · [Insights Best Practices](https://developers.facebook.com/documentation/ads-commerce/marketing-api/insights/best-practices)):

1. **January 12, 2026 (API deprecation):** `7d_view` and `28d_view` were permanently removed from `action_attribution_windows` in the Ads Insights API (legacy queries return empty). Supported windows: `1d_click`, `7d_click`, `28d_click` (reporting only, not optimization), `1d_view`, and `1d_engaged_view` / `1d_engage_through`.
2. **March 2026 (Click-Through vs. Engage-Through & 5-second video rule):**
   - **Click-Through Attribution (CTA)** narrowed strictly to **link clicks only**.
   - Non-link social interactions (likes, comments, shares, saves) moved into a fixed **1-day Engage-Through Attribution (ETA)** bucket.
   - **Video / Reels engaged-view threshold dropped from 10 seconds to 5 seconds** (or 97% completion on shorter clips), rolled into 1-day engage-through/engaged-view.
   - **Observed effect `[PR]`:** Reported Meta conversions dropped **15%–40%** overnight for engagement/video-heavy accounts purely as a measurement artifact.

**Mandatory comparison rule:** `normalize_csv.py`, `roi.py`, and `weekly_report.py` automatically flag deprecated `7d_view`/`28d_view` windows and emit a **series-break warning** whenever compared periods cross `2026-01-12` or `2026-03-01`. Never compare pre-March-2026 Meta-attributed CPA/ROAS directly against post-March-2026 data without triangulating against first-party checkout/CRM revenue.
