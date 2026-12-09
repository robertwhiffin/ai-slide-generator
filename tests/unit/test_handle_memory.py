"""The handle memory's own rules: its form, its bound, and what reading it trusts.

``src.utils.handle_memory`` is what ``update_slide`` keeps at the end of a stored slide's html: the
asset handles that slide's saves dropped, written without handle syntax. These pin the module's
pure functions; ``test_update_slide_handle_memory.py`` drives them through ``update_slide`` and
``test_handle_memory_boundaries.py`` through every reader.
"""
from __future__ import annotations

from src.utils.ds_asset_utils import DS_ASSET_PLACEHOLDER_PATTERN
from src.utils.handle_memory import (
    MEMORY_LIMIT,
    handles_in,
    next_handle_memory,
    split_handle_memory,
    strip_deck_handle_memory,
    strip_handle_memory,
    with_handle_memory,
)
from src.utils.image_utils import IMAGE_PLACEHOLDER_PATTERN

SLIDE = '<div class="slide"><h1>Title</h1></div>'


def test_the_memory_is_one_trailing_comment_with_no_handle_syntax():
    out = with_handle_memory(SLIDE, ["{{image:Ab_c-1}}", "{{ds-asset:7}}"])

    assert out == SLIDE + "<!--tellr-dropped-handles image:Ab_c-1 ds-asset:7 -->"
    memory = out[len(SLIDE):]
    assert "{{" not in memory and "}}" not in memory
    assert not IMAGE_PLACEHOLDER_PATTERN.search(memory)
    assert not DS_ASSET_PLACEHOLDER_PATTERN.search(memory)


def test_nothing_remembered_writes_nothing_and_anything_but_a_handle_is_never_written():
    assert with_handle_memory(SLIDE, []) == SLIDE
    assert with_handle_memory(SLIDE, ["image:abc", "{{slide:number}}", "{{image:a b}}"]) == SLIDE


def test_split_gives_back_the_html_and_the_handles_it_wrote():
    handles = ["{{ds-asset:12}}", "{{image:x-Y_9}}"]

    assert split_handle_memory(with_handle_memory(SLIDE, handles)) == (SLIDE, handles)
    assert split_handle_memory(SLIDE) == (SLIDE, [])


def test_only_the_comment_last_in_the_html_is_the_memory():
    inside = '<div class="slide"><!--tellr-dropped-handles image:abc --></div>'

    assert split_handle_memory(inside) == ('<div class="slide"></div>', [])
    trailing_junk = SLIDE + "<!--tellr-dropped-handles image:abc --> "
    assert split_handle_memory(trailing_junk) == (SLIDE + " ", [])
    malformed = SLIDE + "<!--tellr-dropped-handles {{image:abc}} -->"
    assert split_handle_memory(malformed) == (SLIDE, [])


def test_strip_drops_every_memory_comment_and_an_unclosed_one_to_the_end():
    html = '<div class="slide"><!--tellr-dropped-handles x -->A</div><!--tellr-dropped-handles y'

    assert strip_handle_memory(html) == '<div class="slide">A</div>'
    assert strip_handle_memory(SLIDE) == SLIDE
    assert strip_handle_memory("") == ""
    assert strip_handle_memory(None) is None


def test_handles_in_lists_each_handle_once_in_document_order():
    html = (
        "<img src='{{ds-asset:3}}'><p style=\"background:url('{{image:b}}')\">"
        "{{image:a}}{{ds-asset:3}}</p>"
    )

    assert handles_in(html) == ["{{ds-asset:3}}", "{{image:b}}", "{{image:a}}"]


def test_a_save_remembers_what_it_dropped_first_and_forgets_what_the_slide_holds_again():
    memory = next_handle_memory(
        held=["{{image:a}}", "{{image:b}}"],
        remembered=["{{image:c}}", "{{image:b}}", "{{ds-asset:4}}"],
        saved_html="<div class='slide'><img src='{{image:b}}'><i>{{ds-asset:4}}</i></div>",
    )

    assert memory == ["{{image:a}}", "{{image:c}}"]


def test_the_memory_keeps_only_the_most_recently_dropped_handles():
    remembered = [f"{{{{image:old{i}}}}}" for i in range(MEMORY_LIMIT)]
    memory = next_handle_memory(held=["{{image:new}}"], remembered=remembered, saved_html=SLIDE)

    assert MEMORY_LIMIT == 50
    assert len(memory) == MEMORY_LIMIT
    assert memory[0] == "{{image:new}}"
    assert memory[-1] == f"{{{{image:old{MEMORY_LIMIT - 2}}}}}"


def test_strip_deck_drops_the_memory_from_every_slide_and_the_knitted_html():
    marked = with_handle_memory(SLIDE, ["{{image:a}}"])
    deck = {
        "slides": [{"html": marked}, {"html": SLIDE}, "not a slide"],
        "html_content": marked + marked,
    }

    assert strip_deck_handle_memory(deck) == {
        "slides": [{"html": SLIDE}, {"html": SLIDE}, "not a slide"],
        "html_content": SLIDE + SLIDE,
    }
    assert strip_deck_handle_memory(None) is None
