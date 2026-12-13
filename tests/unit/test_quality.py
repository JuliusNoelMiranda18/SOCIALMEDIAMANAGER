import pytest

from app.content.captions import summarize, template_caption
from app.content.quality import check, numbers

SRC = "Spring Sale: 1,000 users, 40% off, $19.99 plans, 3x faster since 2024. Our fastest yet."
OK_X = "Spring Sale is here with 40% off #sale"
OK_IG = "Spring Sale is here!\n40% off for 1,000 users.\n\n#a #b #c #d #e"


def names(platform, caption, source=SRC):
    return [n for n, _ in check(platform, caption, source)]


def test_good_captions_pass():
    assert check("x", OK_X, SRC) == []
    assert check("instagram", OK_IG, SRC) == []


@pytest.mark.parametrize(
    "a,b",
    [
        ("1,000", "1000"),
        ("40%", "40 %"),
        ("1k", "1,000"),
        ("3x", "3×"),
        ("$19.99", "$19.99"),
        ("2.5m", "2,500,000"),
        ("40.0%", "40%"),
    ],
)
def test_number_normalisation(a, b):
    assert numbers(a) == numbers(b) != set()


def test_numbers_ignore_hashtags_urls_and_words():
    assert numbers("Q4 5G mp3 v2.0") == set()
    links = "https://e.com/p/123?x=9 www.a.com/7"
    assert names("x", f"Spring Sale {links} #2023", f"{SRC} {links}") == []


def test_length_and_hashtags():
    assert names("x", "a" * 281 + " #a") == ["length"]
    assert names("x", "no tags") == ["hashtags"]
    assert names("x", "a #b #c #d") == ["hashtags"]


@pytest.mark.parametrize("phrase", ["Click here", "you won't believe", "Act now", "guaranteed"])
def test_banned_phrases(phrase):
    assert names("x", f"Spring Sale. {phrase} #sale") == ["banned_phrases"]


def test_voice_x():
    assert names("x", "Wow! Spring Sale! #sale") == ["voice"]
    assert names("x", "HUGE Spring Sale #sale") == ["voice"]
    assert names("x", "New API for the USA #sale") == []  # acronyms of 3 letters are fine
    assert names("x", "Spring Sale #SALE") == []  # hashtags are not words


@pytest.mark.parametrize("title", ["NASA picks our app", "Our new API is LIVE"])
def test_template_keeps_source_caps(title):
    src = f"{title}\nA short summary."
    assert check("x", template_caption("x", title, summarize("A short summary.")), src) == []


def test_voice_caps_only_allowed_from_source():
    src = "NASA picks our app\nThe agency uses it daily."
    assert names("x", "NASA picks us #space", src) == []
    assert names("x", "HUGE news: NASA picks us #space", src) == ["voice"]
    assert names("x", "Nasa picks us #space", "NASAS picks our app") == []
    assert names("x", "NASA picks us #space", "Nasa picks our app") == ["voice"]  # case-sensitive
    assert names("x", "NASA picks us #space", "NASAS picks our app") == ["voice"]  # whole word


def test_voice_instagram():
    assert names("instagram", "Spring Sale #a #b #c #d #e") == ["voice"]
    assert names("instagram", "A!\nB!!\nC!\n#a #b #c #d #e") == ["voice"]
    assert names("instagram", "A!\nB!\nC!\n#a #b #c #d #e") == []


@pytest.mark.parametrize("fake", ["45% faster", "50% off", "$9.99 plans", "2,000 users", "5x"])
def test_grounding_numbers(fake):
    assert names("x", f"Spring Sale: {fake} #sale") == ["grounding"]


@pytest.mark.parametrize("claim", ["the #1 app", "the best app", "the only app", "first ever"])
def test_grounding_claims(claim):
    assert names("x", f"Spring Sale: {claim} #sale") == ["grounding"]


def test_claims_in_source_pass_and_hashtag_claims_ignored():
    assert names("x", "Our fastest Spring Sale #best") == []
    assert names("x", "Spring Sale https://e.com/best/1 #sale", f"{SRC} https://e.com/best/1") == []


BODY = "We launched a new product today. It is fast and cheap! Come and see. More text."
LONG_WORDS = "a" * 98 + " " + "b" * 99
URLS = [None, "", "https://e.co", "https://example.com/page#section", "https://e.com/" + "z" * 500]
TITLES = [
    LONG_WORDS,
    "c" * 200,
    "😀 " * 60,
    " # ",
    "ab",
    "Ünïcödé " * 20,
    "x" * 30 + " y" * 9,
    "Spring Sale Launch",
    "#tag #tag2 #tag3 #4 #5 #6 #7",
    "Save 40% on 1,000 plans in 2025",
]


@pytest.mark.parametrize("url", URLS)
@pytest.mark.parametrize("title", TITLES)
@pytest.mark.parametrize("platform", ["x", "instagram"])
def test_template_passes_check(platform, title, url):
    body = "One. " + title + ". Three. " + BODY
    c = template_caption(platform, title, summarize(body), url)
    assert check(platform, c, f"{title}\n{body}", url) == [], c


def test_links_check():
    src, url = "We shipped v3.2 using Next.js. Docs: docs.acme.com/v3", "https://acme.com/blog/3"
    cap = "Out now. {} #a"

    def got(link):
        return [n for n, _ in check("x", cap.format(link), src, url) if n == "links"]

    assert got("https://acme.com/blog/3.") == []  # the post's own url, trailing dot ignored
    assert got("docs.acme.com/v3") == []  # bare domain from the body
    assert got("Next.js and v3.2") == []  # not links
    assert got("https://acme.com/blog/3?utm=x") == ["links"]
    assert got("example.com") == ["links"]
    assert got("bit.ly/x") == ["links"]
    assert got("www.fake.org") == ["links"]
    # without the post url the same link is invented
    assert [n for n, _ in check("x", cap.format("https://acme.com/blog/3"), src)] == ["links"]
