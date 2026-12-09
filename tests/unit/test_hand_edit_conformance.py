"""Conformance: the hand-edit constants the graph reads are the ones the stage writes.

``frontend/src/services/handLayout.ts`` writes ``data-tellr-hand`` /
``data-tellr-hand-made`` into a slide's stored HTML and declares the prefix a
finding about a hand edit starts with; ``src/domain/hand_edits.py`` reads them back
to keep such findings from the fixer and to guard the fixer's output (spec §7,
Task 10).  There is no runtime bridge between the two declarations, so a rename on
one side would silently turn the guard off.  The TS side is read with a regex in
the style of ``test_finding_conformance.py``: a reader that fails loudly when a
constant is absent, so a renamed or deleted constant can never make an equality
vacuous.

The Python module is imported inside each test, so each pin reports on its own.
"""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parents[2]
HAND_LAYOUT_TS = REPO_ROOT / "frontend" / "src" / "services" / "handLayout.ts"


def _python():
    return importlib.import_module("src.domain.hand_edits")


def _ts_source() -> str:
    assert HAND_LAYOUT_TS.is_file(), f"{HAND_LAYOUT_TS} is missing"
    return HAND_LAYOUT_TS.read_text()


def _decode_ts_string_body(body: str) -> str:
    """Decode the body of a quoted TS string literal (``\\n``, ``\\"``, ``\\'``)."""
    return json.loads('"' + body.replace("\\'", "'") + '"')


def _ts_string_constant(name: str) -> str:
    """The value of ``export const NAME[: string] = '...';`` in handLayout.ts.

    Fails loudly (never ``None``) when the constant is absent.
    """
    m = re.search(
        rf"export const {name}(?:\s*:\s*string)?\s*=\s*(['\"])(.*?)\1\s*;",
        _ts_source(),
    )
    assert m, f"export const {name} = '...'; not found in {HAND_LAYOUT_TS}"
    return _decode_ts_string_body(m.group(2))


def _ts_string_array(name: str) -> list[str]:
    """The items of ``export const NAME[: T] = [ 'a', 'b', ... ];`` in handLayout.ts.

    Every item must be a plain string literal: anything else (a spread, an
    identifier, a comment) fails loudly rather than being skipped, because a
    skipped item would make the ordered comparison below silently shorter.
    """
    m = re.search(
        rf"export const {name}\b[^=]*=\s*\[(.*?)\]\s*;", _ts_source(), re.DOTALL
    )
    assert m, f"export const {name} = [...]; not found in {HAND_LAYOUT_TS}"
    items = []
    for raw in m.group(1).split(","):
        entry = raw.strip()
        if not entry:
            continue
        literal = re.fullmatch(r"(['\"])(.*)\1", entry, re.DOTALL)
        assert literal, (
            f"{name} in {HAND_LAYOUT_TS} holds {entry!r}, which is not a string "
            f"literal; the Python mirror cannot be checked against it"
        )
        items.append(_decode_ts_string_body(literal.group(2)))
    assert items, f"{name} in {HAND_LAYOUT_TS} is empty"
    return items


def test_the_reader_fails_loudly_on_a_constant_the_file_does_not_export():
    with pytest.raises(AssertionError, match="NO_SUCH_HAND_CONSTANT"):
        _ts_string_constant("NO_SUCH_HAND_CONSTANT")
    with pytest.raises(AssertionError, match="NO_SUCH_HAND_LIST"):
        _ts_string_array("NO_SUCH_HAND_LIST")


def test_hand_attr_is_the_same_on_both_sides():
    assert _python().HAND_ATTR == _ts_string_constant("HAND_ATTR")


def test_hand_made_attr_is_the_same_on_both_sides():
    assert _python().HAND_MADE_ATTR == _ts_string_constant("HAND_MADE_ATTR")


def test_hand_edit_prefix_is_the_same_on_both_sides():
    assert _python().HAND_EDIT_PREFIX == _ts_string_constant("HAND_EDIT_PREFIX")


def test_hand_properties_are_the_same_names_in_the_same_order():
    python = _python().HAND_PROPERTIES

    assert isinstance(python, tuple)
    assert list(python) == _ts_string_array("HAND_PROPERTIES")
    assert len(set(python)) == len(python)
