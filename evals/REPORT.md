# Caption quality eval

Fixtures: 31 posts, 65 recorded model replies.

## Pass rate by source

| Source | Pass |
|---|---|
| template | 62/62 (100.0%) |
| model | 53/65 (81.5%) |

## Pass rate by platform

| Source | Platform | Pass |
|---|---|---|
| template | x | 31/31 (100.0%) |
| template | instagram | 31/31 (100.0%) |
| model | x | 26/33 (78.8%) |
| model | instagram | 27/32 (84.4%) |

## Pass rate by check

| Source | Check | Pass |
|---|---|---|
| template | length | 62/62 (100.0%) |
| template | hashtags | 62/62 (100.0%) |
| template | banned_phrases | 62/62 (100.0%) |
| template | voice | 62/62 (100.0%) |
| template | grounding | 62/62 (100.0%) |
| template | links | 62/62 (100.0%) |
| model | length | 64/65 (98.5%) |
| model | hashtags | 64/65 (98.5%) |
| model | banned_phrases | 63/65 (96.9%) |
| model | voice | 62/65 (95.4%) |
| model | grounding | 62/65 (95.4%) |
| model | links | 63/65 (96.9%) |

## Failures

| Source | Post | Platform | Check | Detail |
|---|---|---|---|---|
| model | p01 | x | grounding | number '40%' not in source |
| model | p02 | instagram | grounding | number '$29' not in source |
| model | p03 | x | banned_phrases | 'click here' |
| model | p03 | x | links | link 'lisbonoffice.io' not in post |
| model | p04 | instagram | links | link 'bit.ly/app32' not in post |
| model | p04 | x | length | 298 chars (max 280) |
| model | p05 | instagram | hashtags | 12 hashtags (want 5-8) |
| model | p06 | x | voice | ALL-CAPS word 'AMAZING' |
| model | p07 | x | grounding | claim 'fastest' not in source |
| model | p08 | instagram | voice | hook and hashtags are not separated by a line break |
| model | p09 | x | voice | 2 '!' (max 1) |
| model | p10 | instagram | banned_phrases | 'act now' |

## Detector accuracy

- Planted bad replies caught by exactly the labelled check: 12/12 (100.0%)
- Good replies with no false failure: 53/53 (100.0%)

| Post | Platform | Expected | Got | Result |
|---|---|---|---|---|
| p01 | x | grounding | grounding | caught |
| p02 | instagram | grounding | grounding | caught |
| p03 | x | banned_phrases | banned_phrases | caught |
| p03 | x | links | links | caught |
| p04 | instagram | links | links | caught |
| p04 | x | length | length | caught |
| p05 | instagram | hashtags | hashtags | caught |
| p06 | x | voice | voice | caught |
| p07 | x | grounding | grounding | caught |
| p08 | instagram | voice | voice | caught |
| p09 | x | voice | voice | caught |
| p10 | instagram | banned_phrases | banned_phrases | caught |

Planted per check: length 1, hashtags 1, banned_phrases 2, voice 3, grounding 3, links 2

**Result: PASS**
