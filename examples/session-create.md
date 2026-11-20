# Example session: `/grill-my-ads` (no repo)

Fictional product: **Grão Certo**, a specialty-coffee subscription in São Paulo. IDs, invoices and numbers are fake. Shows the expected *shape* of each phase.

> **Offline `plan` option:** If the user runs `/grill-my-ads plan` — or if `doctor` finds no MCP connector or read-only permissions — the skill runs the exact same interview, viability research and local `preflight.py` validation, then returns the versioned plan and pending account steps for Ads Manager without calling write tools.

---

**User:** /grill-my-ads quero anunciar minha assinatura de café

**Assistant (Phase 0 — `doctor` capability & native-rules check + read-only lookups):**

Ran `doctor` against the connected MCP (`scripts/doctor.py`) before looking up account details:
- **Connector & tools:** read + draft-create + preview + activate tools discovered in this client.
- **Permissions:** `read` granted · `manage` granted on account `111222333`.
- **Native agent rules:** queried separately — `no_active_rules` blocking draft creation or activation on this account (user approval is still required at both plan and activation gates).
- **Available modes:** `plan`, `audit_live`, `create_draft`, `activate`.

📋 **What I already know**
| Item | Found |
|---|---|
| Ad account | `Grão Certo` · `111222333` · BRL · `America/Sao_Paulo` · queryable ✅ |
| Page / IG | Grão Certo Cafés (`444555666`) · `@graocerto` ✅ |
| Pixel / dataset | `Grão Certo Pixel` (`777`) · `Purchase` firing · EMQ 6.1 (CAPI not active; test event not yet verified in this session) ⚠️ |
| History (90d) | 1 boosted post, R$300 spent, 0 tracked purchases |

**Round 1**

❓ **Q1** - **What exactly do you sell?**: price, what arrives, how often?

➡️ I see "a partir de R$79/mês" on your Page. Confirm the plans and what's in the box.

---

❓ **Q2** - **Primary result & where it happens**: (a) subscriptions on the site, (b) WhatsApp conversations, (c) followers.

➡️ (a) Site subscriptions. Your pixel already fires `Purchase`, so Meta can optimize toward actual buyers once we verify the checkout event.

---

❓ **Q3** - **Measurement & attribution key**: what counts as a final sale, where is it recorded, how long does conversion take, and what key joins it to the ad?

➡️ Checkout orders in your store platform (first paid subscription), joined by `meta_ad_id` captured as text from the landing URL. Confirm whether your checkout stores URL parameters and how many days after click most purchases settle.

---

**User:** R$79 e R$129, 250g ou 500g por mês. Assinatura no site. Pedido pago no checkout; salvamos `meta_ad_id` como texto no pedido e quase todas as assinaturas fecham em até 7 dias.

**Round 2**

❓ **Q4** - **Unit economics**: cost of coffee + packaging + shipping + payment fees + refunds on the R$79 plan, and how many months an average subscriber stays?

➡️ Give me the real unit costs and observed retention (if you have a cohort) so we can run `scripts/unit_economics.py` and `scripts/roi.py breakeven` instead of guessing a target CPA.

---

❓ **Q5** - **Budget, ceiling & billing basis**: daily or total budget, currency, timeframe, hard cap? And on your actual Meta invoice / NFS-e in BRL, are Brazilian taxes passed through *por dentro* (`--tax-base total`, e.g. ~12.15% PIS/COFINS + ISS = 13.83% *por fora* on media from Jan 2026 via `scripts/budget.py gross --preset br-2026`) or already included in your reported spend (`inclusive`)?

