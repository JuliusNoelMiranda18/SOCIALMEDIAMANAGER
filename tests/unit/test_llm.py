import json

import httpx
import pytest

from app.config import settings
from app.content.llm import generate_caption
from app.models import LlmCall


@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "price_micro_usd_per_million_input", 100_000)
    monkeypatch.setattr(settings, "price_micro_usd_per_million_output", 400_000)


def _reply(text):
    body = {
        "candidates": [{"content": {"parts": [{"text": text}]}}],
        "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 50},
    }
    return httpx.Response(200, json=body)


def _gen(db, handler):
    t = httpx.MockTransport(handler)
    out = generate_caption("x", "summary", None, db, title="Spring Sale", transport=t)
    db.commit()
    rows = db.query(LlmCall).all()
    assert len(rows) == 1
    return out, rows[0]


def test_none_provider(db):
    out, row = generate_caption("x", "s", None, db, title="Spring Sale"), None
    db.commit()
    row = db.query(LlmCall).one()
    assert out.startswith("Spring Sale")
    assert (row.provider, row.status, row.prompt_tokens, row.cost_micro_usd) == (
        "template",
        "fallback",
        0,
        0,
    )


def test_ok(db, gemini):
    out, row = _gen(db, lambda r: _reply("Great news! #launch"))
    assert out == "Great news! #launch"
    assert (row.provider, row.status, row.prompt_tokens, row.completion_tokens) == (
        "gemini",
        "ok",
        1000,
        50,
    )
    assert row.cost_micro_usd == (1000 * 100_000 + 50 * 400_000) // 1_000_000
    assert isinstance(row.cost_micro_usd, int)


def test_key_sent_in_header_not_body(db, gemini):
    seen = {}

    def h(r):
        seen["key"], seen["body"] = r.headers["x-goog-api-key"], r.content
        return _reply("Hi #a")

    _gen(db, h)
    assert seen["key"] == "test-key" and b"test-key" not in seen["body"]
    assert "280" in json.loads(seen["body"])["contents"][0]["parts"][0]["text"]


def _timeout(r):
    raise httpx.ReadTimeout("slow")


@pytest.mark.parametrize(
    "handler",
    [
        _timeout,
        lambda r: httpx.Response(500, text="boom"),
        lambda r: httpx.Response(200, text="not json"),
        lambda r: httpx.Response(200, json={"candidates": []}),
        lambda r: _reply("x" * 400 + " #a"),  # over length
        lambda r: _reply("no hashtags here"),
        lambda r: _reply(""),
    ],
)
def test_failures_fall_back(db, gemini, handler):
    out, row = _gen(db, handler)
    assert out.startswith("Spring Sale") and len(out) <= 280
    assert row.status == "fallback" and row.provider == "gemini"


def _gen_src(db, text, **kw):
    out = generate_caption(
        "x",
        "summary",
        None,
        db,
        title="Spring Sale",
        body="Our new plan is 2x faster.",
        transport=httpx.MockTransport(lambda r: _reply(text)),
        **kw,
    )
    db.commit()
    return out, db.query(LlmCall).one()


@pytest.mark.parametrize(
    "reply,reason",
    [
        ("Spring Sale: 40% faster #sale", "grounding"),  # hallucinated stat
        ("Spring Sale, the best plan #sale", "grounding"),  # unsupported superlative
        ("Spring Sale: click here #sale", "banned_phrases"),
        ("HUGE Spring Sale #sale", "voice"),
        ("no hashtags", "hashtags"),
    ],
)
def test_quality_failure_falls_back_with_reason(db, gemini, reply, reason):
    out, row = _gen_src(db, reply)
    assert out.startswith("Spring Sale") and reply not in out
    assert (row.status, row.reason) == ("fallback", reason)


def test_grounded_reply_is_used(db, gemini):
    out, row = _gen_src(db, "Spring Sale: 2x faster #sale")
    assert out == "Spring Sale: 2x faster #sale"
    assert (row.status, row.reason) == ("ok", None)


def test_error_reason(db, gemini):
    _, row = _gen(db, lambda r: httpx.Response(500))
    assert (row.status, row.reason) == ("fallback", "error")


def _campaign_with_spend(db, cost):
    from app.models import Campaign, Post, SocialPostEntry

    post = Post(title="t", body="b")
    db.add(post)
    db.flush()
    c = Campaign(post_id=post.id)
    db.add(c)
    db.flush()
    e = SocialPostEntry(
        campaign_id=c.id, platform="x", caption="", image_path="", image_width=1, image_height=1
    )
    db.add(e)
    db.flush()
    db.add(
        LlmCall(
            entry_id=e.id,
            provider="gemini",
            model="m",
            prompt_tokens=0,
            completion_tokens=0,
            cost_micro_usd=cost,
            latency_ms=0,
            status="ok",
        )
    )
    db.commit()
    return c.id


def test_budget_blocked_sends_no_request(db, gemini, monkeypatch):
    monkeypatch.setattr(settings, "llm_budget_micro_usd_per_campaign", 1000)
    cid = _campaign_with_spend(db, 900)  # estimate is ~160+ micro-USD, so 900 + it > 1000
    calls = []

    def h(r):
        calls.append(r)
        return _reply("Great news! #launch")

    out = generate_caption(
        "x", "s", None, db, title="Spring Sale", campaign_id=cid, transport=httpx.MockTransport(h)
    )
    db.commit()
    row = db.query(LlmCall).filter(LlmCall.status != "ok").one()
    assert calls == [] and out.startswith("Spring Sale")
    assert (row.status, row.reason, row.prompt_tokens, row.cost_micro_usd) == (
        "budget_blocked",
        "budget",
        0,
        0,
    )


def test_under_budget_calls_model(db, gemini):
    cid = _campaign_with_spend(db, 900)  # default budget 50_000
    out = generate_caption(
        "x",
        "s",
        None,
        db,
        title="Spring Sale",
        campaign_id=cid,
        transport=httpx.MockTransport(lambda r: _reply("Great news! #launch")),
    )
    assert out == "Great news! #launch"


def test_none_provider_ignores_budget(db, monkeypatch):
    monkeypatch.setattr(settings, "llm_budget_micro_usd_per_campaign", 0)
    cid = _campaign_with_spend(db, 10**9)
    generate_caption("x", "s", None, db, title="Spring Sale", campaign_id=cid)
    db.commit()
    row = db.query(LlmCall).filter(LlmCall.provider == "template").one()
    assert (row.status, row.reason) == ("fallback", None)


def test_max_output_tokens_sent(db, gemini):
    seen = {}

    def h(r):
        seen["body"] = json.loads(r.content)
        return _reply("Hi #a")

    _gen(db, h)
    assert seen["body"]["generationConfig"]["maxOutputTokens"] == settings.llm_max_output_tokens
