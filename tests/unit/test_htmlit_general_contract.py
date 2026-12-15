"""Contract tests that freeze the Databricks preset deck path.

The goldens below were computed at base commit dcde4fcf, before any general-deck change. A change to the
renderer, the kit, or ``build_prompt`` that moves a byte must fail here and be a deliberate decision.
"""

import hashlib
import json

import pytest

from src.services import htmlit_deck

POV_DECK_SHA256 = "90ac6cb5d4ba4c1b4870ed10bcc8ad9bc732e720fd2cd4092c90637e9549af6d"
DEMO_DECK_SHA256 = "0138cd8838015f69c67341847037a2fa07c5f22d8c3b52048a86305ebf499607"
WRITER_PROMPT_SHA256 = "629fc9309d5a512d5e4585af3afe049fc35a8d17872b5bcd2481292e1b34c66e"

PAYLOAD = {
    "request": "Brief for a quarterly review.",
    "outline": "1. Intro\n2. Results",
    "data": "Revenue 10",
    "architect_message": "Keep it short.",
    "changes": None,
    "current_story": None,
}


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _example(folder, name):
    path = htmlit_deck.KIT / "examples" / folder / name
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


@pytest.fixture(scope="module")
def pov():
    return _example("pov-package", "pov_story.json")


@pytest.fixture(scope="module")
def demo():
    return _example("demo-package", "demo_story.json")


def test_pov_deck_bytes_are_frozen(pov):
    assert _sha(htmlit_deck.render(pov, "deck.html")) == POV_DECK_SHA256


def test_demo_deck_bytes_are_frozen(demo):
    assert _sha(htmlit_deck.render(demo, "deck.html")) == DEMO_DECK_SHA256


def test_writer_prompt_is_frozen():
    assert _sha(htmlit_deck.build_prompt(dict(PAYLOAD))) == WRITER_PROMPT_SHA256


def test_both_fixtures_pass_check_story(pov, demo):
    assert htmlit_deck.check_story(pov).ok is True
    assert htmlit_deck.check_story(demo).ok is True


@pytest.mark.parametrize("which", ["pov", "demo"])
def test_readers_work_on_a_built_preset_deck(which, pov, demo):
    story = pov if which == "pov" else demo
    deck_html = htmlit_deck.render(story, "deck.html")
    topics = htmlit_deck.topics_from_deck(deck_html)
    assert topics
    found = htmlit_deck.lines(story)
    assert isinstance(found, dict)
    # whole_topic_lines is a no-op on empty input, so feed it a line and read it back.
    probe = {topics[0].id: "x"}
    assert htmlit_deck.whole_topic_lines(deck_html, probe)
    documents = htmlit_deck.export_documents(story)
    assert documents
    assert all(d["html"] for d in documents)
    assert "<html" in htmlit_deck.single_file_html(story)


def test_a_general_four_topic_story_passes_check_story():
    """A general story with no ids and no mode passes check_story through the general path (T8b), with no gaps."""
    story = {
        "title": "Quarterly review",
        "topics": [
            {"kind": "title", "title": "Quarterly review", "subtitle": "Q3"},
            {"kind": "points", "title": "Highlights", "points": ["Revenue grew", "Costs held"]},
            {"kind": "figures", "title": "Numbers", "figures": [{"label": "Revenue", "value": "10"}]},
            {"kind": "end"},
        ],
    }
    checked = htmlit_deck.check_story(story)
    assert (checked.errors, checked.gaps) == ([], [])
    assert checked.ok is True
