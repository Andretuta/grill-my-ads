# Examples

| Path | Shows |
|---|---|
| [session-create.md](session-create.md) | Full `/grill-my-ads` run: `doctor` capability/rules check → interview rounds (❓/➡️) → volume-scenario push-back → viability table with sourced benchmark context → `plan_builder.py` + `preflight.py` → `run_journal.py` paused drafts → `snapshot_adapter.py` + `draft_diff.py` & previews → separate activation gate |
| [session-repo-mode.md](session-repo-mode.md) | Opt-in `--repo` mode: inferences table, video generation with brag, proportional 4:5 crop + `creative_qa.py`, explicit path agreement |
| [launch/](launch/) | Capabilities, briefs (`ecommerce-brief.json`, `whatsapp-brief.json`), plans, raw MCP readback (`raw-mcp-readback.json`), draft snapshots, drift, reconciliation and run-journal fixtures for `doctor.py`, `plan_builder.py`, `preflight.py`, `snapshot_adapter.py`, `draft_diff.py` and `run_journal.py` ([launch/README.md](launch/README.md)) |
| [roi/](roi/) | [meta.csv](roi/meta.csv) + [biz.csv](roi/biz.csv) → [expected-output.md](roi/expected-output.md) from `roi.py report`, plus [unit-economics.json](roi/unit-economics.json), [unit-economics-br.json](roi/unit-economics-br.json) (Brazil Pix/card mix + 2026 *por dentro* billing tax) and [pacing.json](roi/pacing.json) for `budget_pacing.py` |
| [roi/whatsapp/](roi/whatsapp/) | Brazilian semicolon UTF-8 BOM CSVs + mappings for `normalize_csv.py` → `roi.py` with separate denominators for conversations, qualified leads and closed sales ([roi/whatsapp/README.md](roi/whatsapp/README.md)) |
| [roi/bridge/](roi/bridge/) | 6 real-shape sanitized exports (Meta PT-BR, Meta EN, Hotmart, Kiwify, Shopify, Kommo) normalized in 1 command via `meta_export_bridge.py` ([roi/bridge/README.md](roi/bridge/README.md)) |
| [audit/](audit/) | [checks.json](audit/checks.json) → [expected-output.md](audit/expected-output.md) from `audit_score.py` |
| [diagnostics/](diagnostics/) | Creative QA (video + static PNG + safe zones), Andromeda concept matrix, per-ad fatigue radar, weekly report, experiment MDE plan and SRM/CI evaluator fixtures ([diagnostics/README.md](diagnostics/README.md)) |
| [privacy/](privacy/) | LGPD Zero-PII local customer hashing, BR E.164 normalization, pre-hash opt-out suppression and ANPD governance checks via `audience_hash.py` ([privacy/README.md](privacy/README.md)) |
| [catalog/](catalog/) | DPA CSV/XML product feed validation and Pixel/CAPI `content_ids` Catalog Match Rate auditing via `catalog_qa.py` ([catalog/README.md](catalog/README.md)) |
| [copy.txt](copy.txt) | 3 sample ads → [policy-lint-output.txt](policy-lint-output.txt) from `policy_lint.py --file` (exits `1` when HIGH findings are present) |

All brands, IDs and numbers are fictional.

Regenerate / verify from the skill root:
```bash
python scripts/roi.py report --meta examples/roi/meta.csv --biz examples/roi/biz.csv --margin 0.49 --tax 0.1215 --tax-base total --billing media_exclusive --lag-days 7 --min-days 7 --min-results 5 --min-coverage 0.9 --min-zero-spend 150
python scripts/unit_economics.py examples/roi/unit-economics.json
python scripts/unit_economics.py examples/roi/unit-economics-br.json --format md
python scripts/budget_pacing.py --input examples/roi/pacing.json --format md
python scripts/audit_score.py examples/audit/checks.json
python scripts/policy_lint.py --file examples/copy.txt
```
