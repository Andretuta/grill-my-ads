# Plan and launch contracts

This reference documents the offline file contracts, CLI validators, MCP adapters, scoped run journal, and activation gates that back `/grill-my-ads doctor`, `plan`, and `create`. All six launch scripts (`doctor.py`, `plan_builder.py`, `preflight.py`, `snapshot_adapter.py`, `run_journal.py`, `draft_diff.py`) run offline on Python 3.9+ stdlib and emit UTF-8 JSON (`version: 1`, `schema_version: 1`). See [guardrails](guardrails.md) and [MCP catalog](mcp-catalog.md) for connected tool rules.

## Quick cheat sheet

| Phase | Command | Gate / outcome |
|---|---|---|
| 1. Check readiness | `python scripts/doctor.py [--capabilities caps.json \| --list-tools]` | Verifies Python/FFmpeg/Node/`tzdata`, MCP pillars, native rules, and Employee-token auth rules. |
| 2. Build plan | `python scripts/plan_builder.py brief.json --output plan.json [--live]` | Compiles a ~25-line brief into v1 `plan.json` (runs `utm.py`, `budget.py`, `policy_lint.py`, and granular `degrees_of_freedom_spec`). |
| 3. Validate plan | `python scripts/preflight.py plan.json [--live]` | Exit `0` when valid (local) or zero errors/pending (`--live`); outputs `plan_digest` and exposure bounds. |
| 4. Create drafts | `run_journal.py <j> init` → `approve-plan` → `begin-create` → MCP create → `record-created` (or `mark-uncertain` + `reconcile`) | Atomic writes + `.lock`; prevents duplicate objects on timeout. |
| 5. Adapt & diff | `snapshot_adapter.py --input raw.json --scope launch_review --output snap.json` → `draft_diff.py plan.json snap.json <j>` | Eliminates manual JSON translation; computes `review_digest` on zero drift. |
| 6. Activate & confirm | `approve-activation` → re-read → `begin-activation` → MCP activate → `record-activation` → `confirm-active` | Single-use approval; requires configured **and** `effective_status == "ACTIVE"` on every non-creative target. |
| 7. Live edit rollback | `snapshot-before-edit <plan> <id> <snap>` → edit → `plan-rollback <plan> <id>` | Stores immutable `before_state` and produces exact revert payload if a live change regresses. |

---

## 1. Mode and capability check (`doctor.py`)

Run `scripts/doctor.py` before connected work to inspect local dependencies, list available scripts, and classify usable modes from sanitized client observations.

```bash
python scripts/doctor.py
python scripts/doctor.py --list-tools
python scripts/doctor.py --capabilities <capabilities.json>
```

Without `--capabilities`, `doctor.py` checks local environment support (`python`, `supported` `>= 3.9`, `ffprobe_available`, `ffmpeg_available`, `node_available`, `npx_available`, `tzdata_available`), sets `connector: "unverified"`, leaves connected modes `blocked`, and keeps local modes `available`.

### Authentication and governance guidance

- **Employee-role System Users only**: The official Meta Ads MCP (`https://mcp.facebook.com/ads`) **rejects Admin-role System User tokens**. Authenticate via an **Employee-role System User token** with `ads_mcp_management` (plus pillar scopes such as `catalog_management`, `business_management`, `pages_show_list`, `instagram_basic`) or OAuth (*Facebook Login for Business*).
- **Native Agent Rules path**: Configure or audit portfolio guardrails in **Meta Business Suite → Settings → Integrations → Ads MCP server**. When `native_rules.state` is `"no_active_rules"` or `"unverified"`, `doctor.py` outputs this exact path under `governance.business_suite_path` and `native_rules.business_suite_path`.

### Sanitized capabilities v1 schema

`--capabilities` accepts a strict allowlist of fields. Any extra field (such as tokens or credentials) is rejected with exit code `2` without echoing its value.

