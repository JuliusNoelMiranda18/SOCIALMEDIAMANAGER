"""evals/live_eval.caption_for with generate() mocked: every mode and fallback branch."""

import json
import urllib.error

import pytest

from evals import live_eval as le

POST = {
    "title": "Spring Sale",
    "body": "Everything is 25% off. Ends soon.",
    "url": "https://a.com/1",
}
GOOD = "Spring Sale: 25% off. #sale"
LINKED = "Spring Sale: 25% off at example.com #sale"


def _run(monkeypatch, mode, replies):
    """replies: writer reply first, then judge reply; an Exception is raised instead."""
    prompts, it = [], iter(replies)

    def fake(key, model, prompt, json_mode=False):
        prompts.append((prompt, json_mode))
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return r, 100, 10, 5

    monkeypatch.setattr(le, "generate", fake)
    return le.caption_for(mode, "k", "m", "j", POST, "x"), prompts


def test_baseline_prompt_has_no_link_or_grounding_line_and_ignores_links(monkeypatch):
    r, prompts = _run(monkeypatch, "baseline", [LINKED])
    assert "Link:" not in prompts[0][0] and "Use only facts" not in prompts[0][0]
    assert r["caption"] == LINKED and r["reason"] == ""


def test_prompt_mode_has_new_prompt_but_no_links_check(monkeypatch):
    r, prompts = _run(monkeypatch, "prompt", [LINKED])
    assert "Link: https://a.com/1" in prompts[0][0]
    assert r["caption"] == LINKED


def test_links_mode_falls_back_on_invented_link(monkeypatch):
    r, _ = _run(monkeypatch, "prompt+links", [LINKED])
    assert r["reason"] == "links" and r["raw"] == LINKED and "example.com" not in r["caption"]


def test_invalid_reply_falls_back(monkeypatch):
    r, _ = _run(monkeypatch, "prompt+links", ["no hashtags"])
    assert r["reason"] == "hashtags"


@pytest.mark.parametrize("exc", [urllib.error.URLError("down"), ValueError("bad"), KeyError("x")])
def test_call_error_falls_back(monkeypatch, exc):
    r, _ = _run(monkeypatch, "full", [exc])
    assert r["reason"] == "error" and r["raw"] == ""


def test_auth_error_is_fatal(monkeypatch):
    err = urllib.error.HTTPError("u", 401, "no", {}, None)
    with pytest.raises(urllib.error.HTTPError):
        _run(monkeypatch, "full", [err])


def test_full_supported_adds_judge_tokens(monkeypatch):
    r, prompts = _run(monkeypatch, "full", [GOOD, '{"unsupported": []}'])
    assert r["caption"] == GOOD and r["reason"] == ""
    assert prompts[1][1] is True and GOOD in prompts[1][0]
    assert (r["ms"], r["tin"], r["tout"]) == (200, 20, 10)


@pytest.mark.parametrize("judge", ['{"unsupported": ["x"]}', "junk", ValueError("e")])
def test_full_unsupported_falls_back(monkeypatch, judge):
    r, _ = _run(monkeypatch, "full", [GOOD, judge])
    assert r["reason"] == "unsupported_claim" and r["caption"] != GOOD


def test_non_full_modes_skip_judge(monkeypatch):
    _, prompts = _run(monkeypatch, "prompt+links", [GOOD])
    assert len(prompts) == 1


def test_blind_file_has_no_checker_output(tmp_path, monkeypatch):
    monkeypatch.setattr(le, "OUT", tmp_path)
    monkeypatch.setattr(le, "posts", lambda: {"p1": POST})
    monkeypatch.setattr(le, "env", lambda n, d="": "k" if n == "GROQ_API_KEY" else "0")
    monkeypatch.setattr(le, "generate", lambda *a, **k: (GOOD, 50, 10, 5))
    monkeypatch.setattr(le.time, "sleep", lambda s: None)
    le.run("prompt")
    lines = [json.loads(x) for x in (tmp_path / "prompt" / "blind.jsonl").read_text().splitlines()]
    assert [set(r) for r in lines] == [{"id", "platform", "title", "source", "url", "caption"}] * 2
    s = json.loads((tmp_path / "prompt" / "summary.json").read_text())
    assert (
        s["fallback_rate"] == 0.5
    )  # instagram needs 5+ hashtags and s["avg_tokens_per_caption"] == 15 and s["p95_ms"] == 50
