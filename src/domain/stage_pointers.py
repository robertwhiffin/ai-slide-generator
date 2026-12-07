"""What the user pointed at on the stage, found again on the slide's stored HTML.

Ask Tellr (spec §6): the user points at parts of the slide on the stage, and the
browser names each part by its PATH and its TAG.  The builder edits the slide
from its stored HTML, so this module finds the same elements in that HTML, marks
them for the builder, and takes the marks out of what the builder answers.  It is
pure: no I/O and no state.

The path
--------
A path is the dot-joined, 0-based **element**-child indices from ``<body>``
(``"0.1.3"``), after the browser's
``new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html')``.
The server parses the same string with html5lib, the spec parser whose tree
matches the browser's (an implied ``<tbody>``, a ``<p>`` closed by a ``<div>``, a
leading ``<style>`` kept in the body, foster parenting).  lxml and html.parser
build other trees, so the builder is named here, as ``"html5lib"``, and nowhere
else.  Text and comment nodes are not counted.  ``tests/fixtures/pointer_paths.json``
pins the parity, and the frontend's path code is tested against the same file.

Each step is read with ``int()`` once it is all decimal digits: the request
schema's ``\\d`` admits non-ASCII digits and leading zeros, so path strings are
never compared.  A path that is empty, malformed or out of range names nothing
(``None``); it never raises, and ``-1`` is never Python's last child.

The mark
--------
:func:`mark_pointed_elements` puts ``data-tellr-pointed=""`` (``POINTED_ATTR``) on
exactly the pointed elements and returns the body's inner HTML as html5lib
serialises it.  That normalises markup (an implied ``tbody``, quoting, entity
spelling), so its output equals the input as a parsed tree, not as bytes.  Any
pointer whose path is gone, or whose element now has another tag, makes the
whole call ``None``: the slide changed since the user pointed, and the caller
edits the whole slide instead.

:func:`strip_pointer_marks` takes every mark out of HTML without parsing it:
attribute syntax only, inside start tags, every other byte kept.  So a builder
answer whose marks are stripped is exactly what it answered otherwise.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from bs4 import BeautifulSoup, NavigableString, Tag
from bs4.dammit import EntitySubstitution
from bs4.formatter import HTMLFormatter

#: The attribute that marks a pointed element in the builder's ``current_html``.
POINTED_ATTR = "data-tellr-pointed"

#: Parsed after this prefix, as the browser parses it: no quirks mode, and a
#: leading ``<style>`` or ``<meta>`` stays in the body instead of going to the head.
_BODY_CONTEXT = "<!DOCTYPE html><body>"

#: The tree builder bs4 loads BY NAME.  No import of html5lib appears anywhere, so
#: ``tests/unit/test_app_wheel_dependencies.py`` pins its declaration statically.
_PARSER = "html5lib"

#: bs4's ``"minimal"`` formatter, except that the text of EVERY raw-text element is
#: written verbatim, as the HTML fragment serialisation algorithm writes it, not
#: only a script's and a style sheet's: an ``&`` escaped inside an ``<xmp>`` or an
#: ``<iframe>`` would be read back as the text ``&amp;``.
_FORMATTER = HTMLFormatter(
    entity_substitution=EntitySubstitution.substitute_xml,
    cdata_containing_tags={"script", "style", "xmp", "iframe", "noembed", "noframes", "plaintext"},
)

#: Elements whose first newline the parser drops ("in body"), so the
#: serialisation puts one back where the text starts with another.
_LEADING_NEWLINE_DROPPED = frozenset({"pre", "textarea", "listing"})


@dataclass(frozen=True)
class StagePointer:
    """One element the user pointed at: where it is, and what it is."""

    path: str
    tag: str


def parse_slide_body(html: str) -> Tag:
    """The ``<body>`` of *html* parsed in body context with html5lib.

    ``multi_valued_attributes=None`` keeps every attribute value the string the
    slide wrote, so a ``class`` with two spaces in it is serialised back with two.
    It changes no element of the tree.
    """
    return BeautifulSoup(_BODY_CONTEXT + html, _PARSER, multi_valued_attributes=None).body


def _element_children(element: Tag) -> List[Tag]:
    return [child for child in element.children if isinstance(child, Tag)]


def element_at_path(body: Optional[Tag], path: str) -> Optional[Tag]:
    """The element *path* names under *body*, or ``None``.

    Element children only.  ``None`` for an empty path, a step that is not all
    decimal digits (``""``, ``"a"``, ``"-1"``) or one past the last child; never
    raises.
    """
    if body is None or not isinstance(path, str) or not path:
        return None
    element = body
    for step in path.split("."):
        if not step.isdecimal():
            return None
        index = int(step)
        children = _element_children(element)
        if index >= len(children):
            return None
        element = children[index]
    return element


def mark_pointed_elements(html: str, pointers: Sequence[StagePointer]) -> Optional[str]:
    """Body inner HTML with POINTED_ATTR="" on each pointed element; None if any path is
    missing or its tag differs.

    Any mark the slide already holds is removed first, so the result carries it on
    the pointed elements and on nothing else.  Tags are compared case-insensitively:
    the browser's tag is lowercase, and html5lib keeps SVG's camelCase names
    (``foreignObject``).  A pointer named twice marks its element once.
    """
    body = parse_slide_body(html)
    for element in body.find_all(True):
        if POINTED_ATTR in element.attrs:
            del element[POINTED_ATTR]
    targets: List[Tag] = []
    for pointer in pointers:
        element = element_at_path(body, pointer.path)
        if element is None or element.name.lower() != pointer.tag.lower():
            return None
        targets.append(element)
    for element in targets:
        element[POINTED_ATTR] = ""
    for element in body.find_all(_LEADING_NEWLINE_DROPPED):
        first = element.contents[0] if element.contents else None
        if type(first) is NavigableString and first.startswith("\n"):
            first.replace_with("\n" + first)
    return body.decode_contents(formatter=_FORMATTER)


# ---------------------------------------------------------------------------
# strip_pointer_marks: a scan of the markup, never a parse
# ---------------------------------------------------------------------------

#: HTML whitespace as the tokenizer reads it: tab, line feed, form feed, carriage
#: return and space.
_WS = "\t\n\f\r "

#: Elements whose content is text up to their own end tag (raw text and RCDATA), so a
#: mark-shaped string in a script, a style sheet or a title is left alone: each
#: one's end tag, as the tokenizer finds it.
_RAW_TEXT_END = {
    tag: re.compile(rf"</{tag}[{_WS}/>]", re.IGNORECASE | re.ASCII)
    for tag in ("script", "style", "textarea", "title", "xmp", "iframe", "noembed", "noframes")
}

#: Any spelling of the mark, as a cheap test before the scan.
_ANY_MARK = re.compile(re.escape(POINTED_ATTR), re.IGNORECASE | re.ASCII)

#: Where a comment can end: ``-->``, or the ``--!>`` the tokenizer also accepts.
_COMMENT_END = re.compile(r"--!?>")


def _is_ascii_letter(char: str) -> bool:
    return len(char) == 1 and char.isascii() and char.isalpha()


def _ascii_lower(name: str) -> Optional[str]:
    """*name* lowercased as the tokenizer does, or ``None`` if it is not ASCII."""
    return name.lower() if name.isascii() else None


def _scan_tag(html: str, start: int) -> Tuple[int, str, List[Tuple[int, int]]]:
    """Scan the tag whose name starts at ``html[start]``, as the tokenizer does.

    Returns where the tag ends, its name, and the ``(from, to)`` span of each mark
    attribute: the whitespace before it, its name, and ``=`` with its value when
    it has one.  Quoted values are skipped whole, so a ``>`` or a mark-shaped
    string inside another attribute's value is not markup.

    The whitespace before a mark stays when taking it would join the mark's two
    neighbours into one token: a mark followed straight by a character that is
    not whitespace or ``>`` (``<p data-tellr-pointed=""class="x">`` must not become
    the tag ``pclass="x"``), or by ``/`` after an unquoted value
    (``<img src=a.png data-tellr-pointed/>`` must not give ``src`` the value
    ``a.png/``).
    """
    n = len(html)
    j = start
    while j < n and html[j] not in _WS and html[j] not in "/>":
        j += 1
    name = html[start:j]
    marks: List[Tuple[int, int]] = []
    # Whether the last attribute kept before this point ended in an unquoted value.
    after_unquoted = False
    while j < n:
        char = html[j]
        if char == ">":
            return j + 1, name, marks
        if char in _WS or char == "/":
            j += 1
            continue
        name_start = j
        j += 1  # the first character is the name's, even an "="
        while j < n and html[j] not in _WS and html[j] not in "/>=":
            j += 1
        attribute = html[name_start:j]
        end = j
        unquoted = False
        k = j
        while k < n and html[k] in _WS:
            k += 1
        if k < n and html[k] == "=":
            k += 1
            while k < n and html[k] in _WS:
                k += 1
            if k < n and html[k] in "\"'":
                close = html.find(html[k], k + 1)
                k = n if close == -1 else close + 1
            else:
                while k < n and html[k] not in _WS and html[k] != ">":
                    k += 1
                unquoted = True
            end = j = k
        if _ascii_lower(attribute) == POINTED_ATTR:
            lead = name_start
            following = html[end : end + 1]
            joins = (
                following != ""
                and following not in _WS
                and following != ">"
                and (following != "/" or after_unquoted)
            )
            if not joins:
                while lead > start and html[lead - 1] in _WS:
                    lead -= 1
            marks.append((lead, end))
        else:
            after_unquoted = unquoted
    return n, name, marks


def strip_pointer_marks(html: str) -> str:
    """Removes every POINTED_ATTR attribute (attribute syntax only); the rest is byte-identical.

    Only inside start tags: the attribute goes with the whitespace before it, in
    any case and every value form (bare, ``=""``, ``="x"``, ``='x'``, ``=x``),
    unless taking that whitespace would join its neighbours (:func:`_scan_tag`).  Text,
    comments, end tags and the content of raw-text elements are not markup, so a
    mention of the mark there stays, as does an attribute whose name only starts
    with it (``data-tellr-pointed-by``).
    """
    if not _ANY_MARK.search(html):
        return html
    n = len(html)
    pieces: List[str] = []
    copied = 0
    i = 0
    while i < n:
        lt = html.find("<", i)
        if lt == -1:
            break
        after = html[lt + 1 : lt + 2]
        if _is_ascii_letter(after):
            i, name, marks = _scan_tag(html, lt + 1)
            for mark_start, mark_end in marks:
                pieces.append(html[copied:mark_start])
                copied = mark_end
            tag = _ascii_lower(name)
            if tag == "plaintext":
                break
            if tag in _RAW_TEXT_END:
                # On to its end tag, which the next round scans as an end tag.
                found = _RAW_TEXT_END[tag].search(html, i)
                i = n if found is None else found.start()
        elif html.startswith("<!--", lt):
            if html.startswith("<!-->", lt) or html.startswith("<!--->", lt):
                i = html.index(">", lt) + 1
            else:
                found = _COMMENT_END.search(html, lt + 4)
                i = n if found is None else found.end()
        elif after == "/" and _is_ascii_letter(html[lt + 2 : lt + 3]):
            i, _, _ = _scan_tag(html, lt + 2)  # an end tag: its attributes are ignored
        elif after in ("!", "?", "/"):
            close = html.find(">", lt + 2)
            i = n if close == -1 else close + 1
        else:
            i = lt + 1
    pieces.append(html[copied:])
    return "".join(pieces)