| Field | Allowed values / rules |
|---|---|
| `version` | Integer `1`. |
| `connector` | `"visible"`, `"unavailable"`, or `"unverified"`. If not `"visible"`, `account`, `tools`, and `"granted"` permissions must not be present. |
| `observed_at` | ISO 8601 timestamp with UTC offset (`Z`, `z`, `±HH:MM`, or Graph API `±HHMM`), not in the future. |
| `account` | `null` or `{"id": "<numeric string without act_>", "currency": "<3-letter uppercase ISO>", "timezone": "<IANA zone or UTC>"}`. |
| `permissions` | Optional object with keys `read` and/or `manage`, each `"granted"`, `"denied"`, or `"unverified"`. |
| `tools` | Array of observed Meta Ads tool identifiers matching `(?:mcp__[A-Za-z0-9_.-]+__)?(ads_[a-z0-9_]+)`. |
| `native_rules` | Optional object (defaults to `{"state": "unverified"}`) describing observed Meta MCP agent rules. |

### Native agent rules states

| `native_rules.state` | Requirements | Effect on modes |
|---|---|---|
| `"unverified"` | `rules` omitted or empty; `evidence_ref` optional. | Does not change mode status; prompts inspection at the Business Suite path. |
| `"no_active_rules"` | Non-null `account`, sanitized `evidence_ref`, and empty/omitted `rules`. | Modes with required permissions/tools report `"available"`; recommends adding spend caps at the Business Suite path. |
| `"active"` | Non-null `account`, sanitized `evidence_ref`, and non-empty `rules` array (`action`: `"create_draft"`, `"activate"`, or `"increase_budget"`; `effect`: `"deny"` or `"review"`; sanitized `scope_ref`). | Matching launch modes (`create_draft` or `activate`) report `"verify_scope"`. Confirm rule scope against target assets and honor it. |

### Modes and exit codes

| Mode | Type | Requirements (in addition to Python 3.9+) |
|---|---|---|
| `plan`, `roi`, `audit_from_export` | Local | None (`"available"` on Python 3.9+). |
| `audit_live` | Connected | `connector: "visible"`, verified `account`, `permissions.read: "granted"`, tools `ads_get_ad_accounts` + `ads_get_ad_entities`. |
| `signals_audit` | Connected (pillar) | `audit_live` + `ads_get_datasets`, `ads_get_dataset_quality`. |
| `experiments_live` | Connected (pillar) | `audit_live` + `ads_experiment_check_eligibility`, `ads_experiment_list_tests`. |
| `catalog_live` | Connected (pillar) | `audit_live` + `ads_catalog_list_catalogs`, `ads_catalog_get_diagnostics`. |
| `preview` | Connected | `audit_live` + `ads_get_ad_preview`. |
| `create_draft` | Connected (write) | `audit_live` + `permissions.manage: "granted"` + `ads_create_campaign`, `ads_create_ad_set`, `ads_create_creative`, `ads_create_ad` (checked against `native_rules` action `create_draft`). |
| `activate` | Connected (write) | `preview` + `permissions.manage: "granted"` + `ads_activate_entity` (checked against `native_rules` action `activate`). |

Exit codes: `0` on valid output (including `--list-tools`), `2` on `ContractError`.

---

## 2. Plan builder and preflight (`plan_builder.py` + `preflight.py`)

### Building a v1 plan from a concise brief (`plan_builder.py`)

Instead of hand-authoring ~120 lines of strict JSON, pass a ~25-line brief JSON (for `website`, `whatsapp`, or `instant_form`) to `scripts/plan_builder.py`:

```bash
python scripts/plan_builder.py <brief.json> [--output <plan.json>] [--live]
```

`plan_builder.py` deterministically:
- converts major units (`amount`, `approved_total`) to minor units via `budget.to_minor_units()` and places `settings.budget` strictly at campaign (`CBO`) or ad-set (`ABO`) level;
- runs `utm.build(..., parameters_only=True)` on `website` destinations to populate `ads[*].settings.url_parameters`;
- runs `policy_lint.lint()` over every copy field and rejects `HIGH` policy findings (exit `2`);
- expands `creative_enhancements_policy` (`"opt_out_all"`, `"selective"`, `"allow_defaults"`) into granular `degrees_of_freedom_spec.creative_features_spec` inside `creative.settings` (blocking `allow_defaults` for Special Ad Categories);
- validates the resulting plan with `preflight.validate_plan()`, exiting `0` if valid (or live-ready with `--live`), `1` if validation issues remain, or `2` on `ContractError`.

