# Official Meta Ads MCP catalog (`https://mcp.facebook.com/ads`)

Tools appear as `mcp__<server-id>__ads_*` (prefix varies per install; match by suffix). If deferred, load the schema first (`ToolSearch`). **The loaded schema is the final authority** — if this reference disagrees, follow the schema.

---

## Authentication, permissions & rate-limit hygiene `[OF]`

- **Supported auth flows:** OAuth via *Facebook Login for Business*, User access tokens, or **Employee-role System User tokens** ([Get Started](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-get-started)).
- **CRITICAL auth gotcha:** The official Meta Ads MCP server **explicitly rejects Admin-role System User tokens**. If token auth fails on a valid Business Manager, verify the System User has **Employee** role (not Admin) and asset assignment.
- **Scopes by pillar:**
  - Base read/write: `ads_read` / `ads_management` + dedicated **`ads_mcp_management`**.
  - Optional pillar unlocks: `catalog_management` (DPA/catalogs), `business_management` (BM/rules), `pages_show_list` (Pages/leadgen), `instagram_basic` (IG handles/media).
- **Native Agent Rules:** Portfolio admins manage account/catalog restrictions under **Meta Business Suite → Settings → Integrations → Ads MCP server** ([Rules & Best Practices](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-rules-best-practices)). Verify availability and observed rules with `scripts/doctor.py`.
- **Rate limits & payload hygiene:** The MCP inherits Meta Graph/Marketing API call limits (`x-ad-account-usage`, `x-business-use-case-usage`). Request narrow date windows, minimal fields validated by `ads_get_field_context`, avoid stacking multiple breakdowns in one call, cap pagination, and report truncated payloads.
- **Deterministic handoff (no manual JSON rewriting):** Build `plan.json` from a concise brief with `scripts/plan_builder.py`, validate with `scripts/preflight.py --live`, and convert raw MCP readback (`ads_get_ad_entities`, `ads_get_creatives`, `ads_get_ad_preview`) directly into `snapshot.json` via `scripts/snapshot_adapter.py` before running `scripts/draft_diff.py`.
- **Dry-run validation (`validate_only`):** Whenever the loaded tool schema exposes `validate_only: true` on a create/update endpoint, run a validation pass before real creation (catches missing regional fields like EU `dsa_beneficiary`/`dsa_payor` and structural errors with zero mutation).

---

## Common parameters (every `ads_*`)
| Parameter | Rule |
|---|---|
| `client_conversation_id` | Where supported, generate a schema-compliant ID and reuse it across the whole conversation. |
| `advertiser_request` | Summarize the authorized ad task in the user's words; exclude secrets and PII. |
| `client_model` | Exact model ID if stated by the system; otherwise omit. |
| `ad_account_id` | Numeric, **without** `act_`. |
| Money | **Minor units / cents** (`30.00/day` = `3000`; `scripts/budget.py cents 30`). |
| `hide_ui` | `true` when creating multiple objects in sequence. |

---

## Discovery
| Tool | Use / gotcha |
|---|---|
| `ads_get_ad_accounts` | Lists accounts; check `is_queryable` (surface `not_queryable_reason` if false). |
| `ads_get_pages_for_business` / `ads_get_user_pages` | Available Pages. **Use these.** |
| `ads_get_ad_account_pages` | Only Pages previously used in ads (empty on new accounts). Carries `leadgen_tos_accepted`. |
| `ads_get_ig_accounts`, `ads_get_ig_media` | IG account for `instagram_user_id`; organic posts eligible to boost. |
| `ads_insights_advertiser_context` | Advertiser vertical and account history. |

---

## Creation (always PAUSED / draft)

