# Launch workflow examples

Fictional version 1 fixtures for the offline Meta Ads launch workflow (`doctor.py`, `plan_builder.py`, `preflight.py`, `snapshot_adapter.py`, `draft_diff.py`, `run_journal.py`). See [plan and launch](../../references/plan-and-launch.md) for the full contracts, exit codes, and activation rules.

## Fixtures

| File | Role |
|---|---|
| [no-connector-capabilities.json](no-connector-capabilities.json) | Sanitized capability snapshot with `connector: "unavailable"` — local modes (`plan`, `roi`, `audit_from_export`) are `available`; all connected modes are `blocked`. |
| [read-only-capabilities.json](read-only-capabilities.json) | Sanitized capability snapshot with `connector: "visible"`, verified account `1000000001` (`BRL`, `UTC`), `read: "granted"`, `manage: "denied"`, and read tools — `audit_live` is `available`; write, preview, and pillar modes requiring additional tools are `blocked`. |
| [ecommerce-brief.json](ecommerce-brief.json) | Concise brief input for `plan_builder.py` that deterministically compiles into a live-ready v1 website checkout plan matching `ecommerce-plan.json` (`plan_digest` identical). |
| [whatsapp-brief.json](whatsapp-brief.json) | Concise brief input for `plan_builder.py` showcasing `whatsapp_mode: "cloud_api"` with `ctwa_clid_capture` and `template_24_72h_ready` verified. |
| [ecommerce-plan.json](ecommerce-plan.json) | Live-ready website checkout plan (`OUTCOME_SALES`, `CBO`, `total` budget `35000` minor units = BRL 350.00, `hard_total: true`, `Purchase` event with `browser_and_server` deduplication, `value_currency`, and `payment_confirmed_trigger` verified, granular `degrees_of_freedom_spec` opt-out, dynamic `url_parameters`). |
| [whatsapp-plan.json](whatsapp-plan.json) | Live-ready Click-to-WhatsApp plan (`OUTCOME_ENGAGEMENT`, `ABO`, `daily` budget `4000`/day across 7 calendar days = `28000` nominal minor units, `max_single_day_minor: 7000`, `hard_total: false`, `CONVERSATIONS`, `stories` `9:16` image, granular `degrees_of_freedom_spec` opt-out, all 4 WhatsApp checks verified). |
| [raw-mcp-readback.json](raw-mcp-readback.json) | Realistic raw Meta Ads MCP / Graph API readback (`act_` prefix, `+0000` offsets, string `"lifetime_budget": "35000"`, `geo_locations`, `publisher_platforms`/`*_positions`, `promoted_object`, `object_story_spec`, `degrees_of_freedom_spec`, `url_tags`, `ad_format`) converted by `snapshot_adapter.py` into a v1 `launch_review` snapshot matching `ecommerce-plan.json`. |
| [ecommerce-draft-journal.json](ecommerce-draft-journal.json) | Scoped run journal bound to `ecommerce-plan.json` after plan approval and all four draft IDs recorded (`campaign: 110`, `set: 120` via `reconciled_readback`, `creative: 130`, `ad: 140`). |
| [ecommerce-drafts.json](ecommerce-drafts.json) | Complete `launch_review` snapshot matching `ecommerce-plan.json` and `ecommerce-draft-journal.json`, including `feed` and `reels` previews (`draft_diff.py` passes and emits `review_digest`). |
| [ecommerce-budget-drift.json](ecommerce-budget-drift.json) | Complete `launch_review` snapshot where campaign budget drifted from `35000` to `36000` minor units (`draft_diff.py` fails with exit `1`). |
| [ecommerce-interrupted-journal.json](ecommerce-interrupted-journal.json) | Scoped run journal paused mid-build after a timeout creating ad set `set` (`state: "uncertain"`, `candidate_id: "120"`). |
| [ecommerce-reconciliation.json](ecommerce-reconciliation.json) | Complete `reconciliation` snapshot (`scope: "reconciliation"`) for ad set `Demo site c01` under campaign `110`, used to recover ID `120` without duplicating the ad set. |

All brands, account IDs, object IDs, and numbers are fictional.

## Run from the repository root

### 1. Mode, environment, and script inventory (`doctor.py`)

