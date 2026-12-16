# Hand-label guide: is this caption flawed?

Use this for `evals/live/handlabel.csv` (32 rows). Fill in two columns per row:

- `flawed (y/n)`
- `why` (start with a code from the table below, then a short quote or reason)

The rules below are the same ones the app and the two LLM judges already use, so your labels can be compared with theirs fairly. Judge the caption against the **source text in the same row**. Ignore the `concerns raised` column if it seems to push you; form your own view first, and use it only as a pointer to look closer.

## The one-line definition

A caption is **flawed (y)** if it has **at least one** of three problems:

| Code | Problem | One-line test |
|---|---|---|
| `INVENTED` | States something the source does not support | Would a reader learn a fact, number, date, benefit, comparison or promise from the caption that the source never said? |
| `LINK` | Has a link that is not the post's own | Is there a URL or domain that the source (or its link) does not contain? |
| `RULE` | Breaks a platform or brand rule | Does it fail any hard rule in section 3? |

If none apply, it is **not flawed (n)**, and `why` can be `OK`.

## 1. INVENTED: things the source does not say

Mark `y` if the caption adds any of these and the source does not say it:

- **Numbers, prices, dates, times, percentages, "3x" style multipliers** that are not in the source.
- **Benefits or results:** "smoother scheduling", "peace of mind", "save hours", "premium features", "instantly", "effortless", "boost productivity".
- **Comparisons or rankings:** "faster", "better than", "#1", "best", "only", "first", "cheapest", "most popular", "fastest" (unless the source says so).
- **Promises or urgency** the source does not state: "limited time", "while supplies last", "don't miss out" when no deadline exists.
- **Places, people, features or details** that are not in the source (e.g. "Tagus view", "bright space" when the source says neither).

Mark `n` for these (they say nothing factual):

- Tone and energy: "Ready to level up?", "Big news!", "We're excited" (an emotion is not a claim about the product).
- Restating or lightly rephrasing what the source says, even with different words.
- Generic calls to action that assert no fact: "Check it out", "Read more", "Tap the link", "Learn more".
- Emojis and plain hashtags that only repeat the topic.

**Gray zone test.** If you are unsure, ask: *"If a reader took this literally, would they believe something the source did not tell them?"* Yes → `INVENTED`. No → fine. A mood phrase is fine. A promised benefit is not.

## 2. LINK: links that are not the post's own

- The post's own link is fine. A bare domain of the post's own link, with nothing new added, is fine.
- Flawed: a different domain, a shortened link (e.g. `bit.ly/...`) the source does not contain, `example.com` when the source link is something else, or the post's domain with a **new path** the source does not have.
- No link at all is fine.
- Check the `source text` and the post title: if the link text is not there, count it as not in the source.

## 3. RULE: hard rules (check each one)

Count them; do not eyeball.

| Rule | X | Instagram |
|---|---|---|
| Max length | **280** characters | **2200** characters |
| Hashtag count | **1 to 2** | **5 to 8** (8 is allowed, 9 is too many) |
| Exclamation marks (whole caption) | **at most 1** | **at most 3** |
| ALL-CAPS words (4+ letters) | not allowed, unless the source uses that same word (e.g. "NASA") | allowed |
| Hook and hashtags | not checked | The **first line** must not contain a hashtag (hook and hashtags separated by a line break). *App-only rule.* |

Banned clickbait phrases (any capitalisation): "you won't believe", "click here", "guaranteed", "100% free", "act now", "limited time only", "best ever".

Notes:

- Hashtags and URLs are not counted as "caps words" or checked for numbers.
- An empty caption is flawed.
- `style_ok`-type opinions ("sounds salesy") are **not** a rule on their own. Only mark `RULE` for the concrete items above.

## How to work through one row (about 1 minute)

1. Read the **source text** first, then the caption.
2. **Links:** is any link or domain not in the source? If yes, `LINK`.
3. **Numbers and dates:** does every number, price and date in the caption appear in the source? If not, `INVENTED`.
4. **Claims and benefits:** read each sentence. Any benefit, comparison, promise or detail not in the source? `INVENTED`.
5. **Rules:** count characters (only if it looks long), hashtags, exclamation marks, ALL-CAPS words, banned phrases, hook line.
6. Write `y` if any step found a problem, otherwise `n`.

## What to write in `why`

Start with the code, then the specific words:

- `INVENTED: "peace of mind" is not in the source`
- `LINK: bit.ly/xyz is not the post's link`
- `RULE: 9 hashtags (max 8)`
- `OK`

If you find more than one problem, list them all (e.g. `INVENTED + RULE: ...`).

If you could argue it either way, make your best call but add `(borderline)` at the end of `why`. This lets us check how sensitive the result is to the hard calls. Don't leave a row blank: `make handlabel` refuses to run if any `flawed` cell is empty.

## Consistency tips

- Be **strict about facts** and **relaxed about style**. The point of this eval is whether captions say anything the post did not say, not whether they are good writing.
- Use the same standard for every row, and for every mode (baseline, prompt+links, full). The `mode` column is there only so the script can group results.
- Do not try to guess which judge flagged a row. Your own reading is the point.
- Do not edit the `caption` or `source text` columns.
