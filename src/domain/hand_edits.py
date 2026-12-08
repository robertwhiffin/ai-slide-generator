"""Hand edits as the graph reads them from a slide's stored HTML (spec §7).

The stage marks what the user did by hand (``frontend/src/services/handLayout.ts``,
which declares the same four constants; ``tests/unit/test_hand_edit_conformance.py``
pins them equal):

* ``data-tellr-hand`` (``HAND_ATTR``) lists, space-separated, the inline-style
  properties the user set on that element.
* ``data-tellr-hand-made`` (``HAND_MADE_ATTR``) marks an element the user made
  (``text``, ``box``, ``copy`` or ``spacer``).  Its whole subtree is the user's.

Hand edits are untouchable but the reviewers may still talk about them: a finding
whose message starts with ``HAND_EDIT_PREFIX`` goes to the feedback drawer only
(:func:`is_hand_edit_finding`), and a fixer candidate that changed any hand edit
is discarded (:func:`keeps_hand_edits`).  "Changed" is decided on
:func:`hand_edit_signature`, which reduces a slide to exactly its hand edits, so a
fix that rewrites everything around them still counts as keeping them.

The style text is read as ``setHandStyles`` writes it (the read side only): split
on ``;`` outside parentheses and quotes, no escape or comment handling, and no
value is ever validated, since a spacer's ``0px`` is outside the stage's own range
by design.

Pure: no I/O and no state.  The tree walks are iterative, because a slide nested
thousands of elements deep parses fine and must not overflow the stack here.
"""

from __future__ import annotations

import json
import re

from bs4 import Comment, Tag

from src.domain.finding import Finding
from src.domain.stage_pointers import parse_slide_body

#: Lists the inline-style properties the user set on an element.
HAND_ATTR = "data-tellr-hand"
#: Marks an element the user made; its whole subtree is the user's.
HAND_MADE_ATTR = "data-tellr-hand-made"
#: How a finding about a hand edit starts.  Exact and case-sensitive.
HAND_EDIT_PREFIX = "Hand edit: "
#: Every property a hand edit may set, in the order the stage writes them.
HAND_PROPERTIES: tuple[str, ...] = (
    "translate",
    "width",
    "height",
    "margin-right",
    "margin-bottom",
    "flex",
    "max-width",
    "background-color",
    "border-color",
    "border-width",
    "border-style",
    "position",
    "left",
    "top",
    "z-index",
    "isolation",
)

#: HTML's ASCII whitespace.  ``str.split()`` and ``str.lower()`` reach beyond ASCII.
_ASCII_WHITESPACE = "\t\n\f\r "
_WHITESPACE_RUN = re.compile(r"[\t\n\f\r ]+")
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

#: Closes an element in the iterative subtree walk.
_CLOSE = object()


def is_hand_edit_message(message: str) -> bool:
    """True when *message* starts with ``HAND_EDIT_PREFIX``, exactly; never for a non-string."""
    return isinstance(message, str) and message.startswith(HAND_EDIT_PREFIX)


def is_hand_edit_finding(finding: Finding) -> bool:
    """True when *finding* is about a hand edit, which only its message says."""
    return is_hand_edit_message(finding.message)


def keeps_hand_edits(original_html: str, candidate_html: str) -> bool:
    """True when *candidate_html* holds exactly the hand edits *original_html* holds.

    So a candidate that adds a hand edit to a slide is not kept either: the fixer
    may not invent one.
    """
    return hand_edit_signature(original_html) == hand_edit_signature(candidate_html)


def hand_edit_signature(html: str) -> tuple[str, ...]:
    """*html*'s hand edits, one entry per element that holds one, in document order.

    A ``HAND_ATTR`` element's entry is its tag and, for each name its marker lists,
    the value its style gives that property (or "absent"); nothing else about it
    counts.  A ``HAND_MADE_ATTR`` element's entry is its whole canonical subtree,
    and its descendants give none of their own.  ``()`` for a slide with no hand
    edit.  Entries are compared, never parsed; their format is not an interface.
    Never raises on a string.
    """
    if not html:
        return ()
    entries = []
    # The body is the slide's container, not a slide element: the stage never marks it.
    stack = [iter(parse_slide_body(html).contents)]
    while stack:
        node = next(stack[-1], None)
        if node is None:
            stack.pop()
            continue
        if not isinstance(node, Tag):
            continue
        if HAND_MADE_ATTR in node.attrs:
            entries.append(_hand_made_entry(node))
            continue
        if HAND_ATTR in node.attrs:
            entries.append(_hand_marked_entry(node))
        stack.append(iter(node.contents))
    return tuple(entries)


def _hand_marked_entry(element: Tag) -> str:
    names = sorted({name for name in _WHITESPACE_RUN.split(element.get(HAND_ATTR) or "") if name})
    declared = _declarations(element.get("style") or "")
    # JSON keeps it injective; ``None`` is "absent", which no declared value equals.
    pairs = [[name, declared.get(name.translate(_ASCII_LOWER))] for name in names]
    return "hand:" + json.dumps([element.name, pairs])


def _declarations(style: str) -> dict[str, str]:
    """Each property's normalised value in *style*; the last declaration wins."""
    declared: dict[str, str] = {}
    for piece in _split_declarations(style):
        name, colon, value = piece.partition(":")
        if not colon:
            continue
        declared[name.strip().translate(_ASCII_LOWER)] = (
            _WHITESPACE_RUN.sub(" ", value).strip(" ").translate(_ASCII_LOWER)
        )
    return declared


def _split_declarations(style: str) -> list[str]:
    """*style* split on ``;`` outside parentheses and quotes, as handLayout.ts splits it."""
    pieces = []
    start = 0
    depth = 0
    quote = None
    for index, char in enumerate(style):
        if quote is not None:
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == ";" and depth == 0:
            pieces.append(style[start:index])
            start = index + 1
    pieces.append(style[start:])
    trimmed = (piece.strip() for piece in pieces)
    return [piece for piece in trimmed if piece]


def _hand_made_entry(root: Tag) -> str:
    """*root*'s subtree as a flat JSON token list: open, text and close tokens.

    Attributes sorted by name, their values' whitespace runs collapsed and trimmed;
    comments dropped and the text either side of one joined, as if it were never
    there; text whitespace runs collapsed (not trimmed); whitespace-only text
    dropped.  JSON escaping means text can never spell markup.
    """
    tokens = []
    text = []

    def flush_text() -> None:
        if text:
            joined = _WHITESPACE_RUN.sub(" ", "".join(text))
            text.clear()
            if joined.strip(_ASCII_WHITESPACE):
                tokens.append(json.dumps(["text", joined]))

    stack = [root]
    while stack:
        node = stack.pop()
        if node is _CLOSE:
            flush_text()
            tokens.append('["close"]')
        elif isinstance(node, Tag):
            flush_text()
            attributes = sorted(
                [name, _WHITESPACE_RUN.sub(" ", value).strip(" ")]
                for name, value in node.attrs.items()
            )
            tokens.append(json.dumps(["open", node.name, attributes]))
            stack.append(_CLOSE)
            stack.extend(reversed(node.contents))
        elif not isinstance(node, Comment):
            text.append(str(node))
    return "made:[" + ",".join(tokens) + "]"
