HARD_FAIL ?= 0.30
HARD_RL ?= 0.30
HARD_DROP ?= 0.30
.PHONY: env up down test lint seed probe probe5 probe1 probe2 probe6 probe3 probe4 probe-reliability probe-reliability-hard probe-webhook-attack smoke eval rejudge handlabel eval-live-diff-verifier
env:
	python3 scripts/make_env.py
up:
	docker compose up -d --build --wait
down:
	docker compose down
test:
	docker compose run --rm api pytest -q
lint:
	docker compose run --rm api sh -c "ruff check . && ruff format --check ."
seed:
	@curl -s -X POST http://localhost:8000/posts -H 'Content-Type: application/json' \
	  -d '{"title":"Spring Sale Launch","body":"We launched a new product today. It is fast and cheap! Come and see."}' \
	  | python3 -c "import sys,json; print('post id', json.load(sys.stdin)['id'])"
probe:
	bash scripts/probes/fake_platform.sh
probe5:
	bash scripts/probes/probe5_content.sh
probe1:
	bash scripts/probes/probe1_idempotency.sh
probe2:
	bash scripts/probes/probe2_rate_limit.sh
probe6:
	bash scripts/probes/probe6_tokens.sh
probe3:
	bash scripts/probes/probe3_worker_crash.sh
probe4:
	bash scripts/probes/probe4_webhook.sh
# 500 campaigns, ~30% injected faults (429, 5xx, dropped replies), 3 workers; back to 1 worker after, pass or fail.
probe-reliability:
	docker compose up -d --scale worker=3 --wait
	python3 scripts/probes/stage8_reliability_500.py 500; rc=$$?; \
	docker compose up -d --scale worker=1 --wait; \
	exit $$rc
# 500 campaigns, ~50% faults, 3 workers, one worker killed at ~30% settled and left dead.
# Afterwards: 1 worker again and fake platform switches back to defaults; exit code is the probe's.
probe-reliability-hard:
	docker compose up -d --scale worker=3 --wait
	python3 scripts/probes/stage8_reliability_500.py 500 --fail-rate $(HARD_FAIL) --rl-duty $(HARD_RL) --drop-duty $(HARD_DROP) --kill-worker; rc=$$?; \
	curl -s -X POST localhost:9000/_control/reset >/dev/null; \
	docker compose up -d --scale worker=1 --wait; \
	exit $$rc
# Forged / tampered / expired / replayed callbacks, ~6 min (real 310 s wait). Resets /_control after; exit code is the probe's.
probe-webhook-attack:
	python3 scripts/probes/stage8_webhook_attack.py; rc=$$?; \
	curl -s -X POST localhost:9000/_control/reset >/dev/null; \
	exit $$rc
smoke:
	docker compose --profile test run --rm smoke
# The image holds a copy of the code, so the report comes back on stdout; the exit code is kept.
eval:
	docker compose build api >&2
	docker compose run --rm -T api python -m evals.run > evals/REPORT.md

# Needs GROQ_API_KEY in .env; calls Groq (~186 calls). Stdlib only, runs on the host.
rejudge:
	python3 evals/rejudge.py

# Stdlib only. Needs a filled evals/live/handlabel.csv; refuses blank rows.
handlabel:
	python3 evals/handlabel_score.py

# Verifier != writer (J3). live_eval imports app/, so PY needs httpx, pydantic-settings, sqlalchemy.
# Move evals/live/full away first (the run refuses to overwrite it). GROQ_API_KEY must be in .env.
PY ?= python3
JUDGE ?= qwen/qwen3.8-27b
eval-live-diff-verifier:
	PYTHONPATH=. GROQ_JUDGE_MODEL=$(JUDGE) EVAL_JUDGE_LOG=evals/live/judge_replies_diff_verifier.jsonl $(PY) -m evals.live_eval --mode full
