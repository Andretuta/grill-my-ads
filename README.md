<p align="center">
  <img src="assets/icon.png" alt="grill-my-ads icon" width="160">
</p>

<h1 align="center">grill-my-ads</h1>

<p align="center">
  <b>A relentless media buyer in your terminal.</b><br>
  A Claude skill that grills you about your product (and, if you ask, reads your repo) and builds Meta ads (Facebook · Instagram · WhatsApp · Messenger) through the official Meta Ads MCP — as drafts, published only on your "ok".
</p>

<p align="center">
  <a href="README.pt-BR.md">🇧🇷 Leia em português</a>
  <br><br><a href="https://m8ven.ai/mcp/andretuta-grill-my-ads-1cefy2?s=readme"><img src="https://m8ven.ai/badge/mcp/andretuta-grill-my-ads-1cefy2?variant=verified&v=f45c281cd97490ed874dbea0b8e2ea3e" alt="M8ven Verified"></a>
</p>

---

## What it does

| Command | Result |
|---|---|
| `/grill-my-ads plan` | Guided interview, unit economics, destination comparison, creative concepts and a validated local plan. Works without a connector. |
| `/grill-my-ads` or `create` | Reviews the plan, creates paused objects, matches the drafts to the approval, and presents previews for a separate activation decision. |
| `/grill-my-ads --repo` | Adds explicit project discovery, with an optional product demo video from the codebase. |
| `/grill-my-ads doctor` | Checks the runtime, available connector features and visibility of native rules. |
| `/grill-my-ads audit` | Shows account evidence, coverage, a score when supportable, and prioritized fixes. On request, checks the account and its landing pages against [19 field heuristics](references/field-playbook.md). |
| `/grill-my-ads roi` | Reconciles Meta spend with checkout or CRM data and reports the quality of the match alongside metrics. |
| `/grill-my-ads report` or `test` | Compares equivalent periods, reviews creative and CRM stages, or plans a test with explicit evidence criteria. |

The interview starts with the advertiser's business result and how to measure it. Website, instant form and WhatsApp each have an evidence checklist. Market benchmarks provide context. The plan, draft snapshot and journal record which objects and budget were reviewed.

## Install and run

For Claude Code, clone into your skill folder.

```bash
git clone https://github.com/Andretuta/grill-my-ads ~/.claude/skills/grill-my-ads
```

For Claude.ai, upload a ZIP of the skill under Customize → Skills. For Codex, put the folder containing `SKILL.md` in a supported skill directory, such as `~/.agents/skills/grill-my-ads`, and invoke `$grill-my-ads`. Confirm the skill is discoverable in your client.

