# Regional playbook: Brazil (PT-BR & BRL operations)

Use whenever the advertiser operates in Brazil, targets Brazilian buyers, or pays in BRL. Always verify exact live rates, invoice terms, and account eligibility against the advertiser's real NFS-e / billing panel and official documentation (last verified November 2026).

---

## 1. Meta Ads billing & taxation in Brazil (effective Jan 1, 2026)

Since **January 1, 2026**, local BRL accounts billed by **Facebook Serviços Online do Brasil Ltda.** pass indirect taxes directly through to advertisers instead of absorbing them:

- **Composite tax rate (~12.15% *por dentro* = ~13.83% *por fora*):** PIS/COFINS (**9.25%**) + municipal ISS (**~2.9%**, varies slightly by municipality) = **~12.15%** calculated **on the total billed amount** (`--tax-base total` in `scripts/budget.py` and `scripts/roi.py`).
- **Critical math trap (always use `--tax-base total` for BR pass-through!):**
  - **Prepaid (Pix / Boleto / Mercado Pago):** Tax is deducted *from the deposit*. Depositing **R$ 1,000.00** yields **R$ 878.50** in net media balance + **R$ 121.50** tax (`1000 × (1 − 0.1215)`). Ads Manager displays only net media spend — **never** confuse deposit with media. Also watch **zero-balance pauses**: if a prepaid Pix balance hits zero, delivery stops and pausing ≥7 days resets the learning phase; track critical recharge dates with `scripts/budget_pacing.py`.
  - **Postpaid (Brazilian credit card):** Ads Manager spends the full configured media budget, and Meta charges the card with gross-up (`media ÷ (1 − 0.1215)` = **+13.83%**). Spending **R$ 1,000.00** in Ads Manager charges **R$ 1,138.30** on the invoice.
  - Run `python scripts/budget.py gross --amount 1000 --preset br-2026 --prepaid --currency BRL` (or `--tax 0.1215 --tax-base total`) and confirm the exact rate on the account's actual **NFS-e**.
- **NFS-e, tax credits & 2026 Tax Reform (CBS/IBS):**
  - Facebook Serviços Online do Brasil issues monthly electronic service invoices (**NFS-e**) breaking out ISS and PIS/COFINS. Companies under **Lucro Real** (and specific Lucro Presumido cases) should confirm potential PIS/COFINS tax credit recovery with their accountant; **Simples Nacional** typically cannot recover these credits.
  - 2026 NFS-e documents display informational test fields for **CBS (0.9%)** and **IBS (0.1%)** with no additional immediate financial pass-through beyond PIS/COFINS + ISS.
- **International billing (USD account + Brazilian card):**
  - Accounts billed in USD outside Brazil are **not** billed by the local entity and incur **IOF on international purchases (3.5%)** + card issuer **FX spread (typically 4%–6%)** + FX volatility + **no local NFS-e** (forfeiting domestic tax credits). Always model total landed BRL cost before assuming USD billing is cheaper.
- **Ads Manager metric distortion:** Because Meta reports net media spend (excluding taxes), platform CPA and ROAS look ~13.8% better than cash reality. Always reconcile against billed cost in `scripts/roi.py` (`--tax 0.1215 --tax-base total --billing media_exclusive`) and `scripts/unit_economics.py` (`max_cpa_billed` vs `max_cpa_media`).

---

## 2. Click-to-WhatsApp: 2025–2026 pricing, 72h FEP window & CAPI

