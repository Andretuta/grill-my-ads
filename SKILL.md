---
name: grill-my-ads
description: Interview advertisers, plan and review Meta Ads for Facebook, Instagram, WhatsApp and Messenger, prepare paused drafts through the official Meta Ads MCP, audit delivery, and reconcile ad spend with checkout or CRM results. Use for Meta campaign planning, paid social creative testing, audit, ROI, tráfego pago, anúncios Instagram/Facebook, campanha WhatsApp, Gerenciador de Anúncios, criativos, auditoria, ROAS/CPA, or pixel/CAPI. Meta Ads only — do not use for Google Ads, TikTok Ads, LinkedIn Ads, or organic social calendars. Repository analysis is opt-in with --repo.
---

# grill-my-ads

Interview before committing budget. Reply in the user's language and write copy in the audience's language. Look up facts when available. Ask the user to decide the offer, business result, audience constraints, currency, budget, and authorization to launch. Treat defaults and external benchmarks as hypotheses.

`<skill-dir>` is the directory of this file. Run scripts via `python <skill-dir>/scripts/<script>.py --help` (or `doctor.py --list-tools`).

## Modes and scripts

| Mode | Flow | Scripts (`scripts/`) |
|---|---|---|
| `plan` / brief | Adaptive interview, viability options, validated local plan & brief. MCP optional. | `budget.py`, `budget_pacing.py`, `unit_economics.py`, `utm.py`, `landing_check.py`, `policy_lint.py`, `creative_matrix.py`, `creative_qa.py`, `plan_builder.py`, `preflight.py` |
| Default / `create` | Same plan, then paused drafts after plan approval, preview diff, and separate activation approval. | `doctor.py`, `plan_builder.py`, `preflight.py`, `snapshot_adapter.py`, `run_journal.py`, `draft_diff.py` |
| `--repo` | Opt-in [product discovery](references/read-repo.md) when explicitly requested. Start from public copy and product flow. | `creative_qa.py`, `policy_lint.py` |
| `doctor` | Inspect local environment, MCP tools, account access and native rules. See [plan and launch](references/plan-and-launch.md). | `doctor.py` |
| `audit` | Read-only account or export audit, signal/EMQ & DPA catalog checks. See [audit](references/audit.md). To answer "which good practices does this account apply?" or to review landing pages, add the unscored 19-heuristic [field playbook](references/field-playbook.md) pass. | `audit_score.py`, `catalog_qa.py`, `policy_lint.py`, `landing_check.py` |
| `roi` | Reconcile Meta spend with checkout/CRM outcomes, payment mix, and pacing. See [ROI](references/roi.md). | `meta_export_bridge.py`, `normalize_csv.py`, `roi.py`, `unit_economics.py`, `budget_pacing.py` |
| `report` / `test` | Compare equivalent windows, diagnose fatigue/funnel leaks, plan & evaluate tests. See [creative testing](references/creative-testing.md). | `weekly_report.py`, `fatigue_radar.py`, `creative_matrix.py`, `creative_qa.py`, `test_plan.py`, `test_eval.py` |
| Privacy / lists | Offline LGPD/GDPR SHA-256 hashing & opt-out suppression before custom-audience upload. | `audience_hash.py` |

Use `--budget` as a proposed amount and confirm missing currency, time basis, billing taxes, and ceiling. `--video` requests a video creative when suitable media or authorized repo workflow exists; otherwise offer a script and brief.

## Interview and plan

1. Read [interview](references/interview.md) and select the matching adaptive track (Local/WhatsApp, E-commerce/Site, or Scale/Catalog/CRM). Use the native question UI when available, lead with a concrete recommendation, and reuse verified facts.
2. Confirm what counts as a final business result, where it is recorded, conversion lag, join key, and payment/checkout economics. Use [tracking](references/tracking.md), [unit economics and ROI](references/roi.md), and [Brazil playbook](references/regional-brazil.md) whenever operating in Brazil or billing in BRL.
3. Research objective, destination, and optimization event via [viability](references/objectives-destinations.md), [structure and scaling](references/structure-and-scaling.md), and [benchmarks](references/benchmarks.md). Compare 2–3 viable options with blockers and ask the user to choose.
4. Build genuinely distinct concepts using [offer and awareness](references/offer-and-awareness.md) and [creative guidance](references/copy-and-creative.md) (check `creative_matrix.py` and `creative_qa.py`). Use [video](references/video-brag.md) only for opt-in repo generation. Before launch, read the plan against the [field playbook](references/field-playbook.md) as a checklist of hypotheses. Verify claims, Advantage+ Creative opt-outs, rights, and AI disclosure via [policy and compliance](references/policy-and-compliance.md).
5. Build a versioned plan from [plan template](assets/plan.template.json) (via `plan_builder.py`) plus a human-readable [campaign brief](assets/brief.template.md) and run `preflight.py`. Save outputs only to a user-provided or explicitly agreed path. Read project files only with `--repo` or explicit permission.

## Build, verify and activate

Read [plan and launch](references/plan-and-launch.md), [guardrails](references/guardrails.md), and [MCP catalog](references/mcp-catalog.md) before the first connected call. Discover live tool schemas in the client and treat the loaded schema as authoritative. If MCP or write access is unavailable, deliver the validated local plan and list manual steps.

1. Confirm the reviewed plan and run `preflight.py --live` before creating anything. Create paused/draft objects only in schema order, journaling every intent and confirmed ID via `run_journal.py`. On timeout or ambiguity, reconcile existing account objects before retrying.
2. Convert raw MCP readback deterministically with `snapshot_adapter.py`, show clickable `preview_url`s across applicable placements, and run `draft_diff.py` to resolve material drift or missing evidence.
3. Present exact activation scope, account, IDs, and budget exposure (including Meta's +75% daily flexibility). Wait for explicit activation authorization, record approval, re-read snapshot, and run `--verify-approval` immediately before `ads_activate_entity`.
4. Read back literal `effective_status` after activation (`draft_diff.py --verify-active` / `confirm-active`). `PUBLISHING`, `PENDING_REVIEW`, and `IN_PROCESS` are pending; `DISAPPROVED`, `WITH_ISSUES`, `ERROR`, or `PAUSED` block confirmation. Snapshot active entities (`snapshot-before-edit`) before any later live edit so `plan-rollback` is ready.

## Reporting

- Keep Meta-attributed results, business checkout/CRM outcomes, and measured incremental lift in separate columns. Report confirmed zeroes, missing data, bidirectional join coverage, lag maturity, and 2026 attribution window breaks explicitly.
- Tools propose actions; the user decides every live change. Protect credentials, tokens, PII (hash offline with `audience_hash.py`), and private project details in all exports, URLs, copy, and logs.
- Cite [sources](references/sources.md) and verify mutable platform rules, permissions, ad specs, billing taxes, and policies in the live account.
