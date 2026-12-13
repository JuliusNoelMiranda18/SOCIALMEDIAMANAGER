import json

import httpx
import pytest

from app.config import settings
from app.content.llm import generate_caption
from app.models import LlmCall


@pytest.fixture
def groq(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_claim_check", False)  # claim tests turn it on
    monkeypatch.setattr(settings, "price_micro_usd_per_million_input", 100_000)
    monkeypatch.setattr(settings, "price_micro_usd_per_million_output", 400_000)


def _reply(text):
    body = {
        "choices": [{"message": {"content": text}}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 50},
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


def test_ok(db, groq):
    out, row = _gen(db, lambda r: _reply("Great news! #launch"))
    assert out == "Great news! #launch"
    assert (row.provider, row.status, row.prompt_tokens, row.completion_tokens) == (
        "groq",
        "ok",
        1000,
        50,
    )
    assert row.cost_micro_usd == (1000 * 100_000 + 50 * 400_000) // 1_000_000
    assert isinstance(row.cost_micro_usd, int)


def test_key_sent_in_header_not_body(db, groq):
    seen = {}

    def h(r):
        seen["key"], seen["body"] = r.headers["authorization"], r.content
        seen["url"] = str(r.url)
        return _reply("Hi #a")

    _gen(db, h)
    assert seen["key"] == "Bearer test-key"
    assert "test-key" not in seen["url"] and b"test-key" not in seen["body"]
    assert "280" in json.loads(seen["body"])["messages"][0]["content"]


def _timeout(r):
    raise httpx.ReadTimeout("slow")


@pytest.mark.parametrize(
    "handler",
    [
        _timeout,
        lambda r: httpx.Response(500, text="boom"),
        lambda r: httpx.Response(200, text="not json"),
        lambda r: httpx.Response(200, json={"choices": []}),
        lambda r: _reply("x" * 400 + " #a"),  # over length
        lambda r: _reply("no hashtags here"),
        lambda r: _reply(""),
        lambda r: _reply(None),  # reasoning used every output token
    ],
)
def test_failures_fall_back(db, groq, handler):
    out, row = _gen(db, handler)
    assert out.startswith("Spring Sale") and len(out) <= 280
    assert row.status == "fallback" and row.provider == "groq"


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
def test_quality_failure_falls_back_with_reason(db, groq, reply, reason):
    out, row = _gen_src(db, reply)
    assert out.startswith("Spring Sale") and reply not in out
    assert (row.status, row.reason) == ("fallback", reason)


def test_grounded_reply_is_used(db, groq):
    out, row = _gen_src(db, "Spring Sale: 2x faster #sale")
    assert out == "Spring Sale: 2x faster #sale"
    assert (row.status, row.reason) == ("ok", None)


def test_error_reason(db, groq):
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
            provider="groq",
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


def test_budget_blocked_sends_no_request(db, groq, monkeypatch):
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


def test_under_budget_calls_model(db, groq):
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


def test_max_output_tokens_sent(db, groq):
    seen = {}

    def h(r):
        seen["body"] = json.loads(r.content)
        return _reply("Hi #a")

    _gen(db, h)
    assert seen["body"]["max_completion_tokens"] == settings.llm_max_output_tokens


OK_X = "Spring Sale is on. #sale"


def _claims(db, judge_body, **kw):
    """Writer says OK_X; the judge replies judge_body (str) or raises. Returns (out, rows, reqs)."""
    reqs = []

    def h(r):
        reqs.append(json.loads(r.content))
        if len(reqs) == 1:
            return _reply(OK_X)
        if callable(judge_body):
            return judge_body(r)
        return _reply(judge_body)

    out = generate_caption(
        "x", "s", None, db, title="Spring Sale", url="https://a.com/1",
        transport=httpx.MockTransport(h), **kw,
    )  # fmt: skip
    db.commit()
    return out, db.query(LlmCall).order_by(LlmCall.id).all(), reqs


def test_prompt_gets_url_and_no_link_line(db, groq):
    seen = []

    def h(r):
        seen.append(json.loads(r.content)["messages"][0]["content"])
        return _reply(OK_X)

    t = httpx.MockTransport(h)
    generate_caption("x", "s", None, db, title="Spring Sale", url="https://a.com/1", transport=t)
    generate_caption("x", "s", None, db, title="Spring Sale", transport=t)
    assert "Link: https://a.com/1" in seen[0] and "Link: none" in seen[1]


def test_invented_link_falls_back(db, groq):
    out, row = _gen(db, lambda r: _reply("Read more: example.com #sale"))
    assert out.startswith("Spring Sale") and "example.com" not in out
    assert (row.status, row.reason) == ("fallback", "links")


def test_own_link_passes(db, groq):
    t = httpx.MockTransport(lambda r: _reply("Read https://a.com/1 #sale"))
    out = generate_caption("x", "s", None, db, title="T", url="https://a.com/1", transport=t)
    assert out == "Read https://a.com/1 #sale"


def test_claim_check_supported(db, groq, monkeypatch):
    monkeypatch.setattr(settings, "llm_claim_check", True)
    monkeypatch.setattr(settings, "groq_judge_model", "judge-m")
    out, rows, reqs = _claims(db, '{"unsupported": []}')
    assert out == OK_X
    assert [(r.status, r.reason, r.model) for r in rows] == [
        ("ok", None, settings.groq_model),
        ("ok", None, "judge-m"),
    ]
    assert rows[1].prompt_tokens == 1000 and rows[1].cost_micro_usd == 120
    assert reqs[1]["model"] == "judge-m" and reqs[1]["response_format"] == {"type": "json_object"}
    assert OK_X in reqs[1]["messages"][0]["content"]
    assert "response_format" not in reqs[0]


@pytest.mark.parametrize(
    "reply",
    [
        '{"unsupported": ["free shipping"]}',
        "not json",
        '{"other": []}',
        "[]",
        '{"unsupported": 0}',
        "",
    ],
)
def test_claim_check_rejects(db, groq, monkeypatch, reply):
    monkeypatch.setattr(settings, "llm_claim_check", True)
    out, rows, _ = _claims(db, reply)
    assert out != OK_X and out.startswith("Spring Sale")
    assert [r.status for r in rows] == ["ok", "fallback"]
    assert rows[1].reason == "unsupported_claim" and rows[1].model == settings.groq_model


def test_claim_check_error_falls_back_with_zero_tokens(db, groq, monkeypatch):
    monkeypatch.setattr(settings, "llm_claim_check", True)
    out, rows, _ = _claims(db, lambda r: httpx.Response(500))
    assert out != OK_X
    assert (rows[1].status, rows[1].reason, rows[1].prompt_tokens) == (
        "fallback",
        "unsupported_claim",
        0,
    )


def test_claim_check_skipped_after_writer_failure(db, groq, monkeypatch):
    monkeypatch.setattr(settings, "llm_claim_check", True)
    out, row = _gen(db, lambda r: _reply("no hashtags"))  # one row only
    assert row.reason == "hashtags"


def test_claim_check_budget_blocks_second_call(db, groq, monkeypatch):
    monkeypatch.setattr(settings, "llm_claim_check", True)
    # writer's real cost is 120; the judge estimate pushes the total over the budget
    monkeypatch.setattr(settings, "llm_budget_micro_usd_per_campaign", 500)
    out, rows, reqs = _claims(db, '{"unsupported": []}')
    assert len(reqs) == 1 and out != OK_X
    assert [(r.status, r.reason) for r in rows] == [("ok", None), ("budget_blocked", "budget")]
    assert rows[1].prompt_tokens == 0 and rows[1].cost_micro_usd == 0
