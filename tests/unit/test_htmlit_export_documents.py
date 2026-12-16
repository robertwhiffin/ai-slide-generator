"""The html-it editable export's topic documents (``htmlit_deck.export_documents``).

One document per topic, each the whole deck opened on that topic settled: the hash names the topic's settled
state, the kit's capture class is on <html>, the deck's chrome is hidden, and the canvas is zoomed from the kit's
1360x765 to the sidecar's 1280x720 slide. Each document's notes are the presenter's script for the topic, with a
person's saved lines in place of the deck's own. No browser and no network: the kit only builds the story.
"""

from __future__ import annotations

import copy
import json
import pathlib
import re

import pytest

from src.services import htmlit_deck

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())


def _story(**deck_extra):
    story = copy.deepcopy(DEMO)
    story.setdefault("deck", {}).update(deck_extra)
    return story


def _head(doc: str) -> str:
    return doc[: doc.index("</head>")]


def test_one_document_per_topic_in_deck_order() -> None:
    docs = htmlit_deck.export_documents(DEMO)
    assert len(docs) == htmlit_deck.topic_count(DEMO)
    assert len(docs) == 10


def test_each_document_opens_on_its_own_topic_settled() -> None:
    docs = htmlit_deck.export_documents(DEMO)
    for doc, topic in zip(docs, htmlit_deck.topics(DEMO)):
        assert f'"#{topic.id}/settled"' in _head(doc["html"])
        assert "replaceState" in _head(doc["html"])


def test_each_document_carries_the_kit_capture_class_in_its_head() -> None:
    for doc in htmlit_deck.export_documents(DEMO):
        assert "document.documentElement.classList.add('htmlit-capture')" in _head(doc["html"])


def test_the_chrome_the_kit_export_hides_is_hidden() -> None:
    doc = htmlit_deck.export_documents(DEMO)[0]["html"]
    # Read only the block the export injects at the top of <head>: the kit's own print styles also hide these
    # selectors with display:none!important, so a search of the whole head would pass with the export's rule gone.
    start = doc.index("<head>") + len("<head>")
    injected = doc[start : doc.index("</style>", start)]
    hidden = {
        sel.strip()
        for rule in re.findall(r"([^{}<>]+)\{display:none!important\}", injected)
        for sel in rule.split(",")
    }
    for selector in (".toolbar", ".rail", ".dots", ".hint", ".notes", ".captionbar", ".edit-panel"):
        assert selector in hidden, selector


def test_the_canvas_is_zoomed_to_the_sidecar_slide_size() -> None:
    head = _head(htmlit_deck.export_documents(DEMO)[0]["html"])
    assert "width:1280px!important;height:720px!important" in head
    assert "width:1360px!important;height:765px!important" in head
    assert f"zoom:{1280 / 1360!r}!important" in head
    assert "left:0!important;top:0!important" in head


def test_a_saved_line_is_applied_to_the_deck_and_read_as_the_notes() -> None:
    story = _story(lines={"title/settled": "Our own opening line."})
    docs = htmlit_deck.export_documents(story)
    assert docs[0]["notes"].startswith("Our own opening line.")
    assert 'id="tellr-lines"' in docs[0]["html"]


def test_a_saved_settled_line_replaces_the_settled_script_the_export_reads() -> None:
    story = _story(lines={"big-picture/settled": "Saved settled script."})
    docs = htmlit_deck.export_documents(story)
    assert docs[1]["notes"].startswith("Saved settled script.")


def test_a_topic_with_no_settled_script_reads_its_whole_slide_script(monkeypatch: pytest.MonkeyPatch) -> None:
    real = htmlit_deck.render(DEMO, "deck.html")
    bare = re.sub(r' data-settled-(?:say|caption)="[^"]*"', "", real)
    monkeypatch.setattr(htmlit_deck, "render", lambda story, which: bare)
    whole = htmlit_deck.topics(DEMO)[1].whole_say
    assert whole
    assert htmlit_deck.export_documents(DEMO)[1]["notes"].startswith(whole)


def test_notes_carry_the_notes_block_as_plain_text() -> None:
    docs = htmlit_deck.export_documents(DEMO)
    assert "Open outside in" in docs[1]["notes"]
    assert "<" not in docs[1]["notes"] and ">" not in docs[1]["notes"]


def test_a_saved_line_cannot_break_out_of_the_head_script() -> None:
    hostile = "</script><script>alert(1)</script>"
    story = _story(lines={"title/settled": hostile})
    doc = htmlit_deck.export_documents(story)[0]["html"]
    assert hostile not in doc
    assert "</script><script>alert" not in doc
    assert htmlit_deck.export_documents(story)[0]["notes"].startswith(hostile)


def test_a_topic_id_that_is_not_plain_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    real = htmlit_deck.render(DEMO, "deck.html")
    hostile = real.replace('data-slide-id="title"', 'data-slide-id="x&quot;&gt;evil"', 1)
    monkeypatch.setattr(htmlit_deck, "render", lambda story, which: hostile)
    with pytest.raises(ValueError, match="not a plain id"):
        htmlit_deck.export_documents(DEMO)


def test_a_deck_with_no_topics_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(htmlit_deck, "render", lambda story, which: "<html><head></head><body></body></html>")
    with pytest.raises(ValueError, match="no topics"):
        htmlit_deck.export_documents(DEMO)


def test_on_a_whole_topic_the_notes_read_the_whole_slide_line_as_the_deck_does() -> None:
    """Integration (17a x 17b): a person's /settled and /whole lines saved apart under On; with builds Off every topic
    shows whole, so the deck reads the /whole line in both states (17b's whole_topic_lines) and so must the export."""
    story = _story(builds_level="off", lines={"big-picture/settled": "SETTLED-LINE", "big-picture/whole": "WHOLE-LINE"})
    deck_lines = htmlit_deck.whole_topic_lines(htmlit_deck.render(story, "deck.html"), htmlit_deck.lines(story))
    assert deck_lines["big-picture/settled"] == "WHOLE-LINE"
    docs = htmlit_deck.export_documents(story)
    assert docs[1]["notes"].startswith("WHOLE-LINE")
    assert "SETTLED-LINE" not in docs[1]["notes"]


def test_on_a_topic_that_builds_the_notes_still_read_the_settled_line() -> None:
    """The same two lines under On: big-picture builds, so the settled line is the one the export reads."""
    story = _story(builds_level="on", lines={"big-picture/settled": "SETTLED-LINE", "big-picture/whole": "WHOLE-LINE"})
    docs = htmlit_deck.export_documents(story)
    assert docs[1]["notes"].startswith("SETTLED-LINE")


POV = json.loads((FIX / "pov_example.json").read_text())


def test_a_saved_notes_line_on_a_preset_pov_deck_reaches_the_export_notes() -> None:
    """Final review M-d, ruling M6: a saved ``<tid>/notes`` line replaces the topic's notes in the export, on a
    preset deck too, as the deck and bake_lines show it."""
    tid = htmlit_deck.topics(POV)[1].id
    own = "Our own talk track for this slide."
    before = htmlit_deck.export_documents(POV)[1]["notes"]
    assert "Open outside in" in before and own not in before
    story = copy.deepcopy(POV)
    story.setdefault("deck", {})["lines"] = {f"{tid}/notes": own}
    notes = htmlit_deck.export_documents(story)[1]["notes"]
    assert notes.endswith(own)
    assert "Open outside in" not in notes
