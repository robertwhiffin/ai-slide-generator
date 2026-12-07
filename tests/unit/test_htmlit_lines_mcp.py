"""A person's own lines (deck.lines) never reach an MCP reply, as the model's scripts never do.

The lines are written into the built deck as a JSON block, and ``get_deck`` reads that built deck for its topic
list. Neither part of the reply may carry a line.
"""
from __future__ import annotations

import pytest

from src.services import htmlit_deck
from tests.unit.test_mcp_server import (  # noqa: F401 (fixtures and helpers)
    _HTMLIT_DECK_ROW,
    _get_deck_for,
    _htmlit_kind,
    _htmlit_story,
    _loaded,
    fake_request,
    identity,
)

LINE = "A person's own line, MK-LINE-7731."
NOTE = "A person's own note, MK-NOTE-4410."


@pytest.mark.asyncio
async def test_get_deck_keeps_a_person_s_lines_out_of_both_parts(fake_request, identity):
    story = htmlit_deck.with_line(htmlit_deck.with_line(_htmlit_story(), "title/settled", LINE), "close/notes", NOTE)
    assert LINE in htmlit_deck.render(story, "deck.html"), "the built deck carries the line"
    with _htmlit_kind(loaded=_loaded(story)):
        result = await _get_deck_for(fake_request, identity, _HTMLIT_DECK_ROW)
    for part in result.to_content():
        assert "MK-LINE-7731" not in part.text and "MK-NOTE-4410" not in part.text
        assert "tellr-lines" not in part.text
