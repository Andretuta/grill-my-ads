# Copy, creative engineering, and safe zones

Sources: Meta Engineering (Andromeda Oct 2026, GEM Oct 2026, Lattice) `[OF]`, Meta Business Help safe zones `[OF]`, brag creative laws (MIT), Digitizers creative ref (MIT-0), claude-ads Meta checks (MIT), ai-ads-claude hooks (MIT).

---

## 1. Andromeda + GEM + Lattice: why creative diversity beats micro-tweaks `[OF]`

Meta's modern delivery pipeline operates in three coupled stages:
1. **Meta Andromeda (Retrieval — Oct 2026):** Co-designed ML retrieval engine processing >1 billion ads/second to pull personalized ad candidates directly from visual, audio, and text signals ([Andromeda Co-Design](https://engineering.fb.com/2026/10/28/ml-applications/meta-andromeda-powering-the-next-gen-ads-retrieval-through-model-system-co-design/)).
2. **Meta GEM (Foundation Scoring & Sequence Learning — Nov 2025 / Oct 2026):** LLM-scale *Generative Ads Recommendation Model* acting as the central brain across Meta's model fleet (+18.9% conversions and +12% CTR globally in Meta's Oct 2026 engineering report), powering **Sequence Learning** that matches distinct touchpoints (education → social proof → offer) across a buyer's journey ([GEM Scaling](https://engineering.fb.com/2026/10/13/ml-applications/metas-generative-ads-model-gem-scaling-the-central-model-and-compute-engine-for-frontier-ads-ai/)).
3. **Meta Lattice (Unified Ranking & Auction):** Unifies multi-surface predictions across Feed, Reels, and Stories to choose the final auction winner ([Meta Lattice](https://ai.meta.com/blog/ai-ads-performance-efficiency-meta-lattice/)).

**Practical rule — macro-diversification vs. cosmetic iterations:**
- Visually/structurally similar ads are grouped at the system level for shared learnings (*Entity ID* / semantic clustering). Swapping only a background color or two words in a headline creates **false diversification** that crowds out the same micro-audience rather than unlocking new reach.
- Always validate a campaign's concept portfolio with `python <skill-dir>/scripts/creative_matrix.py --manifest <concepts.json>` (flags pairwise similarity >0.75, missing TOFU awareness coverage for broad/cold campaigns, and budget over-fragmentation).

---

## 2. Intentional format mix & Partnership Ads `[OF]` / `[ST]`

Do not silo accounts into a single format. Andromeda and Lattice reward a deliberate mix matched to production bandwidth:
- **Static images (offer, comparison, social-proof cards):** Fastest to produce, instant comprehension, high efficiency for direct offers, price/value comparisons, and retargeting; typically holds performance longer (**14–28 days**).
- **Native UGC / founder video (9:16 & 4:5):** Excels at cold prospecting, problem-solution narratives, and real product demonstrations; refreshes faster in Reels (**7–14 days** at scale).
- **Partnership / Creator Ads (`facebook_partnership_ad`):** Running creator UGC directly from the **creator's handle** (co-branded with the brand) transfers individual trust and dual-audience signals. In Meta's regional conversion-lift studies (*Together Creates Better* / *Cracking the Creator Code*), allocating ~30% of media to Partnership Ads produced **−45% median cost per incremental purchase** and **+35% median incremental ROAS** vs. brand-only ads `[OF]`. Always secure written paid-usage/whitelisting rights before launching.

---

## 3. Concept card (one per distinct concept)

| Field | Content |
|---|---|
| Name | `<Brand> \| <Format> \| <Angle> \| <Awareness> \| v1` |
| Awareness level / motivator | From [offer-and-awareness.md](offer-and-awareness.md) (`unaware` → `most_aware`) |
| Persona / spokesperson | Who speaks or appears (founder, customer, creator, UI/product only) |
| Hook (0–3s / first line) | ≤ 8 words, visually and verbally specific |
| Primary text — short / long | Short ≤ 125 chars (above "…more"); optional long 3–6 short lines |
| Headline ×2 | Direct + benefit, **≤ 40 chars** |
| Description | **≤ 30 chars** (often hidden by placement) |
| CTA | Valid MCP enum (`SHOP_NOW`, `LEARN_MORE`, `WHATSAPP_MESSAGE`, `SIGN_UP`...) |
| Proof | Specific number, demo, guarantee terms, or real testimonial |
| Asset origin & AI disclosure | `original` / `supplied` / `edited` / `ai_generated` + `self_ai_disclosure` choice |
| Advantage+ Creative policy | Granular `degrees_of_freedom_spec` opt-out for brand/regulated accounts |

---

## 4. Creative laws & copy frameworks

- **Hook decides the first 3 seconds** (or first glance on static); write and storyboard it first.
- **Be specific:** numbers, real product UI/demos, and verifiable mechanisms beat adjectives. Ban generic filler (*"streamline your workflow"*, *"game-changer"*, *"revolutionary"*, *"o melhor do mercado"*).
- **Sound-off readable:** burn in high-contrast captions inside safe zones; hold text long enough to read on mobile.
- **Speak to "you" without violating Personal Attributes:** frame around the situation or product, never assert the viewer's body, illness, finances, or debt (see [policy-and-compliance.md](policy-and-compliance.md)).

| Funnel stage | Framework | Structure |
|---|---|---|
| Cold / unaware–problem | AIDA / PAS | Attention/Problem → Agitate/Interest → Solution/Desire → Action |
| Proof-led / solution-aware | Result-first | Specific outcome → how it works → proof → CTA |
| Retargeting / product-aware | BAB / Objection-crush | Before → After → Bridge (or #1 objection → proof → offer) |

**Hook angles (generate ≥5, pick 3 genuinely different ones):** Problem call-out · Bold specific result · Curiosity gap · Visual pattern interrupt · Social proof first · "Stop doing X" · 2-second live demo · Price/offer contrast · Side-by-side comparison · Founder story.

---

## 5. Official pixel specs & UI safe zones `[OF]`

Unified Meta specs ([Meta Help — Stories/Reels Safe Zone, ID 495200388915591](https://www.facebook.com/business/help/495200388915591)), enforced automatically by `scripts/creative_qa.py` (which inspects both video via `ffprobe` and PNG/JPEG/WebP static images in pure stdlib):

| Placement | Aspect | Canvas (px) | Unsafe UI Overlays | Exact Usable Safe Area | Extra Placement Notes |
|---|---|---|---|---|---|
| **IG Reels / FB Reels / IG Stories** | `9:16` | `1080 × 1920` | **Top 14% (`269 px`)** · **Bottom 35% (`672 px`)** · **Left/Right 6% (`65 px` each)** | **`950 × 979 px`** (`x: 65..1015`, `y: 269..1248`) | On **Reels**, the bottom-right vertical action stack (like/comment/share) adds extra obstruction — shift hooks and captions to center or upper-center-left. Older guides citing 20%/340 px bottom margin are obsolete for unified Reels/Stories ads. |
| **Feed (FB / IG)** | `4:5` | `1080 × 1350` | None while scrolling in-feed | Full frame in-feed; **`1012 × 1230 px`** (`x: 34..1046`, `y: 60..1290`) for IG 3:4 profile grid | Preferred over `1:1` for vertical screen share; IG profile grid crops ~34 px off left and right edges. |
| **Universal fallback** | `1:1` | `1080 × 1080` | None in-feed | Keep ≥5% visual breathing margin | Use only when 4:5 cannot be supplied. |

**Video duration profiles (`creative_qa.py`):** Default `reels`/`stories` `9–20 s`, `feed`/`square_fallback` `≤30 s`, plus configurable `bumper` (`3–8 s`) and `ugc_long` (`20–60 s`) via `duration_profile` so longer narrative UGC or 6-second hooks are not falsely flagged.

---

## 6. Creative sources & pre-upload checklist

Pick assets in order: (1) Advertiser's real photos/videos/testimonials → (2) Creator UGC / Partnership Ads → (3) Opt-in `--repo` product video ([video-brag.md](video-brag.md)) → (4) Founder/customer UGC brief ([assets/video-script.template.md](../assets/video-script.template.md)) → (5) Hosted static image (confirm AI disclosure if generated).

Before upload:
1. Run `python <skill-dir>/scripts/policy_lint.py --file copy.txt --check-lengths` — fix all `HIGH`, justify or resolve `MEDIUM`.
2. Run `python <skill-dir>/scripts/creative_matrix.py --manifest concepts.json` — verify concept diversity and budget fit.
3. Run `python <skill-dir>/scripts/creative_qa.py --manifest creative.json` — verify dimensions, ratios, safe-zone coordinates, copy lengths, and text lint, then inspect live `ads_get_ad_preview` across placements.