➡️ Confirm both the budget mechanics (noting Meta's +75%/day & 7×/week daily flexibility) and your exact invoice basis — never assume a fixed rate without checking the NFS-e (see [Regional notes: Brazil](../references/regional-brazil.md)).

---

**User:** custo variável + taxas + frete dá uns R$40 no plano de R$79, assinantes ficam ~4 meses (cenário, sem coorte formal ainda). Quero R$60/dia em BRL por 30 dias (teto aprovado de R$1.800, aceito a variação normal de entrega diária). Na minha NFS-e da Meta Brasil, os tributos de 12,15% vêm por dentro (`--tax-base total`, ou 13,83% por fora sobre a mídia no cartão pós-pago).

**Assistant:**
- First-order contribution margin ≈ `(79 − 40) / 79 = 49%` → `scripts/roi.py breakeven --margin 0.49` → **2.04×** on first order.
- Billing impact confirmed from NFS-e (`scripts/budget.py gross --amount 60 --preset br-2026`): R$60.00/day media = **R$68.30/day billed** (`12.15%` *por dentro* / `13.83%` *por fora*), and `scripts/unit_economics.py` separates `max_cpa_billed` from `max_cpa_media`.
- Scenario LTV (4 months, labeled scenario until cohort data exists) ≈ `4 × R$39 = R$156` → max billed CPA ceiling R$156 (`~R$137` Ads Manager media); working target billed CPA **R$60** (contribution LTV:CAC ≈ 2.6×).
- **Volume scenario (not a hard platform rule):** `scripts/budget.py min --cpa 60 --currency BRL` models **R$428.57/day** for an illustrative 50 events/week per ad set. Actual learning constraints depend on the account, objective and delivery, but at R$60/day and an estimated R$60 CPA you would see roughly ~7 purchases/week — sparse optimization signal. **Push back:**

❓ **Q6** - **Budget vs event volume**: at R$60/day, expected Purchase volume is low (~7/week). Options: (a) optimize for `InitiateCheckout` in 1 consolidated ad set for 14 days while verifying its ratio to paid subscriptions, (b) keep `Purchase` in 1 consolidated ad set with a longer evaluation window and accept slower signal, (c) raise budget.

➡️ (a) for the first 14 days in 1 ad set if checkout-to-purchase drop-off is stable, then evaluate switching to `Purchase` once volume supports it.

*(Rounds 3–4: customer, offer, assets, destination/tracking checks, policy & AI disclosure … omitted. User verifies `InitiateCheckout` test event and `landing_check.py` confirms UTM + `meta_ad_id` survive redirects to checkout.)*

---

**Phase 3: viability (account evidence + `ads_library_search "café especial assinatura"` + sourced market context)**

No comparable conversion history exists in this account yet (only a R$300 boosted post). External studies below are directional context only — not a Brazil CPA forecast (see [benchmarks](../references/benchmarks.md)):
- **Triple Whale Meta Ads benchmarks** (reviewed Nov 2026; provider sample of >41,000 commerce brands across 17 verticals, Nov 2025–Oct 2026, USD): blended median CPM US$15.72 / ROAS 1.88× — global/US provider context, useful for framing dispersion, while breakeven ROAS (2.04×) comes from Grão Certo's own margin.
- **RD Station Panoramas 2026 (Brazil)** (reviewed Nov 2026; 1,351 survey respondents): 72% report regular WhatsApp use in marketing — measures channel adoption, not unit cost.
- **Ad Library clue:** long-running specialty-coffee ads emphasize UGC "unboxing + first sip" 9:16 videos with a first-box offer (duration is a creative research clue, not proof of profitability).

| Option | Objective / goal / destination | Cost & evidence context | Pros | Cons | Missing / blockers |
|---|---|---|---|---|---|
| **A (recommended)** | `OUTCOME_SALES` / `OFFSITE_CONVERSIONS` (`InitiateCheckout` → evaluate `Purchase`) / `WEBSITE` | No account CPA yet; unit-economics ceiling R$156 LTV (target R$60); Triple Whale (>41k brands, Nov 2025–Oct 2026) is global/USD context only | Optimizes toward checkout intent; uses existing pixel & `meta_ad_id` join | Sparse signal at R$60/day; requires monitoring checkout→purchase rate | CAPI (EMQ 6.1); test event must be verified before live build |
| B | `OUTCOME_ENGAGEMENT` / `CONVERSATIONS` / `WHATSAPP` | No account cost/conversation yet; RD Station (1,351 BR respondents) shows 72% adoption, not unit cost; requires tracking conversation → qualified lead → sale separately | High-touch selling in PT-BR | Needs fast reply owner & CRM logging for 3 separate denominators | Linked WhatsApp Business number + CRM attribution key |
| C | `OUTCOME_TRAFFIC` / `LANDING_PAGE_VIEWS` / `WEBSITE` | No account baseline yet; cheaper clicks generally do not imply cheaper subscriptions | Low setup friction | Optimizes for clickers, not buyers | — |

---

**Phase 5: versioned plan (`plan_builder.py`), tracking, `preflight.py` & agreed save path**

Compiled concise brief into a validated versioned plan (`plan.json`, matching [plan.template.json](../assets/plan.template.json)) via `python scripts/plan_builder.py brief.json --output plan.json --live`:

| Item | Value |
|---|---|
| Account | `111222333` · `BRL` · `America/Sao_Paulo` |
| Campaign | `GraoCerto \| SALES \| BR-SP-Broad \| 2026-10` · CBO daily **6000** minor units (R$60/day; max single-day exposure R$105 at 1.75×), 30 days, `approved_total_minor: 180000`, `hard_total: false` |
| Billing basis | Confirmed from advertiser's NFS-e: `media_exclusive` with **12.15% *por dentro*** (`--tax-base total` = 13.83% *por fora* → ~R$68.30/day billed on R$60.00/day media; verify exact rate on invoice) |
| Ad set | `GraoCerto \| SP+30km \| InitiateCheckout` · 25–55 · Advantage+ audience & placements |
| Ads (3 concepts) | `VID9x16 \| FirstSip \| Unaware` · `IMG4x5 \| PriceVsCafeteria \| SolutionAware` · `CAR \| 3Origins \| ProductAware` |
| Tracking (`scripts/utm.py`) | `python scripts/utm.py https://graocerto.com.br/assine --parameters-only` → `utm_source={{site_source_name}}&utm_medium=paid_social&utm_campaign={{campaign.name}}&utm_term={{adset.name}}&utm_content={{ad.name}}&utm_id={{campaign.id}}&meta_ad_id={{ad.id}}&placement={{placement}}` (dynamic source + `meta_ad_id`, verified with `scripts/landing_check.py`) |
| Measurement evidence | `utm_capture: verified`, `event_source: browser`, `event_test: verified` (`InitiateCheckout` test event logged) |
| Copy & QA | `scripts/policy_lint.py` clean; `scripts/creative_qa.py` passed on 9:16 + 4:5 assets; granular `degrees_of_freedom_spec` opt-out; `self_ai_disclosure: OPT_OUT` chosen by user |
| Preflight | `python scripts/preflight.py plan.json --live` → **ready** (0 errors, 0 pending checks) |

❓ **Q7** - **Plan approval & save path**: approve creating these paused drafts, and tell me the path where you'd like me to save the plan, run journal and brief?

**User:** pode criar os rascunhos e salvar tudo em `./graocerto-launch-2026-10/`.

---

**Phase 6: scoped run journal (`run_journal.py`) + paused MCP draft creation**

Record every intent before calling MCP and every returned ID afterward (if any call times out or returns an ambiguous error, run `mark-uncertain` and `reconcile` against account readback before retrying — see [plan and launch](../references/plan-and-launch.md)):

```bash
python scripts/run_journal.py ./graocerto-launch-2026-10/journal.json init ./graocerto-launch-2026-10/plan.json
python scripts/run_journal.py ./graocerto-launch-2026-10/journal.json approve-plan ./graocerto-launch-2026-10/plan.json --evidence-ref chat/plan-approval-2026-10-01
# For each entity (campaign -> set -> creative1..3 -> ad1..3):
#   run_journal.py ... begin-create ... -> MCP create call (PAUSED/DRAFT) -> run_journal.py ... record-created ...
```

MCP calls (abridged; same `client_conversation_id` everywhere, using only parameters exposed by the connected schema):
```jsonc
// ads_create_campaign (PAUSED / DRAFT)
{"ad_account_id":"111222333","campaign_name":"GraoCerto | SALES | BR-SP-Broad | 2026-10",
 "objective":"OUTCOME_SALES","buying_type":"AUCTION","campaign_daily_budget":6000,
 "special_ad_categories":"[]","client_conversation_id":"Q7mK2pX9aB4cD1eF6gH3",
 "advertiser_request":"quero anunciar minha assinatura de café ... pode criar os rascunhos"}
// ads_create_ad_set (no ad-set budget: CBO parent)
{"ad_account_id":"111222333","campaign_id":"<cid>","ad_set_name":"GraoCerto | SP+30km | InitiateCheckout",
 "billing_event":"IMPRESSIONS","optimization_goal":"OFFSITE_CONVERSIONS","destination_type":"WEBSITE",
 "promoted_object":"{\"pixel_id\":\"777\",\"custom_event_type\":\"INITIATED_CHECKOUT\"}",
 "targeting":"{\"geo_locations\":{\"custom_locations\":[{\"latitude\":-23.55,\"longitude\":-46.63,\"radius\":30,\"distance_unit\":\"kilometer\"}]},\"age_min\":25,\"age_max\":55}"}
// ads_creative_upload_media -> ads_get_ad_videos until ready -> ads_create_creative (placement_videos 9:16 + 4:5,
//   self_ai_disclosure:"OPT_OUT") -> ads_create_ad x3 (DRAFT, url_parameters from utm.py --parameters-only)
// ads_get_ad_entities {"object_state":"draft","object_ids":["<cid>","<asid>","<ad1>","<ad2>","<ad3>"]} -> 0 active_errors
```

---

**Phase 7: deterministic readback (`snapshot_adapter.py`), `draft_diff.py` & clickable previews**

Adapt raw MCP readback + placement previews deterministically into `./graocerto-launch-2026-10/review.json` (sanitized, no tokens/PII, no manual LLM transcription) and verify against the approved plan and journal:

```bash
python scripts/snapshot_adapter.py --input ./graocerto-launch-2026-10/raw-mcp-readback.json --scope launch_review --output ./graocerto-launch-2026-10/review.json
python scripts/draft_diff.py ./graocerto-launch-2026-10/plan.json ./graocerto-launch-2026-10/review.json ./graocerto-launch-2026-10/journal.json
```
→ `matches: true`, 0 drift issues, `review_digest: <sha256>`.

Clickable placement previews shown to the user:
- Concept 1 (`<ad1>`): [Feed & Reels preview](https://www.facebook.com/ads/api/preview_iframe.php?…)
- Concept 2 (`<ad2>`): `<preview_url>` · Concept 3 (`<ad3>`): `<preview_url>` (always paste real clickable URLs)

---

**Phase 8: separate activation gate, approval check & `effective_status` verification**

> Activate these 5 reviewed objects in account `111222333` (`<cid>`, `<asid>`, `<ad1>`, `<ad2>`, `<ad3>`) matching `review_digest`?
> Budget: **R$60/day CBO media** (up to **R$105/day** under Meta +75% daily flexibility; nominal 30-day media **R$1,800**). Billing basis confirmed from your NFS-e: **12.15% *por dentro*** (`--tax-base total` = 13.83% *por fora* → **≈ R$68.30/day billed**, nominal 30-day billed ≈ R$2,048.95).

**User:** ok, publica

Record activation approval, re-read a fresh draft snapshot (`fresh-review.json`), and verify approval immediately before calling activation (any material edit or replaced preview invalidates approval):

```bash
python scripts/run_journal.py ./graocerto-launch-2026-10/journal.json approve-activation ./graocerto-launch-2026-10/plan.json ./graocerto-launch-2026-10/review.json --evidence-ref chat/activation-approval-2026-10-01
python scripts/draft_diff.py ./graocerto-launch-2026-10/plan.json ./graocerto-launch-2026-10/fresh-review.json ./graocerto-launch-2026-10/journal.json --verify-approval
python scripts/run_journal.py ./graocerto-launch-2026-10/journal.json begin-activation ./graocerto-launch-2026-10/plan.json ./graocerto-launch-2026-10/fresh-review.json
```

```jsonc
// ads_activate_entity (approved IDs only)
{"ad_account_id":"111222333","entity_id":"<cid>","entity_type":"campaign",
 "object_ids":["<cid>","<asid>","<ad1>","<ad2>","<ad3>"]}
```
→ `PUBLISHING` (recorded with `run_journal.py ... record-activation ...`; treated as **pending**, not yet live).

After a follow-up readback of `ads_get_ad_entities` confirms `effective_status: "ACTIVE"` on the campaign, ad set and 3 ads:
```bash
python scripts/run_journal.py ./graocerto-launch-2026-10/journal.json confirm-active ./graocerto-launch-2026-10/plan.json ./graocerto-launch-2026-10/active-review.json
python scripts/draft_diff.py ./graocerto-launch-2026-10/plan.json ./graocerto-launch-2026-10/active-review.json ./graocerto-launch-2026-10/journal.json --verify-active
```
→ Confirmed active. Brief, plan and run journal saved to the user-agreed folder `./graocerto-launch-2026-10/`. Next: `/grill-my-ads audit` on 2026-10-08 and `/grill-my-ads roi` after the 7-day conversion lag matures.
