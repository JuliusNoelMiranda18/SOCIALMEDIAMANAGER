import json
import math
import time

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.content.captions import build_claim_prompt, build_prompt, is_valid, template_caption
from app.content.quality import check
from app.models import LlmCall
from app.repos.campaigns import llm_costs

_BAD_REPLY = (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, AttributeError)
_URL = "https://api.groq.com/openai/v1/chat/completions"


def _call_groq(
    prompt: str,
    transport: httpx.BaseTransport | None,
    model: str | None = None,
    json_mode: bool = False,
) -> tuple[str, int, int]:
    body = {
        "model": model or settings.groq_model,
        "messages": [{"role": "user", "content": prompt}],
        "max_completion_tokens": settings.llm_max_output_tokens,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    with httpx.Client(timeout=settings.llm_timeout_seconds, transport=transport) as client:
        r = client.post(
            _URL, headers={"Authorization": f"Bearer {settings.groq_api_key}"}, json=body
        )
    r.raise_for_status()
    data = r.json()
    usage = data.get("usage") or {}
    # content is null when reasoning used up max_completion_tokens
    text = data["choices"][0]["message"]["content"] or ""
    return (
        text.strip(),
        int(usage.get("prompt_tokens", 0)),
        int(usage.get("completion_tokens", 0)),
    )


def _unsupported(text: str) -> bool:
    """True unless the claim check replied exactly {"unsupported": []}."""
    try:
        data = json.loads(text)
        return not (isinstance(data, dict) and data.get("unsupported") == [])
    except ValueError:
        return True


def _cost(prompt_tokens: int, completion_tokens: int) -> int:
    return (
        prompt_tokens * settings.price_micro_usd_per_million_input
        + completion_tokens * settings.price_micro_usd_per_million_output
    ) // 1_000_000


def _over_budget(session: Session, campaign_id: int | None, prompt: str, pending: int = 0) -> bool:
    """pending: cost of rows of this caption not yet visible in the database."""
    estimate = _cost(math.ceil(len(prompt) / 4), settings.llm_max_output_tokens)
    spent = llm_costs(session, [campaign_id]).get(campaign_id, 0) if campaign_id else 0
    return spent + pending + estimate > settings.llm_budget_micro_usd_per_campaign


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
    """Caption for one platform. Adds one llm_calls row per model call (not committed here).

    Writer row: status "ok": the model text passed the rule checks. status "fallback": the
    template was used, because provider is "none", the call failed (reason "error"), or the reply
    broke a rule (reason = the first failing quality check). status "budget_blocked": the
    campaign's spend plus this call's estimate is over LLM_BUDGET_MICRO_USD_PER_CAMPAIGN, so no
    request was sent. Claim-check row (LLM_CLAIM_CHECK, only after an "ok" writer row): "ok" if
    every statement is supported; otherwise the template is used and the row is "fallback" with
    reason "unsupported_claim" (non-empty list, unreadable reply or error), or "budget_blocked".
    """
    groq = settings.llm_provider == "groq"
    provider, model = ("groq", settings.groq_model) if groq else ("template", "template")
    text, p_tok, c_tok, status, reason = None, 0, 0, "fallback", None
    rows = []
    mark = time.monotonic()

    def add(model, p, c, status, reason):
        nonlocal mark
        now = time.monotonic()
        rows.append(
            LlmCall(
                entry_id=entry_id,
                provider=provider,
                model=model,
                prompt_tokens=p,
                completion_tokens=c,
                cost_micro_usd=_cost(p, c),
                latency_ms=int((now - mark) * 1000),
                status=status,
                reason=reason,
            )
        )
        mark = now

    prompt = build_prompt(platform, summary, url)
    if groq and _over_budget(session, campaign_id, prompt):
        status, reason = "budget_blocked", "budget"
    elif groq:
        try:
            text, p_tok, c_tok = _call_groq(prompt, transport)
        except _BAD_REPLY:
            text, reason = None, "error"  # timeout, HTTP error or malformed JSON
        if text is not None:
            failures = check(platform, text, f"{title}\n{body}", url)
            if is_valid(platform, text) and not failures:
                status = "ok"
            else:
                text, reason = None, failures[0][0] if failures else "invalid"
    add(model, p_tok, c_tok, status, reason)
    if status == "ok" and settings.llm_claim_check:
        judge = settings.groq_judge_model or settings.groq_model
        jprompt = build_claim_prompt(f"{title}\n{body}\nLink: {url or 'none'}", text)
        if _over_budget(session, campaign_id, jprompt, rows[0].cost_micro_usd):
            text, jstatus, reason, p_tok, c_tok = None, "budget_blocked", "budget", 0, 0
        else:
            p_tok = c_tok = 0
            try:
                reply, p_tok, c_tok = _call_groq(jprompt, transport, judge, json_mode=True)
                bad = _unsupported(reply)
            except _BAD_REPLY:
                bad = True
            jstatus, reason = ("fallback", "unsupported_claim") if bad else ("ok", None)
            text = None if bad else text
        add(judge, p_tok, c_tok, jstatus, reason)
    if text is None:
        text = template_caption(platform, title, summary, url)
    session.add_all(rows)
    return text