- **Per-delivered-message pricing (effective July 1, 2025) & October 1, 2026 updates `[OF]`:**
  - WhatsApp Business Platform moved from 24-hour conversation fees to **per-delivered-message pricing** by recipient country code (`+55` Brazil) and message category; user-to-business incoming messages remain free.
  - **Effective October 1, 2026:** Meta **ended free Utility templates inside the 24-hour Customer Service Window** (Utility templates are now billed per delivery unless inside a 72h Free Entry Point), set free-form **Service** replies to **1,000 free messages/month per business phone number** (no rollover; excess billed at the local Utility rate), and transitioned Brazilian billing to **BRL**.
  - Market reference rates for Brazil (`+55`, verify live BRL table on [WhatsApp pricing](https://developers.facebook.com/docs/whatsapp/pricing/)): Marketing ~US$ 0.0625/delivered msg; Utility & Authentication ~US$ 0.0068/delivered msg (volume tiers apply). Include paid follow-up template costs in `scripts/unit_economics.py` (`whatsapp_followup_cost_per_acquired`).
- **Exact distinction — 72h Free Entry Point (FEP) vs. 24h Customer Service Window (CSW) `[OF]`:**
  1. **24h CSW:** Opens/resets every time the user sends a message; allows **free-form (non-template)** replies.
  2. **72h FEP:** Opens when a user initiates a chat via a **Click-to-WhatsApp Ad** (or Facebook Page CTA) **AND the business sends an eligible reply within 24 hours**. For the next 72 hours, **all message categories (including Marketing templates)** have zero delivery fee.
  3. **Operational trap:** If the customer does not reply again after hour 24, the 24h CSW closes while the 72h FEP stays open — between **hour 24 and hour 72**, you **cannot** send free-form messages; you can **only** send **pre-approved templates** (which are free during the remaining FEP window). Verify response SLA (<24h, ideally <5 min) and approved 24–72h recovery templates in `preflight.py`.
- **Upgrading WhatsApp from manual tracking to algorithm feedback (CAPI for Business Messaging) `[OF]`:**
  - When operating on **WhatsApp Business Platform (Cloud API)** or compatible CRMs, capture **`ctwa_clid`** (unhashed) from the **`referral` object on the very first incoming webhook** — Meta delivers it ONLY on message #1.
  - Send downstream **`LeadSubmitted`** and **`Purchase`** (with `value` and `currency: "BRL"`) back to Meta with `action_source: "business_messaging"` and `messaging_channel: "whatsapp"` (requires `whatsapp_business_manage_events`). See [tracking.md](tracking.md) and [objectives-destinations.md](objectives-destinations.md).
  - For manual WhatsApp Business App operations without webhooks, keep separate denominators for conversations, qualified leads, opportunities, and sales via `scripts/roi.py` (see `examples/roi/whatsapp/`).

---

## 3. Brazil checkout friction & the "Pix Gerado" optimization trap

- **Market payment reality (`[ST]` ABComm / Visa Conecta via VTEX / PagBrasil, 2025–2026):**
  - ~**79%** of Brazilian online transactions happen on mobile.
  - Near-even split between **Credit Card (~47%)** (dominating higher AOV via *parcelamento*) and **Pix (~45%)** (dominating lower AOV and replenishment).
  - **58%** of checkout abandonments occur at the payment step, and **~44% of generated Pix or boleto attempts go unpaid** (friction from bank app redirection, price comparison, or expired QR codes).
  - **Pix Automático** (Banco Central, 2025–2026) is rapidly reducing involuntary churn for subscriptions compared to expired/declined cards.
- **CRITICAL GUARDRAIL — Never fire `Purchase` on "Pix Gerado" (order created):**
  - Many Brazilian e-commerce/infoproduct checkouts fire a browser Pixel `Purchase` event on the QR-code confirmation page. If ~44% of generated Pix orders never settle, Andromeda and GEM optimize toward chronic non-payers while inflating apparent ROAS by 40–70%.
  - **Mandatory rule (`preflight.py` check `payment_confirmed_trigger`):** Fire `InitiateCheckout` (or a custom `PixGenerated` event) on QR creation, and fire standard **`Purchase`** exclusively via **server-side CAPI webhook after payment settlement (`paid`)**, paired with automated WhatsApp/email Pix recovery.
- **Unit economics (`scripts/unit_economics.py`):** Model `payment_mix` explicitly (Pix share + discount + unpaid expiration rate; credit card share + MDR + installment anticipation cost; boleto share + expiration) alongside Brazilian ad billing tax (`12.15%`, `--tax-base total`).

---

## 4. Brazil compliance & regulated verticals (2025–2026)

| Vertical / Law | Binding Rule & Platform Interplay | Skill Action |
|---|---|---|
| **LGPD & ANPD (Custom Audiences, CAPI, Lead Ads)** `[OF]` | Advertiser is the data controller ([Meta LGPD Help](https://www.facebook.com/business/help/327111418314780)). Per **ANPD's *Guia Orientativo sobre Legítimo Interesse***, using legitimate interest (LGPD Art. 7º, IX) for targeted advertising requires a documented **3-step balancing test (LIA: legitimate purpose, necessity/minimization, safeguards + easy opt-out)** and is **strictly prohibited for sensitive personal data** (health, biometrics, religion, political opinion — Art. 5º II & Art. 11). | Hash lists offline with `scripts/audience_hash.py` (blocks `--sensitive-data` + `legitimate_interest`; requires `--lia-ref` for LIA; suppresses `--opt-out` before SHA-256). Keep CPF, CNPJ, phone, name, and email out of URLs/UTMs (`utm.py`, `landing_check.py`). |
| **Health, Supplements & Aesthetics** `[OF]` | 1) **Meta Health & Wellness `Core Setup`:** Domains classified as Health & Wellness lose URL paths/UTMs and custom parameters and can have `Purchase`/`Lead` blocked. Audit/appeal legally via **Events Manager → Settings → Data Source Categories → Request Review** (never cloak or evade).<br>2) **ANVISA RDC nº 243/2018:** Bans therapeutic, curative, or miraculous weight-loss claims for dietary supplements.<br>3) **CFM Resolution nº 2.336/2023 vs. Meta conflict:** Although CFM relaxed educational "before & after" medical images in Brazil, **Meta's ad policies still prohibit body before/after ads and Personal Attributes implications** — the stricter rule governs ad delivery. | Run `scripts/policy_lint.py` (includes PT-BR ANVISA & personal-attribute rules), inspect Data Source Categories during `audit`, and document CFM vs. Meta constraints during interview (`A10`). |
| **Betting / Bets / iGaming** `[OF]` | **Lei nº 14.790/2023**, **Portaria SPA/MF nº 1.231/2024**, **Portaria SPA/MF nº 1.964/2026**, and **Portaria Interministerial MF/SECOM/MJSP nº 73/2026** + **CONAR Anexo X**:<br>• Requires active federal **SPA/MF license** (`.bet.br` authorized list) + **prior written Meta authorization** (*Online Gambling and Gaming*) + strict **18+** targeting.<br>• **Mandatory horizontal warning occupying ≥10% of the ad creative**, using one of the 3 official texts: *"Ministério da Fazenda adverte: Apostar pode causar dependência"*, *"Ministério da Fazenda adverte: Apostar faz você perder dinheiro"*, or *"Ministério da Fazenda adverte: Aposta não é investimento"*.<br>• Joint liability extends to agencies, affiliates, and influencers; bans youth appeal/mascots and income promises. | Hard compliance gate in `policy_lint.py` (`gambling-br` HIGH) and `policy-and-compliance.md`. Refuse draft creation if SPA/MF license, Meta written authorization, 18+ targeting, or ≥10% disclaimer is unverified. |
| **Financial Products & Services** `[OF]` | Requires declaring `special_ad_categories: ["FINANCIAL_PRODUCTS_SERVICES"]` (locks age 18–65+, all genders, no lookalikes, no CEP/ZIP targeting), adherence to CVM/Banco Central/SUSEP rules, CPF/CNPJ beneficiary transparency, and checking expanding **Meta Financial Advertiser Verification** mandates for Brazil. | Enforced automatically in `preflight.py` (blocks incompatible targeting under Special Ad Categories) and `policy-and-compliance.md`. |
