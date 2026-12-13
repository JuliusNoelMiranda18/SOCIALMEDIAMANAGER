"""Stage 8: odd Groq replies fall back to the template, and the key is never logged or stored."""

import logging

import httpx
import pytest
from sqlalchemy import select

from app.config import settings
from app.content.llm import generate_caption
from app.models import LlmCall

KEY = "stage8-sentinel-key"


def _msg(content):
    return {"choices": [{"message": {"content": content}}]}


@pytest.mark.parametrize(
    "body",
    [
        [],
        "text",
        {},
        {"choices": None},
        {"choices": [None]},
        {"choices": [{"message": None}]},
        {"choices": [{"message": {}}]},
        _msg(123),
        _msg(["Hi #a"]),
        _msg("   "),
        {**_msg("Hi #a"), "usage": "bad"},
        {**_msg("Hi #a"), "usage": {"prompt_tokens": None}},
        None,  # stands for an HTTP 401
    ],
)
def test_odd_reply_falls_back_and_hides_key(db, monkeypatch, caplog, body):
    monkeypatch.setattr(settings, "llm_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", KEY)
    caplog.set_level(logging.DEBUG)

    def handler(request):
        if body is None:
            return httpx.Response(401, json={"error": "invalid key"})
        return httpx.Response(200, json=body)

    out = generate_caption(
        "x",
        "Big news today.",
        None,
        db,
        title="Spring Sale",
        transport=httpx.MockTransport(handler),
    )
    db.flush()
    row = db.scalars(select(LlmCall).order_by(LlmCall.id.desc())).first()

    assert out.startswith("Spring Sale")
    assert (row.provider, row.status) == ("groq", "fallback")
    assert KEY not in caplog.text
    assert KEY not in str([getattr(row, c.name) for c in LlmCall.__table__.columns])
