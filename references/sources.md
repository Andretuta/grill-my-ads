# Sources and refresh notes

`[OF]` official Meta / legal or regulatory authority · `[ST]` large-sample empirical or provider study · `[PR]` practitioner heuristic. All official connector, API, regulatory, and benchmark references below were verified in **November 2026**. Refresh whenever a decision relies on mutable platform behavior, billing taxes, or policy enforcement. Match account-level benchmarks to objective, currency, and market before applying them.

---

## Skills / repos this skill builds on
| Repo | License | Used for |
|---|---|---|
| `github.com/Digitizers/meta-ads-mcp` | MIT-0 | Workflow order, guardrails, intake questions, budget/audience/creative refs |
| `github.com/Hainrixz/claude-ads` (≈ `AgriciDaniel/claude-ads`) | MIT | Meta audit checklist + category scoring |
| `github.com/latent-spaces/brag` | MIT | Opt-in repo inspection, creative laws, video pipeline |
| `github.com/mattpocock/skills` (grilling) | — (technique) | Round-based design-tree interview |
| `github.com/coreyhaines31/marketingskills` | MIT | Shared product-context template pattern |
| `github.com/zubair-trabzada/ai-ads-claude` | MIT | Hook taxonomy, video scripts |
| `github.com/borghei/Claude-Skills` (paid-ads) | MIT | Phase budget split reference, pre-launch checklists |

---

