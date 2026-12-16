# Social Campaign Publisher

Write one blog post. The system makes an image and a caption for each platform (Instagram and X), then publishes now or at a set time. Publishing survives crashes, retries and rate limits without ever posting twice, and a post counts as published only when the platform's signed callback confirms it.

Everything runs against a built-in **fake social platform**, so no real accounts are used.

**Stack:** Python 3.12, FastAPI, PostgreSQL 16 (data and job queue), React + TypeScript + Vite, Docker Compose, pytest, Playwright. Optional AI captions use Groq.

## Prerequisites
- Docker with Compose v2, `make`, `python3` and `curl` on the host.
- Free ports 8000 (API), 9000 (fake platform) and 5173 (dashboard).
- `make smoke` pulls a ~1.5 GB Playwright image the first time.

## Quickstart
```
make env      # create .env with fresh secrets (first time only)
make up       # build and start everything
make seed     # add a sample post
make test     # unit and acceptance tests
make lint     # ruff
make eval     # caption quality report, offline -> evals/REPORT.md
make smoke    # browser test of the dashboard demo flow
make down     # stop everything
```
Dashboard: http://localhost:5173 · API docs: http://localhost:8000/docs · Fake platform: http://localhost:9000/health

### Probes (need `make up`)
| Command | What it proves |
|---|---|
| `make probe` | every fake-platform switch works |
| `make probe5` | images are the right size and captions differ per platform |
| `make probe1` | publishing twice, or after a timeout, posts only once |
| `make probe2` | `Retry-After` is respected |
| `make probe6` | tokens are never stored or logged in plain text |
| `make probe3` | killing the worker mid-batch loses nothing and duplicates nothing |
| `make probe4` | forged or stale callbacks are rejected; a real one marks the post published |

## How it works
```mermaid
flowchart LR
  U[Browser] --> WEB[Dashboard :5173]
  WEB -- /api --> API[FastAPI :8000]
  WEB -- /fake --> FAKE
  API --> DB[(PostgreSQL)]
  WORKER[Worker] --> DB
  WORKER --> PUB[Instagram / X adapters]
  PUB --> FAKE[Fake platform :9000]
  FAKE -- signed callback --> API
  API -. optional .-> LLM[Groq]
```
1. `POST /posts`, then `POST /campaigns {post_id, platforms}` renders a 1080×1080 Instagram and a 1600×900 X image (under `/media`) and one caption per platform.
2. `POST /campaigns/{id}/publish` (or `/schedule` with `run_at`) saves a job in PostgreSQL and returns 202.
3. The worker claims due jobs (`FOR UPDATE SKIP LOCKED`), keeps a lease heartbeat, and sends each entry through the `SocialPublisher` adapter. A job from a crashed worker is picked up again when its lease expires.
4. The fake platform accepts the post and sends a signed callback to `POST /webhook/social-delivery`. Only a verified callback moves an entry to `published`.

Status flow: `draft → queued → publishing → published / failed`. `published` is final.

### Reliability and security
- **No duplicates:** each entry gets an idempotency key, saved before the first send and reused on every retry.
- **Retries:** 429 `Retry-After` is honoured; other transient errors use exponential backoff with full jitter (`PUBLISH_MAX_ATTEMPTS` 5, `BACKOFF_BASE_MS` 500, `BACKOFF_CAP_MS` 30000, `MAX_RETRY_AFTER_SECONDS` 60, `PUBLISH_TIMEOUT_SECONDS` 5).
- **One active job per campaign:** a second publish gets 409.
- **Webhook:** HMAC-SHA256 over `<timestamp>.<body>` with `WEBHOOK_SECRET`, constant-time compare, `WEBHOOK_TOLERANCE_SECONDS` (300) replay window, each event id applied once.
- **Tokens** are stored AES-GCM encrypted (`TOKEN_ENCRYPTION_KEY`); the API refuses to start without a valid key.

