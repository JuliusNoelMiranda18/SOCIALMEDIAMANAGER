"""Stage 7 tester probe: grounding plants, false positives, template voice, budget guard.

Run inside the api image (needs the DB for the budget part):
  docker compose run --rm -T -v "$PWD/scripts/probes:/srv/scripts/probes" api \
      python scripts/probes/stage7_quality.py
Exit 0 only if every check passes.
"""

import httpx

from app.config import settings
from app.content.captions import template_caption
from app.content.quality import check

bad = 0


def expect(name, ok, detail=""):
    global bad
    bad += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")


SRC = "Spring sale on all plans\nEvery plan is 25% off until April 30. Pro costs $49 a month."

# 1. New planted hallucinations, formats not used by the tracked plants.
plants = [
    ("x", "Pro now $1,200 a year, 25% off until April 30. #sale"),
    ("x", "Checkout is 3x faster and 25% off until April 30. #sale"),
    ("x", "25% off until April 30, then prices freeze until 2027. #sale"),
    ("x", "Join 5k users: 25% off until April 30. #sale"),
    (
        "instagram",
        "Spring sale.\nRated #1 by customers, 25% off.\n\n#sale #spring #deals #plans #offer",
    ),
]
for p, cap in plants:
    f = check(p, cap, SRC)
    expect("plant caught as grounding", any(c == "grounding" for c, _ in f), f"{cap!r} -> {f}")

# 3. False positives: captions that repeat source numbers in other forms.
fp = [
    (
        "Big launch\nWe passed 1000 customers and cut load time by 40 %.",
        "x",
        "Over 1,000 customers and 40% faster loads. #launch",
    ),
    ("Pricing\nPro costs $1,200 per year.", "x", "Pro: $1200 a year. #pricing"),
    ("Growth\nWe now serve 5000 teams.", "x", "Now serving 5k teams. #growth"),
    ("Speed\nSearch is 3x faster.", "x", "Search got 3× faster. #speed"),
    (
        "Roadmap\nShipping in 2027, version 2.5 with 12.5% lower cost.",
        "instagram",
        "Coming 2027.\nv2.5 cuts cost by 12.5 %.\n\n#roadmap #update #news #product #launch",
    ),
]
for src, p, cap in fp:
    f = check(p, cap, src)
    expect("no false positive", f == [], f"{cap!r} -> {f}")

# 4. Template with an ALL-CAPS title word (backend-flagged limit).
for title in ["NASA picks our app", "Our new API is LIVE"]:
    url = "https://example.com/a"
    cap = template_caption("x", title, "A short summary.", url)
    f = check("x", cap, title + "\nA short summary.", url)
    expect("template passes check()", f == [], f"{title!r} -> {f}")

# 2. Budget guard, direct call: zero transport requests, budget_blocked row.
from app.content.llm import generate_caption  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import LlmCall  # noqa: E402

calls = []
transport = httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(500))
s = SessionLocal()
old = (
    settings.llm_provider,
    settings.llm_budget_micro_usd_per_campaign,
    settings.price_micro_usd_per_million_input,
    settings.price_micro_usd_per_million_output,
)
try:
    settings.llm_provider = "groq"
    settings.price_micro_usd_per_million_input = 1_000_000
    settings.price_micro_usd_per_million_output = 1_000_000
    settings.llm_budget_micro_usd_per_campaign = 10  # estimate is >= 400
    out = generate_caption("x", "s", None, s, title="Spring Sale", transport=transport)
    s.flush()
    row = s.query(LlmCall).order_by(LlmCall.id.desc()).first()
    expect("budget: zero HTTP requests", calls == [], f"calls={len(calls)}")
    expect(
        "budget: row budget_blocked",
        (row.status, row.reason, row.cost_micro_usd) == ("budget_blocked", "budget", 0),
        f"{row.status},{row.reason},{row.cost_micro_usd}",
    )
    expect("budget: template used", out.startswith("Spring Sale"), repr(out))
    settings.llm_provider = "none"
    generate_caption("x", "s", None, s, title="Spring Sale", transport=transport)
    s.flush()
    row = s.query(LlmCall).order_by(LlmCall.id.desc()).first()
    expect(
        "none provider unaffected",
        (row.status, row.reason) == ("fallback", None) and calls == [],
        f"{row.status},{row.reason}",
    )
finally:
    s.rollback()
    s.close()
    (
        settings.llm_provider,
        settings.llm_budget_micro_usd_per_campaign,
        settings.price_micro_usd_per_million_input,
        settings.price_micro_usd_per_million_output,
    ) = old

print("ALL PASS" if not bad else f"{bad} FAILED")
raise SystemExit(1 if bad else 0)