### Plan contract v1 (`assets/plan.template.json` + `preflight.py`)

You can also start from [assets/plan.template.json](../assets/plan.template.json) and validate directly with `scripts/preflight.py`:

```bash
python scripts/preflight.py <plan.json>          # local planning mode
python scripts/preflight.py <plan.json> --live   # live draft-build gate
```

Exit codes: `0` when `valid: true` (local) or `live_ready: true` (`--live`, warnings only); `1` on blocking `error` (local) or any `error`/`pending` (`--live`); `2` on `ContractError`. `plan_digest` is the SHA-256 hex digest of canonical JSON.

### Core plan validations

- **Account & timezone**: numeric `id` (1–40 digits without `act_`), 3-letter uppercase `currency`, valid IANA `timezone` or `"UTC"`. On Windows without `tzdata`, `preflight.py` emits explicit warnings for non-UTC account timezones and `start_at`/`end_at` offset checks instead of silently skipping validation.
- **Schedule & evergreen daily**: `start_at` and `end_at` accept aware ISO timestamps (`Z`, `z`, `±HH:MM`, Graph API `±HHMM`) matching the account's UTC offset. When `budget.type == "daily"` and `budget.hard_total is False`, `end_at` is optional (evergreen campaign: `scheduled_total_minor: null`, `scheduled_total_basis: "evergreen_daily"`, with a periodic pacing review warning).
- **Special Ad Categories & targeting rules**: `campaign.settings.special_ad_categories` must contain only known Meta enums (`FINANCIAL_PRODUCTS_SERVICES`, `EMPLOYMENT`, `HOUSING`, `ISSUES_ELECTIONS_POLITICS`) or `[]`. When `FINANCIAL_PRODUCTS_SERVICES`, `EMPLOYMENT`, or `HOUSING` is declared, `preflight.py` rejects `age_max < 65`, restricted `genders`, `zips` in `targeting`/`geo_locations`, and `lookalike` audiences.
- **Optimization goals**: checked against standard ODAX goals (blank is `pending`; non-standard/custom values emit a `warning` to confirm against the live schema).
- **Copy policy lint**: `preflight.py` runs `policy_lint.lint()` over every text field in `creative.settings.copy` — `HIGH` findings fail with `error`, `MEDIUM` findings emit `warning`.
- **Advantage+ Creative (`degrees_of_freedom_spec`)**: legacy single-toggle `standard_enhancements` is rejected with `error` (Marketing API v22+ Error 100 / subcode 3858504). Declare `creative_enhancements_policy` (`"opt_out_all"`, `"selective"`, or `"allow_defaults"`) and granular `degrees_of_freedom_spec.creative_features_spec` (`enroll_status`: `"OPT_IN"` or `"OPT_OUT"`). `allow_defaults` is rejected for Special Ad Categories and warns otherwise.
- **Website tracking & public URLs**: `url_ok()` blocks `localhost`, `.local`/`.internal`, private/loopback/link-local/reserved IPs, and embedded credentials. On `website` ads, `preflight.py` warns if `url_parameters` or `meta_ad_id` is missing and errors if credentials/PII appear in `url_parameters`.
- **Incremental Attribution**: if `ad_set.settings.attribution_model == "incremental"`, `preflight.py` requires `objective` in `OUTCOME_SALES | OUTCOME_ENGAGEMENT | OUTCOME_LEADS`, `destination.type == "website"`, no bid/cost cap (`bid_strategy` omitted or `LOWEST_COST_WITHOUT_CAP`, no `bid_amount`), and emits an immutability warning.
- **Media fit & DPA**: `feed` requires `4:5`/`1:1`, `stories`/`reels` require `9:16`, `other` warns. Catalog/DPA creatives with numeric `product_set_id` do not require a manual `media` array.

### Budget rules and Meta daily flexibility exposure

