"""Caption quality checks. Pure functions, no I/O."""

import re
from decimal import Decimal

from app.content.captions import hashtag_count
from app.content.fragments import BANNED_PHRASES, PLATFORM_RULES, SUPERLATIVES

Failure = tuple[str, str]  # (check_name, detail)

_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
# a URL, or a bare domain on a common TLD (example.com, bit.ly/x); '.js' and '3.2' do not match
_LINK = re.compile(
    r"(?:https?://|www\.)\S+"
    r"|(?<![\w@.-])(?:[\w-]+\.)+(?:com|org|net|io|co|ai|app|dev|me|ly|gl|link|info|biz|us|uk|"
    r"de|fr|es|pt|tv|xyz|site|online|shop|page)\b(?:/\S*)?",
    re.I,
)
_HASHTAG = re.compile(r"#\w+")
# currency? number (commas, decimals) then % / × / x / k / m; not inside a word like "Q4" or "5G"
_NUMBER = re.compile(r"(?<![\w.,])([$€]?)(\d[\d,]*(?:\.\d+)?)(\s?%|\s?×|x|k|m)?(?!\w)", re.I)
_SCALE = {"k": 1000, "m": 1_000_000}


def _plain(text: str) -> str:
    """Text without URLs and hashtags: those are never checked for numbers, voice or claims."""
    return _HASHTAG.sub(" ", _URL.sub(" ", text))


def numbers(text: str) -> set[str]:
    """Normalised number tokens: '1,000' == '1000' == '1k', '40 %' == '40%', '3×' == '3x'."""
    out = set()
    for cur, num, unit in _NUMBER.findall(text):
        unit = unit.strip().lower().replace("×", "x")
        value = Decimal(num.replace(",", "")) * _SCALE.get(unit, 1)
        unit = "" if unit in _SCALE else unit
        out.add(f"{cur}{value.normalize():f}{unit}")
    return out


def _has(phrase: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase.lower())}(?!\w)", text.lower()) is not None


def _voice(platform: str, caption: str, source_text: str) -> list[Failure]:
    rule, plain, out = PLATFORM_RULES[platform]["voice"], _plain(caption), []
    if caption.count("!") > rule["max_exclaims"]:
        out.append(("voice", f"{caption.count('!')} '!' (max {rule['max_exclaims']})"))
    if rule.get("no_caps_words"):
        out += [
            ("voice", f"ALL-CAPS word {w!r}")
            for w in re.findall(r"[^\W\d_]{4,}", plain)
            # caps the post itself uses (e.g. "NASA") are quoting, not shouting
            if w.isupper() and not re.search(rf"(?<!\w){re.escape(w)}(?!\w)", source_text)
        ]
    if rule.get("hook_line_break"):
        if _HASHTAG.search(_URL.sub(" ", caption.split("\n", 1)[0])):
            out.append(("voice", "hook and hashtags are not separated by a line break"))
    return out


def _links(caption: str, source_text: str, url: str | None) -> list[Failure]:
    """A link in the caption must appear in the post body or its own url."""
    known = f"{source_text}\n{url or ''}".lower()
    found = (m.rstrip(".,;:!?)]}\"'…") for m in _LINK.findall(caption))
    return [("links", f"link {m!r} not in post") for m in found if m.lower() not in known]


def check(platform: str, caption: str, source_text: str, url: str | None = None) -> list[Failure]:
    """Every rule the caption breaks, in check order. [] means it passes."""
    r, out = PLATFORM_RULES[platform], []
    if len(caption) > r["max_chars"]:
        out.append(("length", f"{len(caption)} chars (max {r['max_chars']})"))
    lo, hi = r["hashtags"]
    if not lo <= (n := hashtag_count(caption)) <= hi:
        out.append(("hashtags", f"{n} hashtags (want {lo}-{hi})"))
    out += [("banned_phrases", repr(p)) for p in BANNED_PHRASES if _has(p, caption)]
    out += _voice(platform, caption, source_text)
    fakes = numbers(_plain(caption)) - numbers(source_text)
    out += [("grounding", f"number {n!r} not in source") for n in sorted(fakes)]
    for s in SUPERLATIVES:
        text = _URL.sub(" ", caption) if s == "#1" else _plain(caption)  # '#1' is a claim
        if _has(s, text) and not _has(s, source_text):
            out.append(("grounding", f"claim {s!r} not in source"))
    return out + _links(caption, source_text, url)
