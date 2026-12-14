"""The MCP preview of an html-it deck (Task 13): its title, its topic headlines in order, and a link.

``build_htmlit_preview(deck_html, *, title, deck_url)`` reads the topics with
``htmlit_deck.topics_from_deck`` (C17), so each list item is a topic's ``<h1>`` headline, not its
``aria-label``. The page carries no slide HTML and never a read-aloud script. Every piece of text
it writes (title, headlines, the link's ``href``) is HTML-escaped.

This module's name contains ``htmlit``, so R1's autouse fixture leaves the real
``htmlit_deck.session_kind`` in place here (no test in this file reads a kind).
"""

import copy
import html
import json
import pathlib
import re

import pytest

from src.services import htmlit_deck
from src.services.mcp_deck_preview import MCP_RESULT_BUDGET_BYTES, build_htmlit_preview

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
FIXTURES = ["demo_example.json", "pov_example.json", "prototype_tested.json", "no_whole_say.json"]
PREVIEW_LINE = "Preview: open the full html-it deck in tellr"  # literal, from the Global Constraints
DECK_URL = "https://tellr.example/sessions/s1"

STORY = json.loads((FIX / "demo_example.json").read_text(encoding="utf-8"))

_LI = re.compile(r"<li\b[^>]*>(.*?)</li>", re.S | re.I)
# An ``&`` that does not start a character reference: unescaped text.
_BARE_AMP = re.compile(r"&(?!(?:[A-Za-z][A-Za-z0-9]*|#[0-9]+|#[xX][0-9A-Fa-f]+);)")


def _load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _items(preview_html):
    """The raw inner text of every ``<li>`` in the preview, in order."""
    return _LI.findall(preview_html)


def _assert_escaped_text(raw):
    """``raw`` is HTML text with nothing a browser would read as markup."""
    assert "<" not in raw and ">" not in raw, raw
    assert not _BARE_AMP.search(raw), raw


# --- the brief's two tests, on the headline parse ---------------------------------


def test_the_preview_lists_the_topics_in_order_and_links_the_deck():
    deck_html = htmlit_deck.render(STORY, "deck.html")
    preview = build_htmlit_preview(deck_html, title=STORY["title"], deck_url=DECK_URL)
    labels = [t.label for t in htmlit_deck.topics_from_deck(deck_html)]
    assert labels == [t.label for t in htmlit_deck.topics(STORY)]
    # The headline, not the aria-label: the title topic's aria-label is "Title".
    assert labels[0] == "From a readmission spike to a plan"

    items = _items(preview.html)
    assert len(items) == len(labels)  # exactly one <li> per topic
    assert [html.unescape(item) for item in items] == labels  # in order, nothing else
    for item in items:
        _assert_escaped_text(item)
    assert PREVIEW_LINE in preview.html
    assert f'href="{DECK_URL}"' in preview.html
    assert preview.slides_shown == preview.slides_total == len(labels)
    assert preview.images_hidden == 0
    assert preview.as_payload()["included"] is True
    assert len(preview.html.encode("utf-8")) < MCP_RESULT_BUDGET_BYTES


def test_the_preview_never_carries_a_script():
    deck_html = htmlit_deck.render(STORY, "deck.html")
    preview = build_htmlit_preview(deck_html, title=STORY["title"], deck_url="https://x")
    scripts = [s for t in htmlit_deck.topics(STORY) for s in (t.whole_say, t.settled_say) if s]
    assert scripts  # the fixture has scripts, so the check below is not vacuous
    readable = html.unescape(preview.html)
    for script in scripts:
        assert script not in preview.html
        assert html.escape(script) not in preview.html
        assert script not in readable
        assert script not in preview.note


# --- the same, on every fixture story ---------------------------------------------


