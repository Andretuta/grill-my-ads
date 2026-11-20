# Policy & compliance

Official baseline: [Meta Advertising Standards](https://transparency.meta.com/policies/ad-standards/) `[OF]`. When unsure, call `ads_get_help_article` or inspect the current policy page — Meta policy and applicable local law always override this summary.

---

## 1. Copy linter (`scripts/policy_lint.py`)

Run `python <skill-dir>/scripts/policy_lint.py --file copy.txt --check-lengths` (supports `--text`, `--file` with UTF-8 BOM, `--format text|json`, and Meta recommended length checks `125 / 40 / 30`). Fix every `HIGH` finding before upload; justify or resolve every `MEDIUM`. `preflight.py` runs `policy_lint.py` automatically on `creative.settings.copy`.

| Rule | Examples rejected / flagged | Compliant fix | Severity |
|---|---|---|---|
| **Personal attributes** (EN + PT-BR) | "Are you struggling with anxiety?", "Você está endividado?", "insônia", "calvície", "nome sujo / Serasa", "cansado da sua barriga?" | Speak about the product, method, or situation — never assert the viewer's body, health, finances, or credit status | `HIGH` |
| **Guaranteed results / unrealistic claims** | "Guaranteed to lose 10kg", "cura definitiva", "renda garantida" (Note: valid refund terms like *"satisfação garantida ou seu dinheiro de volta"* are classified `MEDIUM` commercial-guarantee, not `HIGH`) | Use verifiable specifics, process demos, and clear published refund terms | `HIGH` |
| **Before/after** (weight loss, aesthetics, anti-aging) | Side-by-side body/skin photos or "antes e depois" promises | Show product usage, mechanism, or verified educational process without body before/after | `HIGH` |
| **Get-rich / automated income** | "Turn R$100 into R$10,000", "ganhe R$ 5.000 por mês", "fature no automático" | Remove income promises; declare financial category if applicable | `HIGH` |
| **Betting / Bets Brazil (`gambling-br`)** | `bet`, `cassino`, `tigrinho`, `odd`, `banca`, `green`, `apostas` paired with gain promises or missing SPA/MF 1.964/2026 disclaimer | Follow the hard Brazil Bets compliance gate below; never promise returns or target minors | `HIGH` |
| **Health / supplements (ANVISA RDC 243/2018)** | "trata", "previne doença", "seca barriga", "queima gordura localizada", misleading "aprovado pela ANVISA" | Remove therapeutic/curative claims; comply with ANVISA RDC 243/2018 & Meta Health policy | `HIGH` / `MEDIUM` |
| **Fake urgency, fake UI, Meta endorsement** | Fake play buttons, fake notifications, false countdowns, "Meta official/approved" | Real deadlines/stock only; never imply Meta endorsement | `MEDIUM` |
| **Restricted goods / categories** | Loans, credit, crypto, alcohol, supplements, dating, housing, jobs | Verify policy, age 18+, and `special_ad_categories` | `MEDIUM` |
| **Sensational / generic filler** | Excess `!!!`, ALL-CAPS blocks (e.g. `"O MELHOR PRODUTO DO BRASIL"`), *"game-changer"*, *"revolucionário"* | Calm, specific claims with numbers/proof | `LOW` |

---

## 2. Special Ad Categories & Financial Verification `[OF]`

Declare `special_ad_categories` **before** creating the campaign (`preflight.py` validates enums and blocks incompatible targeting):

| Category | Covers | Targeting Restrictions Enforced |
|---|---|---|
| `FINANCIAL_PRODUCTS_SERVICES` | Credit, loans, cards, insurance, investments | Age 18–65+ (no `age_max < 65`), all genders, no lookalikes, no ZIP/CEP targeting, limited detailed targeting |
| `EMPLOYMENT` | Job offers, recruiting | Same |
| `HOUSING` | Rent/sale, mortgages, home insurance | Same |
| `ISSUES_ELECTIONS_POLITICS` | Social issues, elections, politics | Identity authorization + "Paid for by" disclaimer required |

- **Financial advertiser verification:** Expanding by country (2025–2026); verify regulator licensing (in Brazil: CVM / Banco Central / SUSEP + CPF/CNPJ beneficiary transparency) and Meta country requirements before launching.
- **Advantage+ Creative lock for regulated verticals:** Always opt out of automated text/image/background AI rewrites via granular `degrees_of_freedom_spec.creative_features_spec` (`OPT_OUT` on `text_optimizations`, `image_touchups`, `enhance_cta`, etc. — see [mcp-catalog.md](mcp-catalog.md)) so Meta never injects unapproved claims.

---

## 3. Health & Wellness `Core Setup`, ANVISA & CFM 2.336/2023 `[OF]`

- **Meta Health & Wellness Data Source Restrictions (`Core Setup`):** Domains categorized under Health & Wellness (clinics, telemedicine, supplements, medical services) can have **custom parameters and URL paths/UTMs stripped** from Pixel/CAPI or lower-funnel standard events (`Purchase`, `Lead`) restricted.
  - **Official diagnostic & appeal path:** Open **Meta Events Manager → Settings → Data Source Categories**. If misclassified, click **View details → Request Review**.
  - **Strict boundary:** **Never** recommend cloaking, renaming events to evade enforcement, or bypassing Meta's data restrictions. Compliant options are: appealing misclassification, minimizing sensitive health/PHI data in URLs and payloads, and pairing compliant signals with Conversion Lift / MMM / business-side ROI reconciliation (`scripts/roi.py`).
- **Brazil regulatory clash (ANVISA & CFM):**
  - **ANVISA RDC nº 243/2018** prohibits therapeutic, preventive, or miraculous weight-loss claims for dietary supplements.
  - **CFM Resolution nº 2.336/2023** relaxed educational "before & after" medical imagery in Brazil, **but Meta's Advertising Standards still prohibit body before/after ads and Personal Attributes targeting**. The stricter platform rule governs ad review and delivery.

---

## 4. Brazil Betting / iGaming hard gate (2025–2026) `[OF]`

Under **Lei nº 14.790/2023**, **Portaria SPA/MF nº 1.231/2024**, **Portaria SPA/MF nº 1.964/2026**, **Portaria Interministerial MF/SECOM/MJSP nº 73/2026**, **CONAR Anexo X**, and Meta's [Restricted Goods & Services — Gambling](https://transparency.meta.com/policies/ad-standards/restricted-goods-services):
1. Operator must hold an active federal **SPA/MF authorization** (`.bet.br` authorized list).
2. Ad account must hold **prior written Meta authorization** (*Online Gambling and Gaming*).
3. Strict **18+** age targeting; zero youth appeal, mascots, or income/investment promises.
4. Every creative must display horizontally across **≥10% of the creative area** one of the **3 mandatory Ministry of Finance warnings**:
   - *"Ministério da Fazenda adverte: Apostar pode causar dependência"*
   - *"Ministério da Fazenda adverte: Apostar faz você perder dinheiro"*
   - *"Ministério da Fazenda adverte: Aposta não é investimento"*

Refuse to generate live launch drafts if any of items 1–4 is unverified.

---

## 5. AI disclosure & Privacy (LGPD / ANPD / GDPR / CCPA) `[OF]`

- **AI disclosure:** Record asset provenance (`original`, `supplied`, `edited`, `ai_generated`), usage rights, and the advertiser's disclosure choice against the live account's `self_ai_disclosure` schema ([Meta AI transparency](https://about.fb.com/news/2025/02/gen-ai-transparency-metas-ads-products/)).
- **Privacy & ANPD Legitimate Interest:** Advertiser is the controller ([Meta LGPD Help, ID 327111418314780](https://www.facebook.com/business/help/327111418314780)). Under **ANPD's *Guia Orientativo sobre Legítimo Interesse***, using legitimate interest (LGPD Art. 7º, IX) for Custom Audiences/CAPI requires a documented **3-step balancing test (LIA: legitimate purpose, necessity, safeguards + opt-out)** and is **forbidden for sensitive personal data** (health, biometrics, religion, political opinion — Art. 5º II & Art. 11).
- **Zero-PII local hashing:** Always process customer lists offline via `python <skill-dir>/scripts/audience_hash.py` (suppresses `--opt-out` before SHA-256, normalizes BR E.164 phones, enforces `--legal-basis` + `--lia-ref`, blocks `--sensitive-data` + `legitimate_interest`, and guarantees zero raw PII in stdout/stderr/logs).

---

## 6. Account health `[PR]`
- Never cloak, bypass review, or spin up throwaway accounts/BMs.
- Verify Business Manager + domain; ramp budgets gradually on new accounts (mind Daily Spending Limits); prevent payment/prepaid Pix failures.
- If restricted: use **Account Quality → Request Review** only.
