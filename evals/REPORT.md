# Caption quality eval

Fixtures: 31 posts, 62 recorded model replies.

## Pass rate by source

| Source | Pass |
|---|---|
| template | 62/62 (100.0%) |
| model | 52/62 (83.9%) |

## Pass rate by platform

| Source | Platform | Pass |
|---|---|---|
| template | x | 31/31 (100.0%) |
| template | instagram | 31/31 (100.0%) |
| model | x | 25/31 (80.6%) |
| model | instagram | 27/31 (87.1%) |

## Pass rate by check

| Source | Check | Pass |
|---|---|---|
| template | length | 62/62 (100.0%) |
| template | hashtags | 62/62 (100.0%) |
| template | banned_phrases | 62/62 (100.0%) |
| template | voice | 62/62 (100.0%) |
| template | grounding | 62/62 (100.0%) |
| model | length | 61/62 (98.4%) |
| model | hashtags | 61/62 (98.4%) |
| model | banned_phrases | 60/62 (96.8%) |
| model | voice | 59/62 (95.2%) |
| model | grounding | 59/62 (95.2%) |

## Failures

| Source | Post | Platform | Check | Detail |
|---|---|---|---|---|
| model | p01 | x | grounding | number '40%' not in source |
| model | p02 | instagram | grounding | number '$29' not in source |
| model | p03 | x | banned_phrases | 'click here' |
| model | p04 | x | length | 298 chars (max 280) |
| model | p05 | instagram | hashtags | 12 hashtags (want 5-8) |
| model | p06 | x | voice | ALL-CAPS word 'AMAZING' |
| model | p07 | x | grounding | claim 'fastest' not in source |
| model | p08 | instagram | voice | hook and hashtags are not separated by a line break |
| model | p09 | x | voice | 2 '!' (max 1) |
| model | p10 | instagram | banned_phrases | 'act now' |

## Detector accuracy

- Planted bad replies caught by exactly the labelled check: 10/10 (100.0%)
- Good replies with no false failure: 52/52 (100.0%)

| Post | Platform | Expected | Got | Result |
|---|---|---|---|---|
| p01 | x | grounding | grounding | caught |
| p02 | instagram | grounding | grounding | caught |
| p03 | x | banned_phrases | banned_phrases | caught |
| p04 | x | length | length | caught |
| p05 | instagram | hashtags | hashtags | caught |
| p06 | x | voice | voice | caught |
| p07 | x | grounding | grounding | caught |
| p08 | instagram | voice | voice | caught |
| p09 | x | voice | voice | caught |
| p10 | instagram | banned_phrases | banned_phrases | caught |

Planted per check: length 1, hashtags 1, banned_phrases 2, voice 3, grounding 3

**Result: PASS**
