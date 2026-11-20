# Campaign brief — <Brand> | <Objective> | <Audience> | YYYY-MM

Created: YYYY-MM-DD · Status: DRAFT / PUBLISHED (date, approved by "<user's words>")
Context file: <agreed context path or none>

## Decision summary
| Item | Decision | Why |
|---|---|---|
| Objective / optimization / destination | | |
| Budget & billing taxes | daily/lifetime · CBO/ABO · currency · media amount · +75%/7× peak exposure · total authorized · invoice tax basis (e.g. BR 12.15% `--tax-base total`) | |
| Dates, timezone & attribution | start/end (or evergreen daily) · account timezone · attribution window (2026 spec) · conversion lag | |
| Audience & exclusions | geo · age · Advantage+ on/off · existing-customer exclusions · offline list hash ref (`audience_hash.py`) | |
| Placements | Advantage+ / manual (why) | |
| Special ad category & local compliance | none / category · local licenses/disclaimers (e.g. ANVISA/CFM/SPA-MF/CVM) | |
| Advantage+ creative enhancements | `opt_out_all` / `selective` / `allow_defaults` — exact granular `degrees_of_freedom_spec.creative_features_spec` keys (never legacy `standard_enhancements`) | |
| AI disclosure | `<schema-verified disclosure choice or n/a>` | |
| Business outcome & tracking trigger | event & source · join key (`meta_ad_id` / `ctwa_clid`) · `payment_confirmed_trigger` (never "Pix Gerado") or WhatsApp `ctwa_clid` 1st-webhook CAPI · evidence date | |

## Objects (IDs)
| Level | Name | ID | Status / `effective_status` |
|---|---|---|---|
| Campaign | | | |
| Ad set | | | |
| Ad | | | |

## Creatives
| Ad name | Awareness / motivator | Format / Partnership | Hook | Media id/hash | Safe zone QA | Preview URL | Lint |
|---|---|---|---|---|---|---|---|

## Destination
URL with UTMs (or WhatsApp/Form asset ID + SLA): 

## Review and actions
| Signal | Threshold | Action |
|---|---|---|
| Evidence insufficient | approved window, lag maturity (`end + lag + 1`), or result floor pending | wait or fix data |
| Under or above target | agreed billed CPA/ROAS, bidirectional join coverage (`--min-coverage`), and sample conditions | proposed action for review (`snapshot-before-edit` first) |
| Creative / funnel diagnosis | per-ad baseline comparison (`fatigue_radar.py`) or native `Creative Limited` / `Creative Fatigue` | isolate CPM vs creative vs landing/checkout and test one hypothesis |

## Decision log
| Date | Change | Reason | Approved by |
|---|---|---|---|