```bash
# Offline runtime check (Python, ffprobe, ffmpeg, node, npx, tzdata) + governance guidance (exit 0)
python scripts/doctor.py

# Inventory of all CLI scripts in scripts/ (exit 0)
python scripts/doctor.py --list-tools

# No connector available (exit 0; local modes available, connected modes blocked)
python scripts/doctor.py --capabilities examples/launch/no-connector-capabilities.json

# Read-only account access (exit 0; audit_live available, write/preview/pillar modes blocked)
python scripts/doctor.py --capabilities examples/launch/read-only-capabilities.json
```

### 2. Brief builder and plan preflight (`plan_builder.py` + `preflight.py`)

```bash
# Blank template: valid local plan (exit 0; live_ready is false because fields are pending)
python scripts/preflight.py assets/plan.template.json

# Compile concise briefs into validated v1 plans (exit 0; live_ready: true)
python scripts/plan_builder.py examples/launch/ecommerce-brief.json --live
python scripts/plan_builder.py examples/launch/whatsapp-brief.json --live

# Live-ready e-commerce (CBO total) and WhatsApp (ABO daily) fixtures (exit 0)
python scripts/preflight.py examples/launch/ecommerce-plan.json --live
python scripts/preflight.py examples/launch/whatsapp-plan.json --live

# Verify the e-commerce ad's url_parameters matches utm.py --parameters-only (exit 0)
python scripts/utm.py https://example.com/products/caneca --parameters-only
```

### 3. Deterministic MCP readback adaptation and draft diff (`snapshot_adapter.py` + `draft_diff.py`)

```bash
# Convert raw Graph API / MCP readback to v1 snapshot and verify against plan & journal (exit 0), then clean up
python scripts/snapshot_adapter.py --input examples/launch/raw-mcp-readback.json --scope launch_review --output tmp-adapted-snapshot.json
python scripts/draft_diff.py examples/launch/ecommerce-plan.json tmp-adapted-snapshot.json examples/launch/ecommerce-draft-journal.json
python -c "import pathlib; pathlib.Path('tmp-adapted-snapshot.json').unlink(missing_ok=True)"

# Direct matching readback and previews (exit 0; matches: true, returns review_digest)
python scripts/draft_diff.py examples/launch/ecommerce-plan.json examples/launch/ecommerce-drafts.json examples/launch/ecommerce-draft-journal.json

# Budget drift detection (exit 1; matches: false, flags campaign.settings.budget.amount_minor)
python scripts/draft_diff.py examples/launch/ecommerce-plan.json examples/launch/ecommerce-budget-drift.json examples/launch/ecommerce-draft-journal.json
```

### 4. Scoped run journal inspection, timeout recovery, and live-edit rollback (`run_journal.py`)

```bash
# Read-only inspection of both fixture journals (exit 0)
python scripts/run_journal.py examples/launch/ecommerce-draft-journal.json show
python scripts/run_journal.py examples/launch/ecommerce-interrupted-journal.json show

# Reconcile an interrupted ad_set create on a temporary copy so tracked fixtures stay clean (exit 0; recovers id "120")
python -c "import shutil; shutil.copy('examples/launch/ecommerce-interrupted-journal.json', 'tmp-launch-journal.json')"
python scripts/run_journal.py tmp-launch-journal.json reconcile examples/launch/ecommerce-plan.json set examples/launch/ecommerce-reconciliation.json
python scripts/run_journal.py tmp-launch-journal.json show
python -c "import pathlib; [p.unlink(missing_ok=True) for p in (pathlib.Path('tmp-launch-journal.json'), pathlib.Path('tmp-launch-journal.json.lock'))]"

# Capture a pre-edit snapshot and generate a rollback payload on a temporary copy, then clean up (exit 0)
python -c "import shutil; shutil.copy('examples/launch/ecommerce-draft-journal.json', 'tmp-rollback-journal.json')"
python scripts/run_journal.py tmp-rollback-journal.json snapshot-before-edit examples/launch/ecommerce-plan.json 110 examples/launch/ecommerce-drafts.json --evidence-ref fixture/pre-edit
python scripts/run_journal.py tmp-rollback-journal.json plan-rollback examples/launch/ecommerce-plan.json 110 --evidence-ref fixture/revert
python -c "import pathlib; [p.unlink(missing_ok=True) for p in (pathlib.Path('tmp-rollback-journal.json'), pathlib.Path('tmp-rollback-journal.json.lock'))]"
```

### 5. Full offline workflow test suite

```bash
python -m unittest tests/test_workflow.py -v
```
