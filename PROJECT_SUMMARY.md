# Multi-Platform Social Campaign Publisher — Project Summary

## 1. Overview

**In one sentence:** you write one blog post, and the system turns it into ready-to-publish posts for Instagram and X: the right image size for each platform, a caption written for each platform, and a publish (now or at a set time) that survives crashes, retries and fake callbacks without posting anything twice.

**The problem it solves.** Posting the same content to several social networks is harder than it looks:
- Each platform wants different image sizes and caption styles.
- Platforms limit how fast you can post (rate limits) and sometimes fail or time out.
- A retry after a timeout can post the same thing twice.
- A scheduled post must still go out if the server restarts.
- You should only call something "published" when the platform itself confirms it.
- AI-written captions can invent facts ("40% faster!") that are not in your post.

This project handles all of those, and proves it with automated tests.

**Real accounts are never used.** The project includes its own **fake social platform**: a small server that behaves like Instagram/X (login tokens, posting, rate limits, failures, signed delivery callbacks). Everything is tested against it, safely and repeatably.

**Built with:** Python 3.12 + FastAPI (backend), PostgreSQL 16 (database and job queue), React + TypeScript + Vite (dashboard), Docker Compose (runs everything), pytest + Playwright (tests).

---

## 2. Features

### Content creation
| Feature | What it means |
|---|---|
| **Posts** | Save a blog post (title, body, optional link and image). |
| **Campaigns** | One post × chosen platforms (Instagram, X), with an optional brand name. |
| **Platform images** | Instagram gets 1080×1080 and X gets 1600×900. The image is centre-cropped, or a title card is made when there is no image. Text and the brand strip stay inside a 10% safe margin. |
| **Platform captions** | One shared brand voice plus per-platform rules: X ≤ 280 characters with 1–2 hashtags, punchy; Instagram ≤ 2200 characters with 5–8 hashtags, friendly. Captions differ per platform. |
| **AI captions (optional)** | Groq can write captions. If it is off, fails or writes a bad caption, a safe template caption is used instead. |

### Reliable publishing
| Feature | What it means |
|---|---|
| **No duplicate posts** | Every post gets a unique *idempotency key*, saved **before** the first send. A retry reuses the key, so the platform recognises it and does not post again. |
| **Rate-limit aware** | When the platform says "slow down" (HTTP 429 + `Retry-After`), the system waits exactly as told. |
| **Smart retries** | Temporary errors are retried with growing, randomised waits (exponential backoff with jitter), up to 5 attempts per post. |
| **Encrypted tokens** | Platform login tokens are stored encrypted (AES-GCM) and never written to logs. |
| **Background worker** | Publishing runs in a separate worker, not inside the web request, so "Publish" returns at once. |
| **Scheduling** | "Publish at 9:00" is stored in the database, so it survives restarts. |
| **Crash recovery** | If the worker dies mid-job, its job is picked up again after a short lease expires, with **zero** duplicate posts. |
| **One job per campaign** | The database refuses a second active publish job for the same campaign (409). |

### Trustworthy status
| Feature | What it means |
|---|---|
| **Signed webhook** | The platform confirms delivery with a callback signed with a shared secret (HMAC-SHA256, constant-time check, 5-minute freshness window). Forged, changed or old callbacks are rejected (400). |
| **Processed once** | The same callback sent twice is applied only once. |
| **Clear status flow** | `draft → queued → publishing → published / failed`. **Only a verified callback** can mark a post `published`, and nothing can undo `published`. |