@pytest.mark.parametrize("name", FIXTURES)
def test_every_fixture_story_previews_as_its_topic_headlines(name):
    story = _load(name)
    deck_html = htmlit_deck.render(story, "deck.html")
    preview = build_htmlit_preview(deck_html, title=story["title"], deck_url=DECK_URL)
    labels = [t.label for t in htmlit_deck.topics(story)]
    assert len(labels) >= 2

    items = _items(preview.html)
    assert [html.unescape(item) for item in items] == labels
    assert preview.slides_shown == preview.slides_total == len(labels) == htmlit_deck.topic_count(story)
    assert preview.images_hidden == 0
    assert PREVIEW_LINE in preview.html
    assert html.escape(story["title"]) in preview.html or story["title"] in preview.html
    assert len(preview.html.encode("utf-8")) < MCP_RESULT_BUDGET_BYTES

    readable = html.unescape(preview.html)
    for topic in htmlit_deck.topics(story):
        for script in (topic.whole_say, topic.settled_say):
            if script:
                assert script not in readable


@pytest.mark.parametrize("name", FIXTURES)
def test_the_preview_carries_no_slide_html(name):
    """Title, list, link: none of the deck's own markup, attributes or code."""
    story = _load(name)
    preview = build_htmlit_preview(
        htmlit_deck.render(story, "deck.html"), title=story["title"], deck_url=DECK_URL
    )
    lowered = preview.html.lower()
    for marker in ("<section", "<script", "data-slide-id", "data-whole-say", "data-settled-say",
                   "<svg", "<img", "<style"):
        assert marker not in lowered, marker


# --- escaping: markup in a headline, the title, or the link -----------------------


def test_markup_in_a_headline_and_the_title_is_escaped_never_raw():
    story = copy.deepcopy(STORY)
    story["deck"]["title_lead"] = 'Fish & "chips" <script>alert(1)</script>'
    title = 'Q3 & <b>bold</b> "plan" <script>alert(2)</script>'
    story["title"] = title
    deck_html = htmlit_deck.render(story, "deck.html")
    labels = [t.label for t in htmlit_deck.topics_from_deck(deck_html)]
    assert labels[0] == 'Fish & "chips" <script>alert(1)</script> to a plan'  # the kit escapes, the parse unescapes

    preview = build_htmlit_preview(deck_html, title=title, deck_url=DECK_URL)
    lowered = preview.html.lower()
    assert "<script" not in lowered
    assert "<b>" not in lowered
    items = _items(preview.html)
    assert [html.unescape(item) for item in items] == labels
    for item in items:
        _assert_escaped_text(item)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in items[0]
    readable = html.unescape(preview.html)
    assert title in readable  # the title is shown, as text
    assert "&lt;b&gt;bold&lt;/b&gt;" in preview.html


def test_the_link_href_is_attribute_escaped():
    url = 'https://tellr.example/s?a=1&b="><script>alert(3)</script>'
    preview = build_htmlit_preview(htmlit_deck.render(STORY, "deck.html"), title="T", deck_url=url)
    assert f'href="{html.escape(url, quote=True)}"' in preview.html
    assert "<script" not in preview.html.lower()
    assert url not in preview.html


def test_the_topics_come_from_the_headline_parse_not_the_aria_label():
    """A hand-built deck: one topic with an ``<h1>`` that differs from its aria-label, one with
    no ``<h1>`` (aria-label), one with neither (id), and a section that is not a topic."""
    deck_html = (
        '<html><body>'
        '<section class="slide" data-slide-id="one" aria-label="Section one">'
        '<header class="hd"><h1>Headline &amp; <span class="g">more</span></h1></header></section>'
        '<section class="slide" data-slide-id="two" aria-label="Only an aria-label"><p>x</p></section>'
        '<section class="slide" data-slide-id="three"><p>y</p></section>'
        '<section class="other"><h1>Not a topic</h1></section>'
        '</body></html>'
    )
    expected = [t.label for t in htmlit_deck.topics_from_deck(deck_html)]
    assert expected == ["Headline & more", "Only an aria-label", "three"]

    preview = build_htmlit_preview(deck_html, title="Hand-built", deck_url=DECK_URL)
    assert [html.unescape(item) for item in _items(preview.html)] == expected
    assert "Section one" not in preview.html
    assert "Not a topic" not in preview.html
    assert preview.slides_shown == preview.slides_total == 3


def test_a_missing_title_still_previews():
    preview = build_htmlit_preview(htmlit_deck.render(STORY, "deck.html"), title=None, deck_url=DECK_URL)
    assert "None" not in preview.html
    assert PREVIEW_LINE in preview.html
    assert len(_items(preview.html)) == htmlit_deck.topic_count(STORY)