Scripts use Python 3.9+ and the standard library. Connect the [official Meta Ads MCP](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-get-started) to query or change an account. Optional media analysis uses `ffprobe`. Repo video generation uses [brag](https://github.com/latent-spaces/brag), Node and FFmpeg. See [plan and launch](references/plan-and-launch.md) for contracts, credentials handling and the activation flow.

## Scripts and examples

| Area | Included tools (24 CLI scripts) |
|---|---|
| Plan and launch | `doctor.py`, `plan_builder.py`, `preflight.py`, `snapshot_adapter.py`, `draft_diff.py`, `run_journal.py` |
| Business measurement and pacing | `meta_export_bridge.py`, `normalize_csv.py`, `roi.py`, `audit_score.py`, `budget.py`, `budget_pacing.py`, `unit_economics.py` |
| Creative and diagnostics | `creative_matrix.py`, `creative_qa.py`, `policy_lint.py`, `fatigue_radar.py`, `weekly_report.py`, `test_plan.py`, `test_eval.py` |
| Privacy and catalog | `audience_hash.py`, `catalog_qa.py` |
| Destination and tracking | `utm.py`, `landing_check.py` |

From the repository root:

```text
python scripts/doctor.py
python scripts/doctor.py --list-tools
python scripts/utm.py https://example.com/offer --parameters-only
python -m unittest discover -s tests -v
```

[Runnable examples](examples/) cover [plan and launch](examples/launch/README.md), [WhatsApp ROI](examples/roi/whatsapp/README.md), [CSV export presets](examples/roi/bridge/README.md), [creative diagnostics and experiments](examples/diagnostics/README.md), [LGPD zero-PII hashing](examples/privacy/README.md), [DPA catalog QA](examples/catalog/README.md), policy lint and audit. [Market studies and limitations](references/benchmarks.md) provide background for viability, measurement and creative work. Runtime credentials stay in the connector. Campaign data used by offline tools should be scoped to the approved account and stripped of personal data.

## End-to-end scenarios

Two concrete flows from interview and preflight to post-launch ROI reconciliation:

| Stage | E-commerce (website checkout) | WhatsApp (conversation → qualified lead → sale) |
|---|---|---|
| Interview & economics | Set contribution margin, payment mix (Pix/card), tax basis (`unit_economics.py`), target CPA, and conversion lag. | Confirm reply owner, response SLA (<24h), qualification criteria, follow-up template costs, and where closed sales are recorded. |
| Tracking & evidence | Build dynamic tracking (`utm.py --parameters-only`), test redirects (`landing_check.py`), and verify Pixel + CAPI `Purchase` deduplication, value/currency, and `payment_confirmed_trigger`. | Verify Page-linked WhatsApp number, click-to-chat routing, follow-up handling, CRM join key, and (for Cloud API) `ctwa_clid` webhook capture plus 24h–72h recovery templates. |
| Plan & preflight | Compile brief (`plan_builder.py`) and validate CBO lifetime budget (`hard_total: true`), granular `degrees_of_freedom_spec`, and `feed`/`reels` media fit with `preflight.py --live` ([ecommerce-plan.json](examples/launch/ecommerce-plan.json)). | Compile brief (`plan_builder.py`) and validate ABO daily budget (with +75% daily exposure check), granular `degrees_of_freedom_spec`, and `stories` `9:16` fit with `preflight.py --live` ([whatsapp-plan.json](examples/launch/whatsapp-plan.json)). |
| Drafts & activation | Create paused objects with `run_journal.py`, adapt raw readbacks (`snapshot_adapter.py`) and verify previews/settings (`draft_diff.py`, [examples/launch/](examples/launch/README.md)), then confirm `effective_status == "ACTIVE"` after explicit approval. | Same paused draft flow, deterministic readback adaptation, separate activation approval, and pre-edit rollback snapshots in `run_journal.py` ([plan and launch](references/plan-and-launch.md)). |
| Post-launch ROI & pacing | Normalize Meta + checkout CSVs (`meta_export_bridge.py` / `normalize_csv.py`), track pacing (`budget_pacing.py`), and compare Meta vs checkout CPA/ROAS (`roi.py`, [examples/roi/](examples/roi/), [CSV bridge](examples/roi/bridge/README.md)). | Normalize Meta + CRM stage CSVs (`meta_export_bridge.py` / `normalize_csv.py`) and run separate `roi.py` reports for cost per conversation, cost per qualified lead, and cost per sale ([examples/roi/whatsapp/](examples/roi/whatsapp/README.md)). |

## Scope

Independent project. Read current platform requirements, supported tools and account permissions when working with Meta. Local validators flag observable problems. The ad platform performs its own review. The offline tests use fictional data and simulated account snapshots.

## Credits

Built on ideas from [Digitizers/meta-ads-mcp](https://github.com/Digitizers/meta-ads-mcp) (MIT-0), [claude-ads](https://github.com/Hainrixz/claude-ads) (MIT), [latent-spaces/brag](https://github.com/latent-spaces/brag) (MIT), Matt Pocock's [grilling](https://github.com/mattpocock/skills) technique, the ["Como vencer no Meta Ads"](https://x.com/Lonamkt_/status/2130069777452290297) checklist by @Lonamkt_ (restated with credit in the [field playbook](references/field-playbook.md)) and others. See [LICENSES.md](LICENSES.md).

## License

[MIT](LICENSE)