### Captions
`LLM_PROVIDER` is `none` (default, deterministic templates) or `groq` (needs `GROQ_API_KEY`; `GROQ_MODEL` default `openai/gpt-oss-120b`). A model caption is used only if it passes the quality checks; otherwise the template is used and the reason is logged.
- **Checks:** length, hashtag count, banned phrases, platform voice, **grounding** (numbers and claims like "fastest" must appear in the post) and **links** (any link must come from the post).
- **Claim check** (`LLM_CLAIM_CHECK`, default true): a second model call lists statements the post does not support; anything but an empty list falls back to the template. `GROQ_JUDGE_MODEL` picks its model.
- **Budget guard:** `LLM_BUDGET_MICRO_USD_PER_CAMPAIGN`; a call that would exceed it is not sent. Every call writes a row to `llm_calls` (tokens, integer micro-USD cost, latency).

### Fake platform
Control it with `POST :9000/_control` (`rate_limit`, `failure_rate`, `drop_response`, `latency_ms`, `forged_signature`, `webhook_url`); `POST :9000/_control/reset` clears everything. The dashboard's Demo controls use the same switches. With `DEV_ENDPOINTS=true` (the default in `.env.example`), `POST /_dev/advance-time` jumps the clock so scheduled jobs run at once. Never enable it in production.

## Evidence
- **Tests:** `make test` runs 501 tests.
- **Reliability under faults:** `make probe-reliability` publishes 500 posts through 3 workers while the fake platform returns 503s, rate limits and lost replies (22% to 30% of requests faulted). Across 5 runs (2,500 posts): every post delivered, 0 duplicates, 0 lost, 0 stuck. A lost reply is answered from the idempotency store, not posted again.
- **Offline caption eval:** `make eval` scores 31 posts and 65 recorded replies and writes `evals/REPORT.md`.
- **Live caption eval** (optional, needs `GROQ_API_KEY`): 62 captions per run, scored by an LLM judge with the same rubric for every row (which model produced these labels was not recorded; a second judge from another model family scored the same captions more strictly, see "Caption judge cross-check" in `EVIDENCE.md`):

| Setup | Flawed captions | Made-up links |
|---|---|---|
| Original prompt | 32 of 62 | 8 |
| New prompt + links check | 11 of 62 | 0 |
| + claim check | 2 of 62 (73% fall back to the template) | 0 |

```
docker compose run --rm --no-deps -v "$PWD:/src" -w /src api python -m evals.live_eval run --mode full
```
Modes: `baseline`, `prompt`, `prompt+links`, `full`. Results and judge labels are in `evals/live/`.

## How AI was used
Claude Code agents (a planner, backend, frontend and tester role) built the project stage by stage, and each stage was approved by the author before the next began. The tester found real bugs along the way, such as races between publishing workers and the webhook, and a checker that missed most invented claims in live model output. The author wrote the plan, reviewed every stage and decided the fixes.

## Limitations
- Only the fake platform is supported; there are no real Instagram or X connections, by design.
- Live caption results use 31 short made-up posts and LLM judges, not human labels. A second judge model (`make rejudge`) agreed on the ordering baseline > prompt+links > full but found more flawed captions (16% vs 3% for the full mode, mostly stricter calls on marketing wording and some 8-hashtag noise), so treat the exact percentages as approximate.
- The claim check is strict: it sends most captions to the plain template, and roughly doubles model calls and latency.
- The link check matches the post's text exactly and knows a fixed list of domain endings.
- The fake platform never resends a lost callback, so a lost callback leaves the post at `publishing`.
- A failure reported by the platform is final for that post; publishing again does not retry it.
- Under much heavier faults (`make probe-reliability-hard`: about 45% of requests faulted and one worker killed mid-run), nothing was duplicated or stuck and the killed worker's job was recovered, but 1 to 5 of 500 posts were wrongly marked `failed` although the platform had stored them: the last attempt's lost reply is retried once, and that single check can also be dropped.
- No user accounts or login; the dashboard does not show campaign cost yet.