- **CBO vs ABO**: `CBO` places `settings.budget` (`{"type", "amount_minor"}`) on `campaign` only; `ABO` places it on every `ad_set` only.
- **Lifetime (`type: "total"`)**: `scheduled_total_minor` equals the sum of configured amounts (`configured_lifetime_amount`); `budget.cap` must be omitted.
- **Daily (`type: "daily"`)**: always warns that daily amount is a delivery setting. `preflight.py` computes Meta's official flexibility bounds:
  - `max_single_day_minor`: `round(daily × 1.75)` (or `round(daily × 2.10)` when `budget.budget_sharing: true`);
  - `weekly_cap_minor`: `daily × 7` (or `round(daily × 8.4)` with `budget_sharing`);
  - `short_flight_exposure_minor`: computed for flights `< 7` calendar days; if `hard_total: false`, emits an explicit warning showing exact worst-case exposure and recommending `total` budget or a verified spend cap.
- **Daily with `hard_total: true`**: requires `budget.cap` (`mechanism`, `evidence_ref`, `amount_minor <= approved_total_minor`). Any `scheduled_total_minor > approved_total_minor` fails with `error`.

### Destination evidence checklists

`plan.measurement` is keyed by `ad_set` key. Each evidence object requires `{"state": "pending" | "configured" | "verified" | "failed", "evidence_ref": "<sanitized ref>"}`. Only `verified` with a valid sanitized `evidence_ref` clears `--live`; `failed` is an `error`.

| Destination | Required `destination` fields & constraints | Required `measurement.<ad_set_key>` evidence |
|---|---|---|
| `website` | Public HTTP(S) `url`. For `OFFSITE_CONVERSIONS`, `VALUE`, or `OUTCOME_SALES`: also numeric `dataset_id` and `event`. | Always `utm_capture`. For conversions/sales: `event_source` (`browser` \| `server` \| `browser_and_server`), `event_test`; add `deduplication` if `browser_and_server`; if `event` is `Purchase` (case-insensitive), add `value_currency` and **`payment_confirmed_trigger`** (confirming `Purchase` fires only on confirmed payment, never on unpaid Pix/Boleto QR generation). |
| `instant_form` | `objective == "OUTCOME_LEADS"`; numeric `page_id`, `form_id`; creative `page_id` matches destination. | `lead_terms`, `test_lead`, `crm_delivery`, `follow_up`. |
| `whatsapp` | `objective` in `ENGAGEMENT \| LEADS \| SALES`; numeric `page_id`, `whatsapp_asset_id`; creative `page_id` matches; optional `whatsapp_mode`: `"manual_app"` (default) or `"cloud_api"`. `MESSAGING_PURCHASE_CONVERSION` requires `"cloud_api"`. | Always `linked_destination`, `conversation_test`, `follow_up`, `qualified_lead_and_sales`. When `whatsapp_mode == "cloud_api"`, also **`ctwa_clid_capture`** (1st webhook `referral`) and **`template_24_72h_ready`** (<24h SLA + approved 24h–72h Free Entry Point recovery templates). |
| `messenger` | `objective` in `ENGAGEMENT \| LEADS \| SALES`; numeric `page_id`; matching creative `page_id`. | `conversation_test`, `follow_up`, `qualified_lead_and_sales`. |
| `instagram_direct` | `objective` in `ENGAGEMENT \| LEADS \| SALES`; numeric `page_id`, `instagram_actor_id`; matching creative `page_id`. | `linked_destination`, `conversation_test`, `follow_up`, `qualified_lead_and_sales`. |
| `app` | `objective` in `APP_PROMOTION \| SALES \| TRAFFIC`; numeric `app_id`, public `store_url`. | `sdk_or_mmp_events`, `install_or_event_test`. |
| `phone_call` | `objective` in `LEADS \| TRAFFIC \| SALES`; numeric `page_id`, sanitized `call_destination_ref` (no raw personal phone numbers); matching creative `page_id`. | `call_routing_test`, `follow_up`. |
| `catalog` | `objective` in `SALES \| TRAFFIC \| ENGAGEMENT`; numeric `catalog_id`, `product_set_id`, `dataset_id`, `event` (optional public fallback `url`). | `catalog_match_rate`, `event_test` (plus `value_currency` and `payment_confirmed_trigger` if `event` is `Purchase`). |