### `ads_create_campaign`
- Required: `ad_account_id`, `campaign_name`, `objective`, `buying_type=AUCTION`.
- `objective` ODAX only: `OUTCOME_AWARENESS | OUTCOME_TRAFFIC | OUTCOME_ENGAGEMENT | OUTCOME_LEADS | OUTCOME_SALES | OUTCOME_APP_PROMOTION`.
- **Unified Advantage+ (Marketing API v25.0+):** Legacy Advantage+ Shopping/App campaign paths (`smart_promotion_type=AUTOMATED_SHOPPING_ADS`, `SMART_APP_PROMOTION`, and `existing_customer_budget_percentage`) are **deprecated and blocked** ([Advantage+ Campaigns](https://developers.facebook.com/docs/marketing-api/advantage-campaigns)). Use regular campaign creation with CBO + Advantage+ Audience + Advantage+ Placements, and verify state via read-only **`advantage_state_info`** (`advantage_state`, `advantage_budget_state`, `advantage_audience_state`, `advantage_placement_state` — available since v23.0).
- **CBO by default:** `campaign_daily_budget` or `campaign_lifetime_budget` in minor units. ABO only when requested (omit campaign budget/bid; set on ad set).
- `campaign_bid_strategy`: default `LOWEST_COST_WITHOUT_CAP`; `COST_CAP` / `LOWEST_COST_WITH_BID_CAP` only with validated target CPA (incompatible with Incremental Attribution).
- `special_ad_categories` (JSON array; `[]` if none): `FINANCIAL_PRODUCTS_SERVICES`, `EMPLOYMENT`, `HOUSING`, `ISSUES_ELECTIONS_POLITICS` + `special_ad_category_country`.
- Use `valid_optimization_goals` and `recommended_optimization_goal` returned in the response when creating the ad set.
- Verify readback via `ads_get_ad_entities object_ids=[id] level=campaign fields=[..., effective_status, advantage_state_info]`.

### `ads_create_ad_set`
- Required: `ad_account_id`, `campaign_id`, `ad_set_name`, `billing_event` (`IMPRESSIONS`), `optimization_goal`, `targeting` (JSON string).
- Minimal `targeting`: `{"geo_locations":{"countries":["BR"]},"age_min":18}`. **Never invent interest IDs.** Advantage+ Audience is default (hard upper age or strict audience boundaries require `targeting_automation.advantage_audience=0` where permitted). Under Special Ad Categories (`FINANCIAL_PRODUCTS_SERVICES`, `EMPLOYMENT`, `HOUSING`), omit `age_max < 65`, gender filters, ZIP/CEP targeting, and lookalikes.
- Placements: omit = Advantage+ Placements. Manual = `publisher_platforms` + `*_positions` inside `targeting`.
- Under CBO, **never** pass ad-set `daily_budget`, `bid_strategy`, or `bid_amount` (rejected).
- Destination × goal pairs (see [objectives-destinations.md](objectives-destinations.md)):
  - `CONVERSATIONS` / `MESSAGING_PURCHASE_CONVERSION` → `destination_type`: `WHATSAPP | MESSENGER | INSTAGRAM_DIRECT` (+ `promoted_object.page_id`; under `OUTCOME_LEADS`, `CONVERSATIONS` requires `WHATSAPP`).
  - `LEAD_GENERATION` / `QUALITY_LEAD` → Page with Lead ToS accepted + `promoted_object.page_id`.
  - `OFFSITE_CONVERSIONS` / `VALUE` → `promoted_object` with `pixel_id` (+ `custom_event_type`). `OUTCOME_SALES` + `WEBSITE` without a pixel/dataset is rejected.
  - `POST_ENGAGEMENT` → `ON_POST`, `PAGE_LIKES` → `ON_PAGE`, `THRUPLAY` → `ON_VIDEO`, `PROFILE_VISIT` / `VISIT_INSTAGRAM_PROFILE` → `FACEBOOK_PAGE` / `INSTAGRAM_PROFILE`.
- Confirm attribution specs against 2026 supported windows (`1d_click`, `7d_click`, `1d_view`, `1d_engaged_view` / `1d_engage_through`; `7d_view`/`28d_view` deprecated Jan 12, 2026). Incremental Attribution is immutable after publishing.

### `ads_create_creative`
- Image: `ad_account_id`, `page_id`, `link_url`, `image_hash` or `image_url`. Video: `video_id` + thumbnail (`image_hash`/`image_url`).
- Placement-customized video: `placement_videos` (2–10; one fallback without platforms) for 9:16 (Stories/Reels) + 4:5 (Feed).
- Static carousel: `cards` (2–10). Catalog/DPA: `product_set_id`. Boost post: `object_story_id` (`pageid_postid`). Creator co-branded: `facebook_partnership_ad`.
- Text: `message` (primary), `headline`, `description`, `call_to_action_type` (`LEARN_MORE`, `SHOP_NOW`, `SIGN_UP`, `WHATSAPP_MESSAGE`, `MESSAGE_PAGE`, `GET_OFFER`, `DOWNLOAD`, `INSTALL_MOBILE_APP`). `instagram_user_id` delivers on IG. `display_link` is immutable.
- **Advantage+ Creative granular opt-out (`degrees_of_freedom_spec`) `[OF]`:** Starting in Marketing API v22.0, the legacy blanket `standard_enhancements` toggle was deprecated (passing it throws **`Error 100 / error_subcode: 3858504`**). Control each enhancement individually inside `degrees_of_freedom_spec.creative_features_spec` with `{"enroll_status": "OPT_OUT" | "OPT_IN"}` ([Degrees of Freedom Spec](https://developers.facebook.com/docs/marketing-api/reference/ad-creative-degrees-of-freedom-spec)):
  - Key features: `text_optimizations`, `image_touchups`, `image_templates`, `pac_relaxation`, `enhance_cta`, `video_auto_crop`, `video_filtering`, `video_highlight`, `video_uncrop`, `advantage_plus_creative`.
  - Always opt out of unapproved text/image/music AI rewrites for regulated verticals (health, finance, betting, legal) and re-audit after any ad duplication (duplication can silently re-enable defaults).
- `self_ai_disclosure`: check live schema values; confirm asset provenance and advertiser disclosure decision before creation.

### `ads_create_ad`
- Required: `ad_account_id`, `ad_set_id`, `ad_name`, `creative` (`{"creative_id":"..."}`) or `source_ad_id`.
- Verify exact creation response and literal `effective_status` via `snapshot_adapter.py` + `draft_diff.py`.

---

## Media, review, publish & read tools

| Area | Tools & operational rules |
|---|---|
| **Media** | `ads_creative_upload_media` (`LOCAL_FILE` if MCP Apps supported, or direct public `URL` — sign-in Drive/Dropbox links fail); `ads_get_ad_images`, `ads_get_ad_videos` (video usable only when `ready`). |
| **Review** | `ads_get_ad_preview` (`ad_id` or `creative_id`, no `ad_account_id` — **always paste `preview_url`**; retry once with `creative_id` if fresh draft preview fails); `ads_get_creatives`, `ads_get_creative_ads`, `ads_get_opportunity_score`. |
| **Publish & edit** | `ads_activate_entity` (only exact approved IDs after `--verify-approval`; then verify literal `effective_status == "ACTIVE"` via `--verify-active`); `ads_update_entity` (pause `status=PAUSED`, budget, name, dates — run `run_journal.py snapshot-before-edit` first so `plan-rollback` can revert if needed); `ads_creative_update`, `ads_creative_delete` (delete only on explicit request). |
| **Read & diagnostics** | `ads_get_ad_entities`, `ads_get_field_context`, `ads_get_errors`, `ads_account_get_activity_logs` (audit learning resets), `ads_insights_performance_trend`, `ads_insights_anomaly_signal`, `ads_insights_industry_benchmark`, `ads_insights_auction_ranking_benchmarks`, `ads_insights_advertiser_context`. |
| **Audiences** | `ads_create_custom_audience`, `ads_update_custom_audience`, `ads_update_custom_audience_users` (always hash offline via `scripts/audience_hash.py` with legal basis/LIA + opt-out suppression), `ads_get_custom_audience`, `ads_get_ad_account_custom_audiences`, `ads_get_custom_audience_adsets`, `ads_delete_custom_audience` (explicit request only). |
| **Pixel / dataset** | `ads_get_datasets`, `ads_get_dataset_details`, `ads_get_dataset_quality` (EMQ), `ads_get_dataset_stats`, `ads_get_customconversions`, `ads_pixel_event_*`, `ads_pixel_parameter_*`. |
| **Experiments** | `ads_experiment_check_eligibility`, `ads_experiment_abtest_create_test|get_test|update_test`, `ads_experiment_lift_create_test|get_test`, `ads_experiment_list_tests`. |
| **Catalog (DPA)** | `ads_catalog_list_catalogs`, `ads_catalog_create`, `ads_catalog_list_products`, `ads_catalog_product_create|update`, `ads_catalog_list_product_sets`, `ads_catalog_create_product_set`, `ads_catalog_list_product_feeds`, `ads_catalog_create_product_feed`, `ads_catalog_get_diagnostics`, `ads_catalog_get_dynamic_ads_health`, `ads_catalog_list_dpa_eligible_catalogs`, `ads_catalog_event_source_*` (pair with `scripts/catalog_qa.py`). |
| **Research & help** | `ads_library_search` (ad longevity is an observed presence clue, not proof of profitability), `ads_get_help_article`, `ads_boost_ig_post`. |

## Does NOT exist / deprecated (never call)
`ads_catalog_get_catalogs` (use `ads_catalog_list_catalogs`), `ads_activate_entity(status: PAUSED)` (pausing uses `ads_update_entity`), legacy objectives (`TRAFFIC`, `LINK_CLICKS`, `CONVERSIONS`), legacy ASC/AAC params (`smart_promotion_type=AUTOMATED_SHOPPING_ADS`, `SMART_APP_PROMOTION`, `existing_customer_budget_percentage` — blocked v25.0+), legacy single-toggle `standard_enhancements` (use granular `degrees_of_freedom_spec.creative_features_spec` — v22.0+), and Insights API `7d_view`/`28d_view` attribution windows (removed Jan 12, 2026).

Primary docs: [Overview](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-overview) · [Get Started](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-get-started) · [Rules](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-rules-best-practices) · [Creation Tools](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-tools-ad-creation-and-management) · [Reporting Tools](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-tools-comprehensive-reporting) · [MCP API Reference](https://developers.facebook.com/docs/marketing-api/reference/ads-mcp-server/).
