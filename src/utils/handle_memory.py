"""The asset handles a slide's saves dropped, remembered with the slide, on the server only.

The browser edits a slide as ``GET .../slides`` serves it, every ``{{image:ID}}`` and
``{{ds-asset:ID}}`` handle resolved to a ``data:`` URI, and the stage's undo history holds that
form too. ``ChatService.update_slide`` turns a URI back into a handle only when a candidate handle
resolves to exactly that URI. A save that drops a slide's last reference to a handle (a hand
delete of an image, of a card holding one, or of a design-system logo) would leave nothing to map
a later save's URI back to, so an undo of the delete would store the base64 for good. So each save
remembers the handles it dropped, and the next save of that slide uses them as candidates too.

The memory rides at the very end of the stored slide's html, as one comment only the server writes::

    <!--tellr-dropped-handles image:<token> ds-asset:<id> -->

* It holds no handle syntax (no braces), so no substitution resolves it into base64 and no image
  gate counts it as a reference.
* Being part of the html, it goes wherever the slide goes (the rows, the deck cache, save points,
  a restore, a reorder, a duplicated slide) with no field of its own. ``compute_slide_hash``
  drops comments, so verification never sees it.
* It never leaves the server: every reader boundary drops it from its outgoing copy
  (:func:`strip_deck_handle_memory`, :func:`strip_handle_memory`), so a reader receives a slide
  byte for byte as it would without it. A save drops any memory the html it receives carries
  before it writes its own, so a client cannot name candidates.
* It holds at most :data:`MEMORY_LIMIT` handles, the most recently dropped first, and a handle
  leaves it once the slide holds it again.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from src.utils.ds_asset_utils import DS_ASSET_PLACEHOLDER_PATTERN
from src.utils.image_utils import IMAGE_PLACEHOLDER_PATTERN

#: How many dropped handles a slide remembers.
MEMORY_LIMIT = 50

_PREFIX = "<!--tellr-dropped-handles"
_TOKEN = r"(?:image:[A-Za-z0-9_-]+|ds-asset:\d+)"
#: The memory as the server writes it: brace-less handles, the comment last in the html.
_TRAILING_RE = re.compile(re.escape(_PREFIX) + r"((?: " + _TOKEN + r")+) -->\Z")
#: Anything that starts like the memory, wherever it is and however it ends (an unclosed one runs
#: to the end, as a browser reads it): what a save and a reader drop.
_ANY_RE = re.compile(re.escape(_PREFIX) + r"(?:.*?-->|.*\Z)", re.DOTALL)
#: Every handle a slide can hold, in document order.
_HANDLE_RE = re.compile(
    "|".join((IMAGE_PLACEHOLDER_PATTERN.pattern, DS_ASSET_PLACEHOLDER_PATTERN.pattern))
)


def strip_handle_memory(html: str) -> str:
    """``html`` without any memory comment in it (a reader's outgoing copy, a save's input)."""
    if not html or _PREFIX not in html:
        return html
    return _ANY_RE.sub("", html)


def split_handle_memory(html: str) -> Tuple[str, List[str]]:
    """A stored slide's html without its memory, and the handles it remembers.

    Only the comment the server writes, last in the html, is the memory; any other memory comment
    is dropped with it and remembers nothing.
    """
    if not html or _PREFIX not in html:
        return html, []
    m = _TRAILING_RE.search(html)
    tokens = m.group(1).split() if m else []
    return strip_handle_memory(html), ["{{" + token + "}}" for token in tokens]


def handles_in(html: str) -> List[str]:
    """The distinct ``{{image:…}}`` and ``{{ds-asset:…}}`` handles in ``html``, in order."""
    return list(dict.fromkeys(m.group(0) for m in _HANDLE_RE.finditer(html or "")))


def next_handle_memory(
    held: Sequence[str], remembered: Sequence[str], saved_html: str
) -> List[str]:
    """What a slide remembers after a save: the handles the slide held before it (``held``) or
    remembered (``remembered``) that ``saved_html`` no longer holds, the ones this save dropped
    first, at most :data:`MEMORY_LIMIT`."""
    kept = [h for h in dict.fromkeys([*held, *remembered]) if h not in saved_html]
    return kept[:MEMORY_LIMIT]


def with_handle_memory(html: str, handles: Iterable[str]) -> str:
    """``html`` (holding no memory) with ``handles`` remembered at its end; as it is for none."""
    tokens = [h[2:-2] for h in handles if _HANDLE_RE.fullmatch(h)]
    if not tokens:
        return html
    return html + _PREFIX + "".join(" " + t for t in tokens) + " -->"


#: Deck-level fields that hold slide html: ``html_content`` is the knitted deck.
_DECK_HTML_FIELDS = ("html_content",)


def strip_deck_handle_memory(deck_dict: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Drops the memory from every slide of an OUTGOING deck copy, and from its knitted html.

    Writes the slides' ``html`` (and ``html_content``) in place, so call it only on a copy that
    is never persisted, as the readers' page-number and asset substitutions are. Returns the dict.
    """
    if not deck_dict:
        return deck_dict
    for slide in deck_dict.get("slides") or []:
        if isinstance(slide, dict) and isinstance(slide.get("html"), str):
            slide["html"] = strip_handle_memory(slide["html"])
    for field in _DECK_HTML_FIELDS:
        value = deck_dict.get(field)
        if isinstance(value, str):
            deck_dict[field] = strip_handle_memory(value)
    return deck_dict