---

## 3. Deterministic MCP snapshot adapter (`snapshot_adapter.py`)

Never translate raw Meta Ads MCP / Graph API readbacks into `snapshot.json` by hand. Use `scripts/snapshot_adapter.py` so the audit layer verifies the real platform readback without manual editing:

```bash
python scripts/snapshot_adapter.py \
  --input <raw-mcp-readback.json> \
  --scope launch_review|reconciliation \
  [--output <snapshot.json>] \
  [--plan <plan.json>] [--journal <journal.json>] [--lookup-key <key>]
```

- Strips `act_` account prefixes; normalizes Graph API `-0300`/`+0000` timestamps to ISO 8601; converts string `daily_budget`/`lifetime_budget` to `{"type", "amount_minor"}`; extracts placement keys out of `targeting` into `placements`; flattens simple `geo_locations: {"countries": [...]}` while preserving richer geo rules (`zips`, `cities`, `regions`); extracts `degrees_of_freedom_spec`; preserves literal `effective_status`; maps `ad_format` (`MOBILE_FEED_STANDARD`, `INSTAGRAM_REELS`, etc.) into placement groups; and computes sanitized preview references without keeping raw signed URLs.
- Marks `complete: false` automatically whenever `paging.next`, `has_next: true`, or `truncated: true` is present so `draft_diff.py` blocks incomplete readbacks.
- Extracts only allowlisted fields and rejects Meta access tokens (`EAA...`) or personal email addresses in retained strings without echoing them (exit `2`).
- Runs `launch_model.validate_snapshot()` before emitting the v1 snapshot.

---

## 4. Scoped run journal, recovery, and live-edit rollback (`run_journal.py`)

`scripts/run_journal.py` keeps an append-only event log and per-ID state table bound to one `plan_digest` and one `account`.

### Atomic writes and `.lock` file

- Mutating subcommands acquire an exclusive non-blocking lock on `<journal>.lock` (`msvcrt.locking` on Windows, `fcntl.flock` on POSIX); contention exits `2`. (`*.lock` is ignored in `.gitignore`.)
- Writes go to a same-directory temporary file, `flush()` + `os.fsync()`, and swap in atomically via `os.replace()` (+ parent dir `fsync` on POSIX).

### Subcommand reference

General form: `python scripts/run_journal.py <journal.json> <subcommand> [args...]`

