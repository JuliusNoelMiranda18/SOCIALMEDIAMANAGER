import math
import time

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.content.captions import build_prompt, is_valid, template_caption
from app.content.quality import check
from app.models import LlmCall
from app.repos.campaigns import llm_costs

_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _call_gemini(prompt: str, transport: httpx.BaseTransport | None) -> tuple[str, int, int]:
    with httpx.Client(timeout=settings.llm_timeout_seconds, transport=transport) as client:
        r = client.post(
            _URL.format(model=settings.gemini_model),
            headers={"x-goog-api-key": settings.gemini_api_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": settings.llm_max_output_tokens},
            },
        )
    r.raise_for_status()
    data = r.json()
    usage = data.get("usageMetadata", {})
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return (
        text.strip(),
        int(usage.get("promptTokenCount", 0)),
        int(usage.get("candidatesTokenCount", 0)),
    )


def _cost(prompt_tokens: int, completion_tokens: int) -> int:
    return (
        prompt_tokens * settings.price_micro_usd_per_million_input
        + completion_tokens * settings.price_micro_usd_per_million_output
    ) // 1_000_000


def _over_budget(session: Session, campaign_id: int | None, prompt: str) -> bool:
    estimate = _cost(math.ceil(len(prompt) / 4), settings.llm_max_output_tokens)
    spent = llm_costs(session, [campaign_id]).get(campaign_id, 0) if campaign_id else 0
    return spent + estimate > settings.llm_budget_micro_usd_per_campaign


def generate_caption(
    platform: str,
    summary: str,
    entry_id: int | None,
    session: Session,
    *,
    title: str = "",
    body: str = "",
    url: str | None = None,
    campaign_id: int | None = None,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Caption for one platform. Always adds exactly one llm_calls row (not committed here).

    status "ok": the model text was used. status "fallback": the template was used, because
    provider is "none", the call failed (reason "error"), or the reply broke a rule (reason =
    the first failing quality check). status "budget_blocked": the campaign's spend plus this
    call's estimate is over LLM_BUDGET_MICRO_USD_PER_CAMPAIGN, so no request was sent.
    """
    gemini = settings.llm_provider == "gemini"
    text, p_tok, c_tok, status, reason = None, 0, 0, "fallback", None
    start = time.monotonic()
    prompt = build_prompt(platform, summary)
    if gemini and _over_budget(session, campaign_id, prompt):
        status, reason = "budget_blocked", "budget"
    elif gemini:
        try:
            text, p_tok, c_tok = _call_gemini(prompt, transport)
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
            text, reason = None, "error"  # timeout, HTTP error or malformed JSON
        if text is not None:
            failures = check(platform, text, f"{title}\n{body}")
            if is_valid(platform, text) and not failures:
                status = "ok"
            else:
                text, reason = None, failures[0][0] if failures else "invalid"
    latency_ms = int((time.monotonic() - start) * 1000)
    if text is None:
        text = template_caption(platform, title, summary, url)
    session.add(
        LlmCall(
            entry_id=entry_id,
            provider="gemini" if gemini else "template",
            model=settings.gemini_model if gemini else "template",
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            cost_micro_usd=_cost(p_tok, c_tok),
            latency_ms=latency_ms,
            status=status,
            reason=reason,
        )
    )
    return text