### AI quality layer
| Feature | What it means |
|---|---|
| **Quality checks** | Every caption is checked for: length, hashtag count, banned clickbait phrases, platform voice (no shouting on X, hashtags not on Instagram's first line), and **grounding**. |
| **Fact grounding** | Every number, price, percentage, year or claim like "#1" or "fastest" in a caption must appear in the original post. An invented "40% faster" is caught. |
| **Auto-fallback** | An AI caption that fails any check is replaced by the safe template caption, and the reason is logged. |
| **Budget guard** | Each campaign has an AI spending limit. A call that would go over is not sent. |
| **Cost tracking** | Every AI call is logged (tokens, cost, latency), and each campaign shows its total cost. |
| **Evaluation report** | `make eval` scores captions on 31 sample posts and 62 recorded AI replies (10 deliberately bad), and writes `evals/REPORT.md`. |

### Dashboard (http://localhost:5173)
- **Posts** list, **New campaign** form, **Campaign detail** (image + caption preview per platform, live status badges, Schedule and Publish now), and **Post history**.
- **Demo controls** (dev only): turn on rate limiting, send forged callbacks, reset the fake platform, and jump time forward (+60 s / +5 min) to trigger scheduled jobs.
- Clear loading, empty and error states, keyboard accessible, and live updates without reloading.

---

## 3. Overall workflow

What happens from writing a post to it being live:

```
 1. Write        You create a post (title + body).
        │
 2. Prepare      You create a campaign for Instagram and/or X.
        │        → images are resized per platform
        │        → captions are written (template or AI) and quality-checked
        │        → each platform gets an "entry" with status  draft
        │
 3. Queue        You press Publish now, or Schedule for a time.
        │        → a job is saved in the database           status  queued
        │
 4. Pick up      The worker finds the due job and takes a lease on it.
        │        (If the worker crashes, the lease expires and the job is picked up again.)
        │
 5. Send         For each platform entry:
        │        → save the idempotency key first
        │        → send to the platform                     status  publishing
        │        → 429? wait Retry-After. Error/timeout? back off and retry (max 5).
        │        → the platform accepts and returns its post id
        │
 6. Confirm      The platform sends a signed delivery callback.
        │        → signature, time window and duplicates are checked
        │        → verified "delivered"                     status  published
        │        → forged/old/changed → rejected, status unchanged
        │
 7. Watch        The dashboard polls and shows each step live; History shows every campaign.
```

---

## 4. Architecture

### The parts
```mermaid
flowchart LR
  U[You, in the browser] --> WEB[Dashboard<br/>React · nginx :5173]
  WEB -- /api --> API[API<br/>FastAPI :8000]
  WEB -- /fake demo controls --> FAKE
  API --> SVC[Services<br/>campaigns · jobs · publishing · webhooks]
  SVC --> CONTENT[Content<br/>images · captions · quality checks · AI]
  CONTENT -. optional .-> LLM[Groq]
  SVC --> REPO[Repositories<br/>SQL]
  REPO --> DB[(PostgreSQL<br/>data + job queue)]
  WORKER[Worker] --> DB
  WORKER --> PUB[SocialPublisher<br/>Instagram / X adapters]
  PUB --> FAKE[Fake platform<br/>:9000]
  FAKE -- signed callback --> API
```

| Component | Role |
|---|---|
| **Dashboard (`web/`)** | The UI. nginx serves it and forwards `/api` to the API and `/fake` to the fake platform, so the browser talks to one address. |
| **API (`app/api`)** | HTTP endpoints. Validates input (bad input → 4xx, never 500) and calls services. |
| **Services (`app/services`)** | Business logic: create campaigns, enqueue jobs, publish with retries, verify webhooks. |
| **Content (`app/content`)** | Image pipeline, caption composer, quality checks, AI wrapper with cost log and budget guard. |
| **Repositories (`app/repos`)** | All SQL. Status changes are *conditional* updates, so concurrent writers cannot overwrite each other. |
| **Publishers (`app/publishers`)** | One `SocialPublisher` interface with Instagram and X adapters. The app depends only on the interface. |
| **Worker (`app/worker`)** | Claims due jobs (`FOR UPDATE SKIP LOCKED`), keeps a heartbeat lease, and records results. |
| **PostgreSQL** | Stores everything, and doubles as the durable job queue. |
| **Fake platform (`fake_platform/`)** | The Instagram/X simulator with switches for rate limits, failures, dropped responses, latency and forged signatures. |

### Data (8 tables)
`posts` · `campaigns` · `social_post_entries` (one per campaign × platform: caption, image, status, attempts, idempotency key, platform post id) · `jobs` (queue: run time, status, attempts, lease) · `webhook_events` (verified callbacks, unique by event id) · `platform_tokens` (encrypted) · `llm_calls` (AI cost log) · plus Alembic's version table.

### API endpoints
| Method + path | Purpose |
|---|---|
| `GET /health` | Health check |
| `POST /posts` · `GET /posts` | Create / list posts |
| `POST /campaigns` · `GET /campaigns?post_id=` · `GET /campaigns/{id}` | Create / list / view campaigns (with entries, jobs, cost) |
| `POST /campaigns/{id}/publish` | Queue a publish now (202) |
| `POST /campaigns/{id}/schedule` | Queue a publish at `run_at` (202) |
| `GET /jobs/{id}` | Job status |
| `POST /webhook/social-delivery` | Signed delivery callback from the platform |
| `POST /_dev/advance-time` | Demo-only clock jump (only when `DEV_ENDPOINTS=true`) |

### Key design decisions
- **Postgres as the queue** (no Redis/RabbitMQ): one less service, and jobs are as durable as the data.
- **The idempotency key is saved before the network call**: a timeout after the platform accepted can be retried safely.
- **Retries live in one place** (the publishing service), not in each adapter.
- **Only a verified webhook marks `published`**: a 201 response alone is not trusted.
- **Database locks for races**: an advisory lock per post id stops the "callback arrives before the worker saves the id" race.
- **Polling, not WebSockets**, for the dashboard: simpler, and enough for a demo.

---

## 5. Stages of the plan

The project was built in 9 stages. Each stage was planned, built by AI agents (backend and frontend), checked by a tester agent, fixed if needed, and approved by you before the next one started.

### Stage 0 — Foundation & design doc
- **Purpose:** a repository a stranger can start with one command.
- **What it did:**
  - Folder layout and a Docker Compose stack (database, API, worker, fake platform, web).
  - `/health` endpoints, settings, the migration tool, Makefile, `.env.example`, license.
  - A one-page design document.

### Stage 1 — Fake platform server
- **Purpose:** a safe, controllable stand-in for Instagram/X, so nothing touches real accounts.
- **What it did:**
  - Token login and posting that honours the `Idempotency-Key` (same key → same post, no copy).
  - Control switches: rate limiting (429 + `Retry-After`), random failures (503), "accept then drop the response" (to simulate timeouts), and forged signatures.
  - Signed delivery callbacks, and a `/_posts` list to inspect what was posted.

### Stage 2 — Data model + content generation
- **Purpose:** one post in → real images and distinct captions saved.
- **What it did:**
  - The database tables and `POST /posts` / `POST /campaigns`.
  - Platform-sized images (1080×1080 and 1600×900) and per-platform captions from one shared set of rules.
  - An AI wrapper with template fallback and a cost log.
  - Bad input gets clear 4xx errors, and campaign creation is all-or-nothing.

### Stage 3 — Adapters, idempotent publish, rate limits, encrypted tokens
- **Purpose:** publish safely: no duplicates, respect rate limits, keep tokens secret.
- **What it did:**
  - The `SocialPublisher` interface with Instagram and X adapters.
  - The publishing service: key saved first, `Retry-After` honoured, backoff with jitter, max 5 attempts.
  - Encrypted tokens.
  - Concurrency-safe status updates, so an accepted post is never marked failed.
- **Took 3 loops:** the tester found crashes on corrupt data and a race between parallel publishes.

### Stage 4 — Durable scheduler + worker
- **Purpose:** "publish at 9:00" survives crashes.
- **What it did:**
  - The background worker with job claiming (`SKIP LOCKED`), leases with a heartbeat, and reclaiming of jobs from crashed workers.
  - `/schedule` and `/jobs`. Publish now returns at once (202).
  - A test clock (`advance-time`).
  - Probe 3 kills the worker mid-batch and proves zero duplicates.

### Stage 5 — Signed webhook + status tracking
- **Purpose:** a post's status can be trusted.
- **What it did:**
  - The webhook endpoint with signature, timestamp and duplicate checks.
  - The status flow `draft → queued → publishing → published / failed`, where `published` is final.
  - A real webhook secret generated by `make env`.
- **Took 2 loops:** a race where the callback beat the worker could leave a post stuck in `publishing`. Fixed with a database lock.

### Stage 6 — Campaign dashboard
- **Purpose:** the whole demo runs from a browser.
- **What it did:**
  - The React dashboard (posts, new campaign, campaign detail with live status, history, demo controls).
  - List endpoints for the UI, served through nginx.
  - A Playwright test that clicks through the full demo.
- **Took 2 loops:** the UI kept retrying "not found" pages forever and showed an unclear error when the API was down. Fixed at your request.

### Stage 7 — AI quality layer
- **Purpose:** make the AI captions measurable and safe.
- **What it did:**
  - Quality checks (length, hashtags, banned phrases, voice, fact grounding).
  - Automatic fallback for bad AI captions.
  - The budget guard and cost per campaign.
  - The evaluation set with `make eval` → `evals/REPORT.md`.
- **Took 2 loops:** titles with real acronyms like "NASA" were wrongly flagged as shouting. Fixed so words from your own post are allowed.

### Stage 8 — Ship
- **Purpose:** make sure a grader can clone, run and test it, then submit.
- **What it did so far:** a fresh clone from GitHub passed everything (455 tests, lint, eval, the browser test and all 7 probes).
- **Remaining:** README and `capstone.yaml` updates (architecture diagram, full run steps, limitations), then the final push.

---

## 6. How to run and test it

```bash
make env      # create .env with fresh secrets (first time only)
make up       # build and start everything
make seed     # add a sample post
```
Open the dashboard at http://localhost:5173 and the API docs at http://localhost:8000/docs.

| Command | What it proves |
|---|---|
| `make test` | 455 unit tests |
| `make lint` | code style and formatting |
| `make eval` | caption quality report → `evals/REPORT.md` |
| `make smoke` | browser test of the whole demo flow |
| `make probe` | every fake-platform switch works |
| `make probe5` | images and captions are generated correctly |
| `make probe1` | publishing twice, or after a timeout, posts only once |
| `make probe2` | rate limits are respected |
| `make probe6` | tokens are never stored or logged in plain text |
| `make probe3` | the worker can crash mid-batch with zero duplicates |
| `make probe4` | forged callbacks are rejected and real ones mark the post published |
| `make down` | stop everything |

---

## 7. Known limitations
- Only the fake platform is supported; there are no real Instagram/X connections (by design).
- Groq is tested with mocked and recorded replies only and has never been called live.
- Fact grounding catches numbers and a fixed list of claims (e.g. "fastest", "#1"), not every possible false statement.
- The budget guard needs AI prices set in `.env` (they default to 0).
- The fake platform never resends a lost callback, so a lost callback leaves the post at `publishing`.
- A platform-reported failure is final for that post (publishing again does not retry it).
- A job that crashes the worker every time is retried without limit.
- There is no login or user accounts, and the dashboard does not show campaign cost yet.