| Subcommand | Arguments | Purpose |
|---|---|---|
| `show` | *(none)* | Read and print the saved journal without locking or mutating it. |
| `init` | `<plan>` | Create a new journal for a live-ready plan (refuses to overwrite existing file). |
| `approve-plan` | `<plan> --evidence-ref <ref>` | Record explicit user approval of this exact `plan_digest`. Auto-records creatives with `existing_id`. |
| `begin-create` | `<plan> <key> <snapshot>` | Log `state: "creating"` **before** calling the MCP create tool using a complete `reconciliation` baseline snapshot proving no collision exists. |
| `record-created` | `<plan> <key> <id> --evidence-ref <ref>` | Record a confirmed numeric external ID (`source: "create_response"`) for an open `creating` object. |
| `mark-uncertain` | `<plan> <key> --evidence-ref <ref> [--candidate-id <id>]` | Mark a `creating`/`uncertain` operation after a timeout or ambiguous response. |
| `reconcile` | `<plan> <key> <snapshot>` | Reconcile against a fresh `reconciliation` snapshot (`observed_at >= started_at`). Recovers ID (`exit 0`) only on a unique exact identity + safe `effective_status` + canonical settings match; otherwise logs `create_unresolved` (`exit 1`). |
| `clear-retry` | `<plan> <key> <snapshot> --evidence-ref <ref>` | Explicitly clear a zero-candidate uncertain create (`retry_cleared`, `exit 0`) when no matching rows and no `candidate_id` exist. |
| `approve-activation` | `<plan> <snapshot> --evidence-ref <ref>` | Verify a complete `launch_review` snapshot (`observed_at >= plan_approval.confirmed_at` and all `recorded_at`) and bind `activation_approval` to `plan_digest`, `review_digest`, and `activation_ids`. |
| `invalidate-activation` | `<plan> --evidence-ref <ref>` | Explicitly revoke an unused `activation_approval` before activation starts. |
| `begin-activation` | `<plan> <snapshot>` | Final single-use pre-activation gate. Re-checks `draft_diff.compare()` and `approval_matches()` (`observed_at >= activation_approval.confirmed_at`). Opens `activation` (`exit 0`) or **invalidates `activation_approval`** (`status: "blocked"`, `exit 1`). |
| `record-activation` | `<plan> <id> <status> --evidence-ref <ref>` | Record each MCP activation response for an ID in `activation.ids`. Allowed `status`: `ACTIVE`, `ADSET_PAUSED`, `ARCHIVED`, `CAMPAIGN_PAUSED`, `DELETED`, `DISAPPROVED`, `DRAFT`, `ERROR`, `IN_PROCESS`, `PAUSED`, `PENDING_REVIEW`, `PUBLISHING`, `UNCERTAIN`, `WITH_ISSUES`. |
| `confirm-active` | `<plan> <snapshot>` | Verify a post-activation `launch_review` snapshot (`observed_at >= activation.started_at`) confirms configured `ACTIVE` **and** `effective_status == "ACTIVE"` on every non-creative target (`exit 0`); exits `1` while pending or blocked. |
| `snapshot-before-edit` | `<plan> <object_id> <snapshot> --evidence-ref <ref>` | Record an immutable pre-edit `before_state` (`status`, `effective_status`, `settings`, `observed_at`) for a recorded object ID before mutating a live campaign, ad set, creative, or ad. |
| `plan-rollback` | `<plan> <object_id> --evidence-ref <ref>` | Emit the deterministic `rollback_payload` (`status`, `budget`, `settings`) from the latest `snapshot-before-edit` entry to revert a live edit safely if it fails or regresses. |

Exit codes: `0` success, `1` blocking workflow state (`unresolved`, `blocked`, `activation_confirmed: false`), `2` `ContractError`, lock contention, or I/O error.

---

## 5. Draft review and strict activation gate (`draft_diff.py`)

```bash
python scripts/draft_diff.py <plan.json> <snapshot.json> <journal.json>
python scripts/draft_diff.py <plan.json> <snapshot.json> <journal.json> --verify-approval
python scripts/draft_diff.py <plan.json> <snapshot.json> <journal.json> --verify-active
```

`--verify-approval` and `--verify-active` are mutually exclusive. Exit codes: `0` matched/verified, `1` drift/unmatched approval/pending or blocked activation, `2` `ContractError` or malformed input.

### Strict `effective_status == "ACTIVE"` confirmation gate

Under `--verify-active` (and `run_journal.py confirm-active`), configured `status == "ACTIVE"` is **not enough**:

- Every non-creative object (`campaign`, `ad_set`, `ad`) must report **both** `status == "ACTIVE"` **and** `effective_status == "ACTIVE"` (`activation_state: "active"`, `matches: true`, `activation_confirmed: true`, exit `0`).
- If any non-creative object has `effective_status` in `PUBLISHING`, `PENDING_REVIEW`, or `IN_PROCESS` (and no blocking failures exist), `draft_diff.py` reports `activation_state: "pending_activation"`, `matches: false`, `activation_confirmed: false`, exit `1` — wait for Meta review/publishing to settle and read back again.
- If any object has `effective_status` in `DISAPPROVED`, `WITH_ISSUES`, `ERROR`, `DRAFT`, `PAUSED`, `CAMPAIGN_PAUSED`, `ADSET_PAUSED`, `ARCHIVED`, `DELETED`, or `null` (or any settings/status drift), `draft_diff.py` reports `activation_state: "blocked_or_failed"`, `matches: false`, `activation_confirmed: false`, exit `1`.

### `review_digest` and approval invalidation

