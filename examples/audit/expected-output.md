# Meta Ads health — 59.6/100 provisional

Source: Exportação fictícia da Loja GraoCerto
Period: 2026-10-11 through 2026-11-07

Evidence: 14 valid, 1 unknown, 1 not applicable. Check coverage 93.3%. Category weight with evidence 100.0%.

| Category | Weight | Score | Valid | Unknown | Not applicable |
|---|---|---|---|---|---|
| pixel | 30% | 41.7 | 4 | 0 | 1 |
| creative | 30% | 89.3 | 4 | 0 | 0 |
| structure | 20% | 68.0 | 4 | 0 | 0 |
| audience | 20% | 33.3 | 2 | 1 | 0 |

## Issues (most severe first)
| ID | Severity | Result | Check | Evidence or reason |
|---|---|---|---|---|
| M02 | critical | fail | CAPI not active | — |
| M04 | critical | warning | EMQ Purchase 6.1 | — |
| M13 | critical | warning | Ad set Learning Limited | — |
| M05 | high | fail | Domain not verified | — |
| M23 | high | fail | Subscribers not excluded | — |
| M26 | high | warning | 3 creatives in ad set | — |
| M17 | high | warning | Budget falls below the selected event-volume scenario | Fictional target CPA and approved weekly budget |

## Missing evidence
| ID | Severity | Result | Check | Evidence or reason |
|---|---|---|---|---|
| M24 | high | unknown | First-party audience freshness | The export omits the last refresh date |

## Checks that do not apply
| ID | Severity | Result | Check | Evidence or reason |
|---|---|---|---|---|
| M03 | critical | not_applicable | Pixel/CAPI deduplication | CAPI is inactive in this fixture |

## Quick wins (Critical/High, up to 15 min)
- M02 CAPI not active (~15 min)
- M05 Domain not verified (~5 min)
- M23 Subscribers not excluded (~10 min)
