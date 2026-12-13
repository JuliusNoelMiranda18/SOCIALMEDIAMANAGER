"""Single source of prompt text. Prompts are built from these only (see captions.build_prompt)."""

BRAND_VOICE = (
    "You write social media captions in a warm, clear, confident brand voice. No clickbait."
)

# max_chars and hashtags (min, max) are enforced on every caption, model or template.
PLATFORM_RULES = {
    "x": {
        "max_chars": 280,
        "hashtags": (1, 2),
        "tone": "punchy and direct",
        "format": "one short hook, then a link prompt",
        "voice": {"max_exclaims": 1, "no_caps_words": True},
    },
    "instagram": {
        "max_chars": 2200,
        "hashtags": (5, 8),
        "tone": "friendly and visual",
        "format": "a hook, two or three short lines, a call to action, then the hashtags",
        "voice": {"max_exclaims": 3, "hook_line_break": True},
    },
}

# Clickbait; any case-insensitive match fails app.content.quality.check.
BANNED_PHRASES = [
    "you won't believe",
    "click here",
    "guaranteed",
    "100% free",
    "act now",
    "limited time only",
    "best ever",
]

# Claims that must also appear in the source text (quality "grounding" check).
SUPERLATIVES = ["#1", "fastest", "best", "only", "first", "cheapest", "most popular"]

GROUNDING_RULE = (
    "Use only facts in the content. Add no claims, numbers or links that are not in it."
)

CLAIM_CHECK_PROMPT = (
    "You check a social media caption against its source post.\n"
    "List every statement in the caption that the post does not support.\n"
    'Reply with JSON only: {"unsupported": ["statement", ...]}. Use [] if all are supported.\n\n'
    "Post:\n"
)