A clean draft-stage diff computes `review_digest` over `{plan_digest, account, budget_cap, objects (including effective_status and granular settings such as degrees_of_freedom_spec), sorted previews}`, excluding `observed_at` so a fresh identical readback matches. Any plan edit, settings/budget/enhancement drift, or new preview `evidence_ref` alters `review_digest` (or fails `compare()`), causing `begin-activation` to block (`exit 1`) and permanently revoke `activation_approval`.

---

## 6. Credentials and PII handling

- **Keep credentials in the MCP connector**: never store Meta access tokens, OAuth secrets, cookies, or session headers in briefs, plans, capability files, snapshots, journals, URLs, or git.
- **Sanitized references**: `evidence_ref`, `scope_ref`, `call_destination_ref`, and `asset_id` must match `[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}` (no spaces, emails, phone numbers, or query secrets).
- **Zero-echo errors**: `doctor.py` and `snapshot_adapter.py` reject unexpected/sensitive fields without echoing their values.
- **Scope local artifacts**: store live plans, snapshots, and journals only in a user-agreed path (`.gitignore` excludes `ads/` and `*.lock`).

---

## 7. Runnable commands with `examples/launch/`

All commands run from the repository root using the fictional fixtures in [examples/launch/](../examples/launch/README.md).

```bash
# 1. Environment, script inventory, and capability checks
python scripts/doctor.py
python scripts/doctor.py --list-tools
python scripts/doctor.py --capabilities examples/launch/no-connector-capabilities.json
python scripts/doctor.py --capabilities examples/launch/read-only-capabilities.json

# 2. Brief compilation and plan preflight
python scripts/preflight.py assets/plan.template.json
python scripts/plan_builder.py examples/launch/ecommerce-brief.json --live
python scripts/plan_builder.py examples/launch/whatsapp-brief.json --live
python scripts/preflight.py examples/launch/ecommerce-plan.json --live
python scripts/preflight.py examples/launch/whatsapp-plan.json --live

# 3. Deterministic MCP readback adaptation + draft diff (clean & drift)
python scripts/snapshot_adapter.py --input examples/launch/raw-mcp-readback.json --scope launch_review --output tmp-plan-snap.json
python scripts/draft_diff.py examples/launch/ecommerce-plan.json tmp-plan-snap.json examples/launch/ecommerce-draft-journal.json
python -c "import pathlib; pathlib.Path('tmp-plan-snap.json').unlink(missing_ok=True)"
python scripts/draft_diff.py examples/launch/ecommerce-plan.json examples/launch/ecommerce-drafts.json examples/launch/ecommerce-draft-journal.json
python scripts/draft_diff.py examples/launch/ecommerce-plan.json examples/launch/ecommerce-budget-drift.json examples/launch/ecommerce-draft-journal.json

# 4. Journal show, timeout reconciliation, and pre-edit rollback (on temporary copies)
python scripts/run_journal.py examples/launch/ecommerce-draft-journal.json show
python -c "import shutil; shutil.copy('examples/launch/ecommerce-interrupted-journal.json', 'tmp-reconcile-journal.json')"
python scripts/run_journal.py tmp-reconcile-journal.json reconcile examples/launch/ecommerce-plan.json set examples/launch/ecommerce-reconciliation.json
python scripts/run_journal.py tmp-reconcile-journal.json show
python -c "import pathlib; [p.unlink(missing_ok=True) for p in (pathlib.Path('tmp-reconcile-journal.json'), pathlib.Path('tmp-reconcile-journal.json.lock'))]"
python -c "import shutil; shutil.copy('examples/launch/ecommerce-draft-journal.json', 'tmp-edit-journal.json')"
python scripts/run_journal.py tmp-edit-journal.json snapshot-before-edit examples/launch/ecommerce-plan.json 110 examples/launch/ecommerce-drafts.json --evidence-ref fixture/pre-edit
python scripts/run_journal.py tmp-edit-journal.json plan-rollback examples/launch/ecommerce-plan.json 110 --evidence-ref fixture/revert
python -c "import pathlib; [p.unlink(missing_ok=True) for p in (pathlib.Path('tmp-edit-journal.json'), pathlib.Path('tmp-edit-journal.json.lock'))]"
```