## Meta Engineering, Architecture & Advantage+ `[OF]`
1. **Meta GEM (Oct 2026):** [Meta's Generative Ads Model (GEM): Scaling the Central Model and Compute Engine](https://engineering.fb.com/2026/10/13/ml-applications/metas-generative-ads-model-gem-scaling-the-central-model-and-compute-engine-for-frontier-ads-ai/)
2. **Meta GEM Training (Aug 2026):** [GEM Training: How Meta Doubled the Efficiency of Its LLM-Scale Ads Foundation Model](https://engineering.fb.com/2026/08/03/ml-applications/gem-training-how-meta-doubled-the-efficiency-of-its-llm-scale-ads-foundation-model/)
3. **Meta GEM Overview (Nov 2025):** [Meta's Generative Ads Model (GEM): The Central Brain](https://engineering.fb.com/2025/11/10/ml-applications/metas-generative-ads-model-gem-the-central-brain-accelerating-ads-recommendation-ai-innovation/)
4. **Meta Andromeda (Oct 2026):** [Meta Andromeda: Powering the Next Generation of Ads Retrieval Through Model-System Co-Design](https://engineering.fb.com/2026/10/28/ml-applications/meta-andromeda-powering-the-next-gen-ads-retrieval-through-model-system-co-design/) · [Dec 2024 launch](https://engineering.fb.com/2024/12/02/production-engineering/meta-andromeda-advantage-automation-next-gen-personalized-ads-retrieval-engine/)
5. **Meta Lattice:** [AI Ads Performance Efficiency with Meta Lattice](https://ai.meta.com/blog/ai-ads-performance-efficiency-meta-lattice/)
6. **Advantage+ Campaign Experience (v25.0 consolidation & `advantage_state_info`):** [Advantage+ Campaigns](https://developers.facebook.com/docs/marketing-api/advantage-campaigns) · [Ad Campaign API Reference](https://developers.facebook.com/docs/marketing-api/reference/ad-campaign)
7. **Advantage+ Creative granular opt-out (`degrees_of_freedom_spec`):** [Ad Creative Degrees of Freedom Spec](https://developers.facebook.com/docs/marketing-api/reference/ad-creative-degrees-of-freedom-spec)
8. **Learning phase, daily budgets (+75%/7×) & Performance 5:** [About the Learning Phase (ID 112167992830700)](https://www.facebook.com/business/help/112167992830700) · [About Daily Budgets (ID 1725302974308722)](https://en-gb.facebook.com/business/help/1725302974308722) · [Performance Marketing Hub](https://www.facebook.com/business/ads/performance-marketing) · auction total value (bid, estimated action rates, ad quality): [About Ad Auctions (ID 430291176997542)](https://www.facebook.com/business/help/430291176997542) (verified December 2026)
9. **Vertical safe zones (9:16 Reels/Stories):** [Text Overlays and the Safe Zone (ID 495200388915591)](https://www.facebook.com/business/help/495200388915591)

---

## Meta Ads MCP Server `[OF]`
10. **Overview & API Reference:** [Ads MCP Server Overview](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-overview) · [Marketing API Reference](https://developers.facebook.com/docs/marketing-api/reference/ads-mcp-server/)
11. **Auth, Scopes & Native Rules:** [Get Started (Employee System User & scopes)](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-get-started) · [Native Agent Rules & Best Practices](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-rules-best-practices)
12. **Tools:** [Ad Creation & Management](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-tools-ad-creation-and-management) · [Comprehensive Reporting](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-tools-comprehensive-reporting)

---

## Measurement, CAPI, WhatsApp & Incrementality `[OF]`
13. **CAPI, EMQ & Deduplication:** [Customer Information Parameters (EMQ tiers)](https://developers.facebook.com/docs/marketing-api/conversions-api/parameters/customer-information-parameters) · [Deduplicate Pixel and Server Events](https://developers.facebook.com/documentation/ads-commerce/conversions-api/deduplicate-pixel-and-server-events)
14. **Click-to-WhatsApp, CAPI for Business Messaging & Pricing (Jul 2025 / Oct 2026):** [Business Messaging CAPI](https://developers.facebook.com/docs/marketing-api/conversions-api/conversions-api-for-business-messaging) · [Cloud API Text Messages Webhook (`ctwa_clid`)](https://developers.facebook.com/docs/whatsapp/cloud-api/webhooks/reference/text-messages) · [Click-to-WhatsApp Ads](https://developers.facebook.com/documentation/ads-commerce/marketing-api/ad-creative/messaging-ads/click-to-whatsapp) · [WhatsApp Business Platform Pricing](https://developers.facebook.com/docs/whatsapp/pricing/) · [Lead Ads & CRM](https://developers.facebook.com/docs/marketing-api/guides/lead-ads/)
15. **2026 Attribution Changes & Insights:** [Marketing APIs Out-of-Cycle Changes (Jan/Mar 2026)](https://developers.facebook.com/docs/marketing-apis/out-of-cycle-changes/) · [Insights Best Practices](https://developers.facebook.com/documentation/ads-commerce/marketing-api/insights/best-practices)
16. **Incremental Attribution, Lift & Open-Source MMM:** [About Incremental Attribution (ID 2366718460372682)](https://www.facebook.com/business/help/2366718460372682) · [Lift Studies Guide](https://developers.facebook.com/documentation/ads-commerce/marketing-api/guides/lift-studies) · [Meta GeoLift](https://github.com/facebookincubator/GeoLift) ([Docs](https://facebookincubator.github.io/GeoLift/)) · [Meta Robyn](https://github.com/facebookexperimental/Robyn)
17. **GA4 & Privacy:** [GA4 Manual Campaign Data](https://support.google.com/analytics/answer/14264492?hl=en) · [GA4 PII Best Practices](https://support.google.com/analytics/answer/6366371?hl=en)

---

## Policy, AI Disclosure & Brazil Regulatory Authorities `[OF]`
18. **Meta Policies & AI Labeling:** [Meta Advertising Standards](https://transparency.meta.com/policies/ad-standards/) · [Restricted Goods & Services](https://transparency.meta.com/policies/ad-standards/restricted-goods-services) · [Health & Wellness Policy](https://transparency.meta.com/policies/ad-standards/restricted-goods-services/health-wellness/) · [Gen AI Transparency in Meta Ads (Feb 2025)](https://about.fb.com/news/2025/02/gen-ai-transparency-metas-ads-products/)
19. **LGPD & ANPD (Brazil):** [Meta LGPD Help (ID 327111418314780)](https://www.facebook.com/business/help/327111418314780) · [ANPD — Guia Orientativo sobre Legítimo Interesse](https://www.gov.br/anpd/pt-br/documentos-e-publicacoes/Guia_Legitimo_Interesse.pdf)
20. **Brazil Health & Medical Ads:** [ANVISA RDC nº 243/2018 (Supplements)](https://antigo.anvisa.gov.br/documents/10181/3898793/RDC_243_2018_.pdf/) · [Resolução CFM nº 2.336/2023](https://sistemas.cfm.org.br/normas/visualizar/resolucoes/BR/2023/2336)
21. **Brazil Betting / iGaming (2026):** [Portaria SPA/MF nº 1.964/2026 (gov.br)](https://www.gov.br/fazenda/pt-br/assuntos/reforma-tributaria/reforma-tributaria/apostas-de-quota-fixa/legislacao/portarias/portaria-spa-mf-no-1964-de-3-de-julho-de-2026.pdf) · CONAR Anexo X (verify current code at `conar.org.br`)

---

## Empirical Studies & Practitioner References `[ST]` / `[PR]`
22. `[ST]` **Benchmarks, methodology & Brazil market context:** see [benchmarks.md](benchmarks.md) (WordStream/LocaliQ 2026, Triple Whale Nov 2026, Tinuiti Q3 2026, Motion Creative Benchmarks 2026, Haus Incrementality 2026, RD Station Panoramas 2026, IAB Brasil Digital Adspend 2026) and [PagBrasil](https://www.pagbrasil.com) (Brazil checkout/Pix context).
23. `[PR]` **Frameworks & heuristics:** Special Ad Categories ([Jon Loomer](https://www.jonloomer.com/special-ad-categories-meta-ads/)) · Creative Testing Workflow ([Jon Loomer](https://www.jonloomer.com/meta-creative-testing/)) · Minimum Budget Formula ([Stackmatix](https://www.stackmatix.com/blog/meta-ads-minimum-daily-budget-2026)) · Breakeven ROAS ([Stackmatix](https://www.stackmatix.com/blog/break-even-roas)) · MER ([EightX](https://eightx.co/blog/blended-roas-vs-breakeven-mer)) · Awareness Levels ([Succession](https://succession.media/guides/schwartz-awareness-levels-meta-ads/)) · UTMs ([AdManage](https://admanage.ai/blog/utm-parameters-for-facebook-ads)) · Value Equation ([Hormozi](https://alexhormozi.wiki/frameworks/value-equation-explained)).
24. `[PR]` **Field checklist of 19 heuristics:** @Lonamkt_, ["Como vencer no Meta Ads"](https://x.com/Lonamkt_/status/2130069777452290297) (X, 7 Dec 2026). Restated in our own words and mapped to evidence in [field-playbook.md](field-playbook.md); the original text and images belong to the author and are not redistributed here. Read December 2026.

---

## Known gaps
Confirm live permissions, native agent rules, objective/destination pairs, `degrees_of_freedom_spec` sub-features, `self_ai_disclosure` values, exact NFS-e tax rates, WhatsApp BRL rate cards, and experiment eligibility directly in the user's connected client and account.
