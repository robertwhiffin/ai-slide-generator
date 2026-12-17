"""html-it decks in Tellr: html-it's own builder, template, runtime and presenter.

The built-in design system row with ``created_by = "system:htmlit"``
(:data:`CREATED_BY`) is the html-it row; :func:`session_kind` decides from it
(and from the owner's story and slide rows) whether a session is an html-it
deck. The row's manifest also carries ``"x-tellr-deck-kind": "htmlit"``, but
that key makes nothing html-it: an imported manifest with it is an ordinary
design system.
Tellr's slide agent does not run for an html-it deck, and Tellr writes no slide
HTML. Instead:

1. **The story.** A build or edit turn on an html-it deck routes from the
   architect to the story writer node (``src/services/graph/story_writer.py``),
   which yields ONE html-it ``demo_story.json`` (``demo_story.schema.json``). A
   message that already is a story (a tool such as an upstream deck builder hands one
   over) is checked and saved as is, with no model call. Otherwise the node
   builds a payload from the turn's state (the request, the architect's outline
   or the edit's changes, the analyst's data, and the current story) and makes
   one code-owned model call through ``AgentRuntime.run_code_owned_prompt``
   with :func:`build_prompt`: html-it's own story guide (``DEMO_PACKAGE.md``),
   its schema and its two worked examples, plus Tellr's short rules. The
   answer is a :class:`StoryAnswer`; :func:`with_product_docs` then gives each
   product a docs page from Tellr's checked list. :func:`check_story` runs the schema, URL,
   build and whole-slide checks; any problem gets one retry with the problems
   fed back. Whole-slide gaps are listed in the reply; any other error after
   the retry fails the turn with :class:`HtmlitStoryNotBuiltError`. A story that
   passes is saved with :func:`save_story`.
2. **The build.** html-it's ``build_demo_deck.py`` builds the whole deck from
   the story, and ``build_demo_runbook.py`` its talk-track runbook. The
   presenter view is html-it's ``template-present-notes.html``. All three are
   vendored in ``src/vendor/html_it``, unchanged except for Tellr's local
   patches to the deck template and the presenter
   (``scripts/html_it_kit_patches/``; see the kit's PROVENANCE.md), and
   loaded in process the way another host app loads them (``modules/pov_deck.py``).
3. **The platform.** Tellr stores the story (``HtmlitDeck``), versions it in
   its save points, checks access with its session permissions, and serves
   the deck, its presenter, its runbook and the single file (``FILES``) from
   one folder path, so the deck opens its presenter by the relative name
   html-it writes into ``data-notes-url``.

Tellr never rewrites html-it's slides. Changing the deck means changing the
story and building again, as html-it's guide requires. What Tellr adds to a
built deck is a person's edits and the look: the JSON blocks of a person's
own lines, typed text and box layout, which the kit patches apply (the single
file also carries the lines in its markup, :func:`bake_lines`), and, when it
is served, the look's style block and logo (:func:`branded`).
"""

from __future__ import annotations

import base64
import copy
import dataclasses
import hashlib
import html as _html
import importlib.util
import json
import logging
import math
import pathlib
import re
import sys
import threading
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel

from src.services import htmlit_general as GEN

logger = logging.getLogger(__name__)

KIT = pathlib.Path(__file__).resolve().parent.parent / "vendor" / "html_it"
DECK_KIND_KEY = "x-tellr-deck-kind"
DECK_KIND = "htmlit"
FILES = ("deck.html", "deck_presenter.html", "runbook.html", "deck_single_file.html")
PRESENTER_NAME = "deck_presenter.html"
# Save as HTML: the deck with its presenter inside, one file that opens from file://. Built on first request (see render).
SINGLE_FILE_NAME = "deck_single_file.html"
# What single_file_presenter.py's patch writes in the deck: the base64 presenter goes in its place in the single file.
PRESENTER_B64_PLACEHOLDER = "__TELLR_PRESENTER_B64__"
_NOTES_URL_ATTR = ' data-notes-url="deck_presenter.html"'
STORY_KEY = "htmlit_story"  # where a save point's deck_json carries the story
CREATED_BY = "system:htmlit"
# The one-time seed of the built-in html-it design system (database._seed_htmlit_design_system).
SEED_MIGRATION = "seed_htmlit_design_system_v1"
# Names the seed tries in order; a live design system already holding one moves it to the next.
SEED_NAMES = ("html-it deck", "html-it deck (built in)", "html-it deck (built in 2)")
MAX_FAIL_ERRORS = 8
MAX_ERROR_CHARS = 300
_CACHE_MAX = 64
_cache: "OrderedDict[str, dict[str, str]]" = OrderedDict()
_cache_lock = threading.Lock()
# A URL candidate is "scheme:" at the start, followed straight away by a non-space character.
# "Ratio: 3 to 1" and "Leakage:" are words, not links; "javascript:alert(1)" is a link.
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):(?=\S)")
# Browsers drop tab, newline and carriage return anywhere in a URL, and leading C0 controls and spaces,
# so the check reads the value the way the browser will.
_URL_IGNORED = re.compile(r"[\t\n\r]")
_URL_LEADING = "".join(chr(c) for c in range(0x21))
# The kit writes some story strings into the page as markup, unescaped ("keep_straight" items go
# raw into the runbook), so a link can also sit inside a string. Each link-bearing attribute value
# is read the way the browser will (entities decoded), and any scheme in it counts, space or not.
_LINK_ATTR = re.compile(
    r"""\b(?:href|src|action|formaction|poster|xlink:href)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""",
    re.I)
_ANY_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):")
_SECTION = re.compile(r"<section\b([^>]*)>(.*?)</section>", re.S)
_H1 = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.S)
_TAG = re.compile(r"<[^>]+>")
_ATTR = lambda name: re.compile(rf'\s{name}="([^"]*)"')


class HtmlitStoryNotBuiltError(Exception):
    def __init__(self, errors):
        self.errors = [str(e)[:MAX_ERROR_CHARS] for e in errors][:MAX_FAIL_ERRORS]
        super().__init__("html-it's builder reported: " + "; ".join(self.errors))


@dataclass(frozen=True)
class Topic:
    id: str
    label: str
    whole_say: Optional[str]
    settled_say: Optional[str]


@dataclass(frozen=True)
class StoryCheck:
    errors: list
    gaps: list
    warnings: list = dataclasses.field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


class StoryAnswer(BaseModel):
    """The story writer's structured answer: one html-it story object."""

    story: dict[str, Any]

# ---------------------------------------------------------------------------
# The vendored kit
# ---------------------------------------------------------------------------
_kit_lock = threading.Lock()
_kit: Dict[str, Any] = {}


def kit() -> Dict[str, Any]:
    """html-it's builders as modules: ``deck``, ``runbook``, ``lint``.

    Loaded once per process under their own file names, because
    ``build_demo_runbook`` imports ``build_demo_deck`` by name."""
    if _kit:
        return _kit
    with _kit_lock:
        if not _kit:
            mods = {}
            for key, name in (("deck", "build_demo_deck"),
                              ("runbook", "build_demo_runbook"),
                              ("lint", "prose_lint")):
                spec = importlib.util.spec_from_file_location(name, KIT / f"{name}.py")
                mod = importlib.util.module_from_spec(spec)
                sys.modules[name] = mod
                spec.loader.exec_module(mod)
                mods[key] = mod
            # Tellr's kit patch platform_docs.py links each quiet platform name from this, filled once from the
            # one registry (both clouds). A builder without the patch has no NAME_DOCS and ignores it.
            mods["deck"].NAME_DOCS = name_docs()
            _kit.update(mods)
    return _kit


def kit_version() -> str:
    m = re.search(r"^\| Version \| ([^|]+?) \|", (KIT / "PROVENANCE.md").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "unknown"


def _schema(story: Any = None) -> dict:
    """The JSON schema *story* is checked against: ``GENERAL_SCHEMA`` for a general story, else html-it's demo
    story schema (also with no story)."""
    if GEN.is_general(story):
        return GEN.GENERAL_SCHEMA
    return json.loads((KIT / "demo_story.schema.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Build and check
# ---------------------------------------------------------------------------
def _key(story: dict) -> str:
    body = json.dumps(story, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(body).hexdigest() + ":" + kit_version()


def _as_selected(story: dict) -> dict:
    """*story* as every build reads it: ``deck.builds`` is the story's own, with ``level`` replaced by the person's
    Builds select (``deck.builds_level``) when that is set. The stored story is never changed."""
    chosen = person_builds_level(story)
    if chosen is None:
        return story
    out = copy.deepcopy(story)
    deck = out["deck"]
    own = deck.get("builds")
    deck["builds"] = {**own, "level": chosen} if isinstance(own, dict) else {"level": chosen}
    return out


def whole_topic_lines(deck_html: str, found: Dict[str, str]) -> Dict[str, str]:
    """*found* with one line per whole topic (a topic with no ``data-b`` step in *deck_html*): ``<topic>/whole`` when
    set and not blank, else ``<topic>/settled`` when set and not blank, written as both. Others are kept as stored."""
    if not found:
        return found
    out = dict(found)
    for sid, section in topic_sections(deck_html).items():
        if _BUILD_NUMBER.search(section):
            continue
        for key in (f"{sid}/whole", f"{sid}/settled"):
            value = found.get(key)
            if isinstance(value, str) and value.strip():
                out[f"{sid}/whole"] = value
                out[f"{sid}/settled"] = value
                break
    return out


def _build_all(story: dict) -> dict:
    k = kit()
    try:
        built = _as_selected(story)
        deck_html = k["deck"].build(built, PRESENTER_NAME)
        deck_html = _with_lines_block(deck_html, deck_lines(deck_html, lines(story)))
        deck_html = _with_text_block(deck_html, texts(story))
        deck_html = _with_layout_block(deck_html, layouts(story))
        deck_html = _with_hand_blocks(deck_html, added(story), deleted(story))
        # A general story has no talk track page: a neutral page stands in, so every file route still serves.
        runbook = GEN.NO_RUNBOOK_PAGE if GEN.is_general(story) else k["runbook"].render(built, "deck.html")
        return {"deck.html": deck_html, "runbook.html": runbook}
    except SystemExit as exc:  # the builders report a bad story this way
        raise ValueError(str(exc)) from None
    except (KeyError, TypeError, IndexError, AttributeError, ValueError) as exc:
        raise ValueError(f"the story is missing or misshapes a field the deck needs: {exc!r}") from None


def _built(story: dict) -> dict:
    key = _key(story)
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    files = _build_all(story)
    with _cache_lock:
        _cache[key] = files
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return files


def clear_build_cache() -> None:
    with _cache_lock:
        _cache.clear()


def render(story: dict, which: str) -> str:
    """One of ``FILES`` built from a story (cached). Raises ValueError when
    html-it's builders reject the story or ``which`` is unknown."""
    if which == PRESENTER_NAME:
        return (KIT / "template-present-notes.html").read_text(encoding="utf-8")
    if which == SINGLE_FILE_NAME:
        # Built outside _build_all: single_file_html renders the deck and the presenter, so building it inside the
        # build would call back into the cache before its entry exists. It is stored in the same dict afterwards.
        files = _built(story)
        if SINGLE_FILE_NAME not in files:
            built = single_file_html(story)
            with _cache_lock:
                files[SINGLE_FILE_NAME] = built
        return files[SINGLE_FILE_NAME]
    if which not in ("deck.html", "runbook.html"):
        raise ValueError(f"unknown file {which!r}")
    return _built(story)[which]


def topics_from_deck(deck_html: str) -> List[Topic]:
    """Each topic of a built deck: its id, its headline (the first ``<h1>``
    in the section, else the aria-label, else the id) and its scripts."""
    out = []
    for m in _SECTION.finditer(deck_html):
        attrs, body = m.group(1), m.group(2)
        sid = _ATTR("data-slide-id").search(attrs)
        if not sid:
            continue

        def get(name):
            x = _ATTR(name).search(attrs)
            return _html.unescape(x.group(1)) if x else None

        h1 = _H1.search(body)
        headline = ""
        if h1:
            headline = " ".join(_html.unescape(_TAG.sub("", h1.group(1))).split())
        out.append(Topic(id=sid.group(1), label=headline or get("aria-label") or sid.group(1),
                         whole_say=get("data-whole-say"), settled_say=get("data-settled-say")))
    return out


def topics(story: dict) -> List[Topic]:
    return topics_from_deck(render(story, "deck.html"))


def topic_count(story: dict) -> int:
    return len(topics(story))


def renderer_owned_ids(deck_html: str) -> List[str]:
    """The ids of the sections the renderer added (their opening tag carries ``data-renderer-owned``), in deck order.
    Only the opening tag counts: words in a section's text never do."""
    out: List[str] = []
    for m in re.finditer(r"<section\b([^>]*)>", deck_html):
        attrs = m.group(1)
        sid = _ATTR("data-slide-id").search(attrs)
        if sid and re.search(r"\sdata-renderer-owned(?=[\s=>]|$)", attrs):
            out.append(sid.group(1))
    return out


# ---------------------------------------------------------------------------
# Editable PowerPoint and Google Slides: one document per topic
# ---------------------------------------------------------------------------
# The huashu sidecar lays each document out in a 1280x720 px slide (LAYOUT_WIDE,
# 13.333 in by 7.5 in at 96 dpi). html-it's canvas is 1360x765, so the topic's
# canvas is zoomed to 1280 px wide, which is 720 px tall, and pinned to the corner.
EXPORT_SIZE = (1280, 720)
EXPORT_CANVAS = (1360, 765)
EXPORT_ZOOM = EXPORT_SIZE[0] / EXPORT_CANVAS[0]
# Each kit control that the kit's own export also hides (its skipChrome filter).
EXPORT_CHROME = (".toolbar", ".rail", ".dots", ".hint", ".notes", ".export-status", ".edit-panel",
                 ".detail-panel", ".captionbar", ".compare-controls", ".sim-controls")
_TOPIC_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
_TAG_ANY = re.compile(r"<[a-zA-Z][^>]*>")
_ANY_TAG = re.compile(r"<[^>]+>")
_BUILD_NUMBER = re.compile(r'\sdata-b="(\d+)"')
_NOTES_ASIDE = re.compile(r'<aside\b[^>]*\bclass="notes"[^>]*>(.*?)</aside>', re.S)


def _attr_of(tag: str, name: str) -> Optional[str]:
    m = re.search(rf'\s{name}="([^"]*)"', tag)
    return _html.unescape(m.group(1)) if m else None


def _topic_says(body: str, tid: str, attrs: str, saved: Dict[str, str]) -> str:
    """What the presenter reads for a topic on the settled view, which is the view exported: the settled script.
    A topic with none reads its whole-slide script, else each build's line in order. A line the person saved wins."""
    settled = saved.get(f"{tid}/settled") or _attr_of(attrs, "data-settled-say") or _attr_of(attrs, "data-settled-caption")
    if settled:
        return settled
    whole = saved.get(f"{tid}/whole") or _attr_of(attrs, "data-whole-say")
    if whole:
        return whole
    steps: Dict[int, str] = {}
    for tag in _TAG_ANY.findall(body):
        bm = _BUILD_NUMBER.search(tag)
        if not bm:
            continue
        b = int(bm.group(1))
        said = _attr_of(tag, "data-say") or _attr_of(tag, "data-caption")
        if said and b not in steps:
            steps[b] = said
    parts: List[str] = []
    for b in sorted(steps):
        text = saved.get(f"{tid}/{b}") or steps[b]
        if text and text not in parts:
            parts.append(text)
    return "\n\n".join(parts)


def _topic_notes(body: str, tid: str, attrs: str, saved: Dict[str, str]) -> str:
    """A topic's speaker notes as plain text: its script, then its notes block, as the kit's export writes them."""
    # A saved "<tid>/notes" line replaces the topic's notes paragraphs, as the deck and bake_lines show it.
    note = saved.get(f"{tid}/notes")
    if isinstance(note, str) and note.strip():
        body = _bake_notes(body, note)
    aside = _NOTES_ASIDE.search(body)
    extra = " ".join(_html.unescape(_ANY_TAG.sub(" ", aside.group(1))).split()) if aside else ""
    return "\n\n".join(part for part in (_topic_says(body, tid, attrs, saved), extra) if part)


def _topic_document(deck_html: str, tid: str) -> str:
    """The whole deck, opened on one topic settled, with the kit's capture class, the chrome hidden and the canvas
    zoomed to the export size. The hash is written through JSON, so an id never breaks out of the script."""
    hash_js = json.dumps(f"#{tid}/settled")
    head = (
        "<script>document.documentElement.classList.add('htmlit-capture');"
        f"history.replaceState(null,'',{hash_js});</script>"
        "<style>"
        f"{', '.join(EXPORT_CHROME)}{{display:none!important}}"
        "html.htmlit-capture,html.htmlit-capture body{margin:0!important;padding:0!important;"
        f"width:{EXPORT_SIZE[0]}px!important;height:{EXPORT_SIZE[1]}px!important;overflow:hidden!important}}"
        "html.htmlit-capture .deck{position:absolute!important;left:0!important;top:0!important;"
        "margin:0!important;transform:none!important;border:0!important;box-shadow:none!important;"
        f"width:{EXPORT_CANVAS[0]}px!important;height:{EXPORT_CANVAS[1]}px!important;aspect-ratio:auto!important;"
        f"zoom:{EXPORT_ZOOM!r}!important}}"
        "</style>"
    )
    at = deck_html.find("<head>")
    if at < 0:
        raise ValueError("the built deck has no <head>")
    return deck_html[:at] + "<head>" + head + deck_html[at + len("<head>"):]


def _default_look_id(db) -> Optional[int]:
    """The org's default design system id (``is_default`` and ``is_active``, lowest id), or None.

    The same filter as ``settings_db.get_default_design_system_id``, on the caller's session."""
    from src.database.models import DesignSystem

    row = (
        db.query(DesignSystem.id)
        .filter(DesignSystem.is_default == True, DesignSystem.is_active == True)  # noqa: E712
        .order_by(DesignSystem.id)
        .first()
    )
    return row.id if row else None


_HOUSE_LOCKUP = object()  # `branded`: a marked install with no look shows html-it's own lockup


def branded(story: dict, html: str, *, db=None, fonts: bool = True) -> str:
    """*html* with the look the story names (``deck.look``), or unchanged.

    A preset story with no look touches no database. A general story with no look, on an install not marked
    ``databricks_install``, wears the org's default design system (an active one other than the html-it row); that
    fallback is read in the session this function already uses and never writes ``deck.look``. A design system that
    is gone, inactive or the html-it row, or a database error, leaves html-it's own look: a deck keeps serving rather
    than failing. The build cache never holds the branded copy. With ``fonts=False`` the look's ``@font-face`` rules
    are left out (its colours, font family and logo stay): a topic thumbnail needs no web font."""
    ds_id = look_id(story)
    if ds_id is None and not GEN.is_general(story):
        return html
    from src.services import htmlit_brand

    def _brand(s):
        did = ds_id
        if did is None:
            from src.services import workspace_settings

            if workspace_settings.databricks_install_db(s):
                return _HOUSE_LOCKUP
            did = _default_look_id(s)
            if did is None:
                return None
        return htmlit_brand.brand_from_design_system(s, did)

    try:
        if db is not None:
            brand = _brand(db)
        else:
            from src.core.database import get_db_session

            with get_db_session() as s:
                brand = _brand(s)
        if brand is _HOUSE_LOCKUP:
            return htmlit_brand.with_house_lockup(html)
        if brand is not None and not fonts:
            brand = dataclasses.replace(brand, font_faces=())
        return htmlit_brand.apply_brand(html, brand)
    except Exception:
        logger.warning("html-it look could not be read; serving html-it's own look", exc_info=True)
        return html


def topic_preview(story: dict, topic_id: str) -> str:
    """The deck opened on one topic settled, chrome hidden at 1280x720: a ribbon thumbnail's page.

    It carries the look's colours and logo but not its web fonts: every thumbnail is the whole deck, and a 134 px
    thumbnail needs no ``@font-face``. Raises ValueError for a topic the deck lacks, or for a story the kit rejects."""
    deck_html = render(story, "deck.html")
    if not _TOPIC_ID.match(topic_id) or topic_id not in {t.id for t in topics_from_deck(deck_html)}:
        raise ValueError(f"the deck has no topic {topic_id[:80]!r}")
    return _topic_document(branded(story, deck_html, fonts=False), topic_id)


def export_documents(story: Any) -> List[Dict[str, str]]:
    """One ``{"html", "notes"}`` per topic of a story, the shape ``build_pptx_huashu`` takes. Each ``html`` is the
    deck opened on that topic settled (:func:`_topic_document`); ``notes`` is what the presenter reads for it,
    with a person's saved lines in place of the deck's own."""
    built = render(story, "deck.html")
    deck_html = branded(story, built)
    # Stored lines under the deck's wire ids; a whole topic reads one line, as the deck and the single file do.
    saved = deck_lines(built, lines(story))
    documents: List[Dict[str, str]] = []
    for m in _SECTION.finditer(deck_html):
        attrs, body = m.group(1), m.group(2)
        sid = _ATTR("data-slide-id").search(attrs)
        if not sid:
            continue
        tid = _html.unescape(sid.group(1))
        if not _TOPIC_ID.match(tid):
            raise ValueError(f"the topic id {tid[:80]!r} is not a plain id, so it cannot be exported")
        documents.append({
            "html": _topic_document(deck_html, tid),
            "notes": _topic_notes(body, tid, attrs, saved),
        })
    if not documents:
        raise ValueError("the built deck has no topics to export")
    return documents


def architect_view(story: dict, htmlit_design_system_id: Optional[int]):
    """The deck as the architect sees it: a ``DeckSpec`` built in memory from *story*.

    One slide per topic, in deck order, so "topic 3" is position 2. Nothing is written.
    ``design_contract`` names the built-in html-it row."""
    from src.domain.deck_spec import (
        DeckSpec,
        DesignContractRef,
        ResolvedData,
        ResolvedFigure,
        SlideSpec,
    )

    ts = topics(story)
    if GEN.is_general(story):
        return _general_architect_view(story, ts, htmlit_design_system_id)
    deck = story.get("deck") or {}
    figures = [
        ResolvedFigure(key=k["label"], value=k["value"], source=k.get("source") or "html-it story")
        for k in (story.get("key_numbers") or [])
    ]
    return DeckSpec(
        title=story["title"],
        audience=story["audience"],
        purpose=story["decision"],
        argument=deck.get("headline") or story["title"],
        call_to_action=story["next_step"],
        narrative_arc=[t.label for t in ts],
        design_contract=DesignContractRef(design_system_id=htmlit_design_system_id),
        resolved_data=ResolvedData(synthesis="", figures=figures, gaps=[]),
        slides=[
            SlideSpec(
                position=i,
                purpose=t.label,
                content_brief=t.whole_say or t.settled_say or "",
                assumes="",
                hands_off="",
                data_references=[],
            )
            for i, t in enumerate(ts)
        ],
    )


def _general_architect_view(story: dict, ts: List[Topic], htmlit_design_system_id: Optional[int]):
    """:func:`architect_view` for a general story (ruling 15): the story title, its ``audience`` or ``""``, the title
    topic's subtitle as the purpose, the last ``close`` topic's last point as the call to action, the figures of every
    ``figures`` topic, and one slide per topic of the built deck *ts*."""
    from src.domain.deck_spec import (
        DeckSpec,
        DesignContractRef,
        ResolvedData,
        ResolvedFigure,
        SlideSpec,
    )

    story = GEN.normalize_general(story)
    tops = [t for t in story.get("topics") or [] if isinstance(t, dict)]
    first = tops[0] if tops and tops[0].get("kind") == "title" else {}
    closes = [t for t in tops if t.get("kind") == "close" and isinstance(t.get("points"), list) and t["points"]]
    action = closes[-1]["points"][-1] if closes else ""
    figures = [
        ResolvedFigure(key=f["label"], value=f["value"], source="html-it story")
        for t in tops if t.get("kind") == "figures" and isinstance(t.get("figures"), list)
        for f in t["figures"] if isinstance(f, dict) and isinstance(f.get("label"), str)
        and isinstance(f.get("value"), str)
    ]
    audience = story.get("audience")
    return DeckSpec(
        title=story["title"],
        audience=audience if isinstance(audience, str) else "",
        purpose=first.get("subtitle") if isinstance(first.get("subtitle"), str) else "",
        argument=story["title"],
        call_to_action=action if isinstance(action, str) else "",
        narrative_arc=[t.label for t in ts],
        design_contract=DesignContractRef(design_system_id=htmlit_design_system_id),
        resolved_data=ResolvedData(synthesis="", figures=figures, gaps=[]),
        slides=[
            SlideSpec(
                position=i,
                purpose=t.label,
                content_brief=t.whole_say or t.settled_say or "",
                assumes="",
                hands_off="",
                data_references=[],
            )
            for i, t in enumerate(ts)
        ],
    )


def _url_errors(value, path=()) -> list:
    if isinstance(value, dict):
        return [e for k, v in value.items() for e in _url_errors(v, path + (k,))]
    if isinstance(value, list):
        return [e for i, v in enumerate(value) for e in _url_errors(v, path + (i,))]
    if isinstance(value, str):
        where = "/".join(map(str, path))
        found = [_link_error(value, where, _SCHEME)]
        if "<" in value:
            for m in _LINK_ATTR.finditer(value):
                attr = next(g for g in m.groups() if g is not None)
                found.append(_link_error(_html.unescape(attr), where, _ANY_SCHEME))
        return [f for f in dict.fromkeys(found) if f]
    return []


def _link_error(value: str, where: str, scheme: "re.Pattern[str]") -> Optional[str]:
    seen = _URL_IGNORED.sub("", value).lstrip(_URL_LEADING)
    m = scheme.match(seen)
    if m and m.group(1).lower() not in ("http", "https"):
        return f"{where}: only https: and http: links are allowed, not {m.group(1)}:"
    if m and not re.match(r"^https?://[^\s/]+", seen, re.I):
        return f"{where}: a link must be an absolute https: or http: URL"
    return None


def check_story(story: Any, *, links: bool = False) -> StoryCheck:
    """Schema, link schemes and both builds make ``errors``; whole-slide
    script gaps and stray ``deck.whole_say`` keys make ``gaps``.

    With *links* (the story writer and the Story view save, after
    :func:`with_product_docs`) the docs checks add to ``errors``: the deck's
    docs cloud, every listed product name linked to its own page, and, after
    the build, every registry name on the platform topic linked to its page.
    Without it (a person's line, text, layout or look save) a deck saved
    before these checks is never refused for its links."""
    if not isinstance(story, dict):
        return StoryCheck(["the story must be one JSON object"], [])
    import jsonschema

    general = GEN.is_general(story)
    validator = jsonschema.Draft202012Validator(_schema(story))
    errors = []
    for err in sorted(validator.iter_errors(story), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in err.absolute_path) or "(top level)"
        errors.append(f"{where}: {err.message[:MAX_ERROR_CHARS]}")
    if general:
        errors += GEN.check_general_story(story)
    errors += _url_errors(story)
    if links:
        errors += _docs_errors(story)
    if errors:
        return StoryCheck(errors, [])
    try:
        deck = render(story, "deck.html")
        if not general:  # a general story has no runbook (ruling 14)
            render(story, "runbook.html")
    except ValueError as exc:
        return StoryCheck([f"build: {exc}"], [])
    ids = [t.id for t in topics_from_deck(deck)]
    # A topic Medium shows whole still needs its whole-slide script: the gaps come from the On deck (Task 17a).
    gaps = [f"{sid}: no whole-slide script (deck.whole_say)" for sid in kit()["deck"].whole_say_gaps(on_deck(story))]
    stray = sorted(set(((story.get("deck") or {}).get("whole_say") or {})) - set(ids))
    gaps += [f"whole_say.{k}: names no topic in the deck" for k in stray]
    if links:
        return StoryCheck(_platform_link_errors(deck, docs_cloud(story)), gaps)
    return StoryCheck([], gaps)


_LINT_HINTS = {
    "em-dash": "use a comma or a period, never a long dash",
    "en-dash": 'use a comma, a period or "to", never a short dash',
    "plus-for-and": 'write "and", never "+"',
    "banned-word": "rephrase without this word",
}


def _lint_results(story: dict) -> List[tuple]:
    """Hard prose-lint results as (file, rule, match), deck then runbook (the deck alone for a general story, which
    has no runbook). A kit failure counts as none."""
    out = []
    try:
        k = kit()
        files = ("deck.html",) if GEN.is_general(story) else ("deck.html", "runbook.html")
        for which in files:
            try:
                text = k["lint"]._strip_html(render(story, which))
            except ValueError:
                continue
            for f in k["lint"].lint_text(text):
                if f.get("severity") == "hard":
                    out.append((which.split(".")[0], f["rule"], f["match"]))
    except Exception:
        logger.warning("html-it prose lint failed; treating it as no findings", exc_info=True)
    return out


def advice(story: Any) -> List[str]:
    """The structure advice on a general story (``general_warnings`` on its normalized form), one plain line each, and
    ``[]`` for anything else. These lines are listed in the reply but never spend the writer's retry (C-main-1).
    Never raises."""
    try:
        if GEN.is_general(story):
            return GEN.general_warnings(GEN.normalize_general(story))
    except Exception:
        logger.warning("html-it general advice failed; treating it as none", exc_info=True)
    return []


def _story_warnings(story: dict) -> List[str]:
    try:
        if GEN.is_general(story):  # html-it's story_warnings reads preset fields (R-warnings)
            return GEN.general_warnings(GEN.normalize_general(story))
        return list(kit()["deck"].story_warnings(story))
    except Exception:
        logger.warning("html-it story warnings failed; treating them as none", exc_info=True)
        return []


def warnings(story: dict) -> List[str]:
    """The writer-fixable findings, one line each, for the story writer's retry: hard prose-lint results (deck, then
    runbook) and html-it's own story warnings. Soft lint results are left out. Never raises."""
    out = []
    for which, rule, match in _lint_results(story):
        if rule == "unexpanded-acronym":
            hint = f"spell it out where it first appears, as Full Name ({match})"
        else:
            hint = _LINT_HINTS.get(rule)
        out.append(f'{which}: {rule} "{match}"' + (f": {hint}" if hint else ""))
    out += _story_warnings(story)
    return list(dict.fromkeys(out))


_DEFAULT_HEADLINE_LEAD = "these topics use the default headline: "
_COMPANY_LEAD = "the company name matches html-it's worked example"


def plain_warnings(story: dict) -> List[str]:
    """The same findings as :func:`warnings`, in plain words for the reply. Never raises."""
    out = []
    seen = set()
    for _which, rule, match in _lint_results(story):
        if (rule, match) in seen:
            continue
        seen.add((rule, match))
        if rule == "em-dash":
            out.append("A long dash (\u2014). Use a comma or a period instead.")
        elif rule == "en-dash":
            out.append('A short dash (\u2013). Use a comma, a period or "to" instead.')
        elif rule == "plus-for-and":
            out.append('A "+" used for "and". Write "and" instead.')
        elif rule == "banned-word":
            out.append(f'The word "{match}", which html-it\'s house style leaves out.')
        elif rule == "unexpanded-acronym":
            out.append(f'"{match}" is not spelled out where it first appears. '
                       f'Write the full name first, then "({match})".')
        else:
            out.append(f'html-it\'s writing check flags "{match}" ({rule}).')
    for w in _story_warnings(story):
        if w.startswith(_COMPANY_LEAD):
            out.append("The company name is the one in html-it's worked example. Use the company's own name.")
        elif w.startswith(_DEFAULT_HEADLINE_LEAD):
            keys = w[len(_DEFAULT_HEADLINE_LEAD):].split(". ")[0].split(", ")
            names = ", ".join(x.replace("_", " ") for x in keys)
            out.append(f"These slides keep html-it's default headline: {names}. Give each its own headline.")
        else:
            out.append(w)
    return out


def load_quietly(session_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """:func:`load` for read paths that must not fail because of html-it (the slides
    read): an error means "no html-it deck". The deck file route uses :func:`load`."""
    if not session_id:
        return None
    try:
        return load(session_id)
    except Exception:
        logger.warning("html-it deck read failed; showing the Tellr deck", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
def _owner(db, session_id: str):
    from src.api.services.session_manager import get_session_manager
    from src.database.models import UserSession

    session = db.query(UserSession).filter(UserSession.session_id == session_id).first()
    if session is None:
        return None
    return get_session_manager()._get_deck_owner_session(db, session)


# ---------------------------------------------------------------------------
# Which kind of deck a session holds
# ---------------------------------------------------------------------------
KIND_UNAVAILABLE_DETAIL = "Tellr couldn't check this deck right now. Try again in a minute."


class HtmlitKindUnavailableError(RuntimeError):
    """The deck's kind could not be read. Turns fail; routes answer 503."""


def htmlit_design_system_id(db=None) -> Optional[int]:
    """The id of the active built-in html-it design system, or None.

    The row is identified by ``created_by == CREATED_BY`` alone. Pass the caller's
    ``db`` on any existing path, so no second session is opened."""
    from src.database.models.design_system import DesignSystem

    def _query(s):
        row = (
            s.query(DesignSystem.id)
            .filter(DesignSystem.created_by == CREATED_BY, DesignSystem.is_active.is_(True))
            .first()
        )
        return row[0] if row else None

    if db is not None:
        return _query(db)
    from src.core.database import get_db_session

    with get_db_session() as s:
        return _query(s)


def _kind(db, session_id: str) -> str:
    from src.database.models import HtmlitDeck
    from src.database.models.session import SessionSlide

    owner = _owner(db, session_id)
    if owner is None:
        return "slides"
    # 1. A story row means an html-it deck.
    if db.query(HtmlitDeck.id).filter(HtmlitDeck.session_id == owner.id).first():
        return "htmlit"
    # 2. Slide rows mean a Tellr slides deck.
    if db.query(SessionSlide.session_id).filter(SessionSlide.session_id == owner.id).first():
        return "slides"
    # 3. The owner selects the active built-in row, off Legacy.
    ds_id = (owner.agent_config or {}).get("design_system_id")
    if ds_id and owner.deck_mode != "legacy" and ds_id == htmlit_design_system_id(db):
        return "htmlit"
    # 4. Otherwise a Tellr slides deck.
    return "slides"


def session_kind(session_id: str, db=None) -> str:
    """``"htmlit"`` or ``"slides"`` for *session_id*, read from the deck owner.

    Fails closed: any lookup error is raised as :class:`HtmlitKindUnavailableError`."""
    try:
        if db is not None:
            return _kind(db, session_id)
        from src.core.database import get_db_session

        with get_db_session() as s:
            return _kind(s, session_id)
    except HtmlitKindUnavailableError:
        raise
    except Exception as exc:
        raise HtmlitKindUnavailableError(str(exc)) from exc


def load_deck_kind(session_factory, session_id: str) -> str:
    """The ``invoke_graph`` loader: :func:`session_kind` on a session from *session_factory*."""
    with session_factory() as db:
        return session_kind(session_id, db=db)


def strip_for_legacy(
    agent_config: Optional[dict], deck_mode: Optional[str], db=None
) -> Optional[dict]:
    """A Legacy deck never keeps the html-it row.

    On ``deck_mode == "legacy"``, a config that selects the active built-in row gets
    ``design_system_id`` None and, when it has none, the default slide style. Any
    other config is returned unchanged. The caller's dict is never edited."""
    if deck_mode != "legacy" or not isinstance(agent_config, dict):
        return agent_config
    ds_id = agent_config.get("design_system_id")
    if not ds_id or ds_id != htmlit_design_system_id(db):
        return agent_config
    out = dict(agent_config)
    out["design_system_id"] = None
    if not out.get("slide_style_id"):
        from src.core import settings_db

        out["slide_style_id"] = settings_db.get_default_slide_style_id()
    return out


def load(session_id: str) -> Optional[Dict[str, Any]]:
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck

    with get_db_session() as db:
        owner = _owner(db, session_id)
        if owner is None:
            return None
        row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
        if row is None:
            return None
        return {
            "story": json.loads(row.story_json),
            "version": row.version,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }


def _write(db, owner_id: int, story: dict) -> int:
    from src.database.models import HtmlitDeck

    row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner_id).first()
    now = datetime.utcnow()
    if row is None:
        row = HtmlitDeck(session_id=owner_id, story_json=json.dumps(story),
                         version=1, created_at=now, updated_at=now)
        db.add(row)
    else:
        row.story_json = json.dumps(story)
        row.version = (row.version or 0) + 1
        row.updated_at = now
    db.flush()
    return row.version


def save_story(
    session_id: str, story: dict, *, graph_release_id: Optional[int], pasted: Optional[bool] = None
) -> int:
    """Save a turn's story on the deck owner, with its deck row and evidence, in one transaction.

    *session_id* is the acting session (owner or contributor) and
    *graph_release_id* its persisted pin. Mirrors ``SlideWriter``: the turn
    fence first, the owner hop, a minimal ``session_slide_decks`` row when there
    is none, and one ``save_deck`` mutation event attributed to the actor. Never
    writes ``session_slides``. Returns the new story version.

    With *pasted* given (a turn's write), the person edits stored at this moment
    are read in the same transaction and put back over *story* with
    :func:`keep_person_edits`, so an edit saved while the model was thinking is
    kept, not replaced by the copy the turn read when it started.

    Raises:
        TurnFencedError: the current turn is no longer live.
        SessionNotFoundError: *session_id* does not exist.
        ValueError: *graph_release_id* is not the actor's persisted pin.
    """
    from src.api.services.session_manager import get_session_manager
    from src.core.database import get_db_session
    from src.database.models import SessionSlideDeck
    from src.services.generation_fence import fence_turn_write
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    with get_db_session() as db:
        fence_turn_write(db)
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        if pasted is not None:
            from src.database.models import HtmlitDeck

            row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
            stored = json.loads(row.story_json) if row is not None else None
            story = keep_person_edits(story, stored, pasted=pasted)
        version = _write(db, owner.id, story)
        deck = owner.slide_deck
        if deck is None:
            deck = SessionSlideDeck(session_id=owner.id, html_content="", slide_count=0, version=1)
            db.add(deck)
            db.flush()
        deck.title = story.get("title") or deck.title
        deck.slide_count = topic_count(story)
        # The story lives here, never in the deck row's blob: a blob would keep
        # a stale title, count and story that the slides read prefers.
        deck.deck_json = None
        record_shared_deck_mutation(
            db,
            requesting_session=session,
            deck_owner=owner,
            deck=deck,
            actor=MutationActor(session_id, graph_release_id),
            operation="save_deck",
            object_type="deck",
            object_id=None,
        )
        return version


def restore_from_save_point(db, owner_id: int, deck_dict: dict) -> None:
    """Called by ``SessionManager.restore_version`` inside its transaction."""
    story = deck_dict.get(STORY_KEY) if isinstance(deck_dict, dict) else None
    if isinstance(story, dict):
        _write(db, owner_id, story)


def save_point_snapshot(story: dict) -> dict:
    """The ``deck_dict`` a Tellr save point stores for an html-it deck."""
    return {"title": story.get("title"), "slides": [], STORY_KEY: story}


# ---------------------------------------------------------------------------
# A person's own Read aloud lines and notes (deck.lines)
# ---------------------------------------------------------------------------
#: The longest line a person may save, as PR #395's notes route allows.
LINE_MAX = 20000
LINES_BLOCK_ID = "tellr-lines"
_LINE_ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/(\d{1,3}|settled|whole|notes)$")
# How a build's line on a visual topic (a section with ``data-visual``) is stored: ``<topic>/@<build id>``, so the
# line stays on its part when a revise moves the part to another build. Never sent on the wire (R-lines).
_BUILD_LINE_ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/@([a-z0-9][a-z0-9-]{0,39})$")
_STEP_TAG = re.compile(r"<[a-zA-Z][^>]*\bdata-b=\"(\d+)\"[^>]*>")
_STEP_CLASS = re.compile(r'\sclass="(?:[^"]*\s)?step(?:\s[^"]*)?"')


def lines(story: Any) -> Dict[str, str]:
    """The story's ``deck.lines``: a person's own lines, by id. ``{}`` when there are none."""
    deck = story.get("deck") if isinstance(story, dict) else None
    found = deck.get("lines") if isinstance(deck, dict) else None
    if not isinstance(found, dict):
        return {}
    return {k: v for k, v in found.items() if isinstance(k, str) and isinstance(v, str)}


def _with_lines_block(deck_html: str, found: Dict[str, str]) -> str:
    """The built deck with its lines as a JSON block in ``<head>``, which host_toolbar.py's patch reads when the
    deck starts. ``<``, ``>`` and ``&`` are escaped, so a line can never close the block or start markup."""
    if not found:
        return deck_html
    return _with_json_block(deck_html, LINES_BLOCK_ID, found)


def _with_json_block(deck_html: str, block_id: str, found: Any) -> str:
    """*deck_html* with *found* as a JSON script block just before ``</head>``; ``<``, ``>`` and ``&`` are escaped."""
    body = (json.dumps(found, ensure_ascii=False, sort_keys=True)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))
    block = f'<script type="application/json" id="{block_id}">{body}</script>'
    at = deck_html.find("</head>")
    if at < 0:
        raise ValueError("the built deck has no </head>")
    return deck_html[:at] + block + deck_html[at:]


def _set_attr(tag: str, name: str, value: str) -> str:
    """``tag`` (an opening tag) with attribute ``name`` set to ``value``, escaped for a double-quoted attribute."""
    esc = _html.escape(value, quote=True)
    pattern = re.compile(rf'(\s{re.escape(name)}=)"[^"]*"')
    if pattern.search(tag):
        return pattern.sub(lambda m: f'{m.group(1)}"{esc}"', tag, count=1)
    end = -2 if tag.endswith("/>") else -1
    return f'{tag[:end]} {name}="{esc}"{tag[end:]}'


def _bake_notes(body: str, value: str) -> str:
    """``body`` with the topic's ``aside.notes`` paragraphs replaced by the value's paragraphs, as applyLine does."""
    aside = _NOTES_ASIDE.search(body)
    if not aside:
        return body
    inner = re.sub(r"<p\b[^>]*>.*?</p>", "", aside.group(1), flags=re.S)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", value) if p.strip()]
    inner += "".join(f"<p>{_html.escape(p, quote=True)}</p>" for p in paragraphs)
    return body[:aside.start(1)] + inner + body[aside.end(1):]


def _bake_build(body: str, n: int, value: str) -> str:
    """``body`` with the say line of build ``n`` set: the first step of that build already holding a ``data-say``,
    else the first step of that build. A build the topic does not have changes nothing."""
    steps = [m for m in _STEP_TAG.finditer(body) if int(m.group(1)) == n and _STEP_CLASS.search(m.group(0))]
    if not steps:
        return body
    said = [m for m in steps if _ATTR("data-say").search(m.group(0))]
    chosen = (said or steps)[0]
    return body[:chosen.start()] + _set_attr(chosen.group(0), "data-say", value) + body[chosen.end():]


def bake_lines(deck_html: str, found: Dict[str, str]) -> str:
    """The built deck with a person's lines written into its markup, as the kit's ``applyLine`` would at boot.

    A deck opened from ``file://`` has no host to apply the ``tellr-lines`` block, so the saved file carries the
    lines in the markup itself. Every value is escaped, so no markup survives. A blank value, an id the deck
    lacks, and a build above the topic's last are skipped."""
    if not found:
        return deck_html
    out, last = [], 0
    for m in _SECTION.finditer(deck_html):
        attrs, body = m.group(1), m.group(2)
        sid = _ATTR("data-slide-id").search(attrs)
        if not sid:
            continue
        topic = sid.group(1)
        for line_id, value in found.items():
            parsed = _LINE_ID.match(line_id) if isinstance(line_id, str) else None
            if not parsed or parsed.group(1) != topic or not isinstance(value, str) or not value.strip():
                continue
            part = parsed.group(2)
            if part in ("settled", "whole"):
                attrs = _set_attr(f"<section{attrs}>", f"data-{part}-say", value)[len("<section"):-1]
            elif part == "notes":
                body = _bake_notes(body, value)
            else:
                body = _bake_build(body, int(part), value)
        out.append(deck_html[last:m.start()])
        out.append(f"<section{attrs}>{body}</section>")
        last = m.end()
    out.append(deck_html[last:])
    return "".join(out)


def single_file_html(story: dict) -> str:
    """The deck as one file: the person's lines in the markup, no link to a presenter file, and the presenter page
    inside as base64 (the patch single_file_presenter.py reads it). Opens from ``file://`` and presents from itself.
    Raises ValueError when the deck lacks the one placeholder or the one presenter link the patches write."""
    built = render(story, "deck.html")
    deck = bake_lines(built, deck_lines(built, lines(story)))
    quoted = f"'{PRESENTER_B64_PLACEHOLDER}'"
    if deck.count(_NOTES_URL_ATTR) != 1 or deck.count(quoted) != 1:
        raise ValueError("the built deck does not carry its presenter link and placeholder exactly once")
    presenter = base64.b64encode(render(story, PRESENTER_NAME).encode("utf-8")).decode("ascii")
    return deck.replace(_NOTES_URL_ATTR, "").replace(quoted, f"'{presenter}'")


def line_ids(deck_html: str) -> set:
    """Every line id a built deck has: each topic's ``settled``, ``whole`` and ``notes``, and ``<n>`` for each of
    its builds (the ``data-b`` of its steps, as html-it's ``sayFor`` counts them)."""
    out = set()
    for m in _SECTION.finditer(deck_html):
        sid = _ATTR("data-slide-id").search(m.group(1))
        if not sid or not _LINE_ID.match(f"{sid.group(1)}/settled"):
            continue
        sid = sid.group(1)
        out.update({f"{sid}/settled", f"{sid}/whole", f"{sid}/notes"})
        for tag in _STEP_TAG.finditer(m.group(2)):
            if _STEP_CLASS.search(tag.group(0)):
                out.add(f"{sid}/{int(tag.group(1))}")
    return out


#: One topic's steps as ``_steps_by_topic`` reads them: ``(build number, data-build-id or None, holds a data-say)``.
_Step = Tuple[int, Optional[str], bool]


def _steps_by_topic(deck_html: str) -> Dict[str, Tuple[bool, List[_Step]]]:
    """Per topic of a built deck: whether its section carries ``data-visual``, and each of its ``.step`` elements
    with a ``data-b``, in markup order."""
    out: Dict[str, Tuple[bool, List[_Step]]] = {}
    for m in _SECTION.finditer(deck_html):
        attrs, body = m.group(1), m.group(2)
        sid = _ATTR("data-slide-id").search(attrs)
        if not sid:
            continue
        steps: List[_Step] = []
        for tag in _STEP_TAG.finditer(body):
            opening = tag.group(0)
            if not _STEP_CLASS.search(opening):
                continue
            bid = _ATTR("data-build-id").search(opening)
            steps.append((int(tag.group(1)), _html.unescape(bid.group(1)) if bid else None,
                          bool(_ATTR("data-say").search(opening))))
        out[sid.group(1)] = (bool(_ATTR("data-visual").search(attrs)), steps)
    return out


def _chosen_build_id(steps: List[_Step], n: int) -> Optional[str]:
    """The build id of build *n*: the first of its steps holding a ``data-say``, else its first step, the step
    ``_bake_build`` writes the line on. None when the topic has no build *n* or that step has no build id."""
    in_build = [s for s in steps if s[0] == n]
    said = [s for s in in_build if s[2]]
    return (said or in_build)[0][1] if in_build else None


def build_id_for(deck_html: str, tid: str, n: int) -> Optional[str]:
    """The ``data-build-id`` that names build *n* of topic *tid* in *deck_html* (see ``_chosen_build_id``), or None
    for a topic or build the deck lacks."""
    found = _steps_by_topic(deck_html).get(tid)
    return _chosen_build_id(found[1], n) if found else None


def deck_lines(deck_html: str, found: Dict[str, str]) -> Dict[str, str]:
    """The stored lines *found* under wire ids for *deck_html*, the deck as built: each ``<topic>/@<build id>`` key
    becomes ``<topic>/<n>`` for the build that step is on now, then ``whole_topic_lines`` applies. A build key whose
    build id this deck lacks is left out (the stored line stays stored). Every other key is kept as stored; a build
    key wins over an index key for the same build, and the step that names a build wins over another step of it."""
    plain = {k: v for k, v in found.items() if not _BUILD_LINE_ID.match(k)}
    keyed = sorted(k for k in found if _BUILD_LINE_ID.match(k))
    picked: Dict[str, str] = {}
    if keyed:
        topics = _steps_by_topic(deck_html)
        for key in keyed:
            tid, bid = _BUILD_LINE_ID.match(key).groups()
            steps = topics.get(tid, (False, []))[1]
            n = next((b for b, step_id, _ in steps if step_id == bid), None)
            if n is None:
                continue
            wire = f"{tid}/{n}"
            if wire in picked and _chosen_build_id(steps, n) != bid:
                continue
            picked[wire] = found[key]
    return whole_topic_lines(deck_html, {**plain, **picked})


def with_line(story: dict, line_id: Any, text: Any) -> dict:
    """A copy of *story* with one line set in ``deck.lines``, as plain text. An empty (or blank) text deletes the
    key, and the last one deletes the map, so the line falls back to the model's. Raises ValueError for an id the
    built deck does not have, a text that is not a string, or one over ``LINE_MAX`` characters.

    *line_id* is a wire id (``<topic>/<n>``, ``settled``, ``whole`` or ``notes``); a stored ``@`` id is refused. A
    build's line on a visual topic (``data-visual``) is stored under its build id, ``<topic>/@<build id>``."""
    if not isinstance(line_id, str) or not _LINE_ID.match(line_id):
        raise ValueError("That is not a line of this deck.")
    if not isinstance(text, str):
        raise ValueError("A line is plain text.")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > LINE_MAX:
        raise ValueError(f"A line is at most {LINE_MAX} characters.")
    # An id is checked against the On deck, so a line for a build Medium shows whole is kept (Task 17a).
    on = on_deck(story)
    if line_id not in line_ids(on):
        raise ValueError("That is not a line of this deck.")
    ids = [line_id]
    gone: List[str] = []
    topic, part = line_id.split("/")
    if part.isdigit():
        visual, steps = _steps_by_topic(on).get(topic, (False, []))
        bid = _chosen_build_id(steps, int(part)) if visual else None
        if bid is not None and _BUILD_LINE_ID.match(f"{topic}/@{bid}"):
            # The line follows its part across a revise; an older index key for this build goes.
            ids, gone = [f"{topic}/@{bid}"], [line_id]
    if part in ("settled", "whole") and not any(
            i.startswith(topic + "/") and i.split("/")[1].isdigit() for i in line_ids(render(story, "deck.html"))):
        # A topic with no builds in the deck as built has one line: its whole-slide and settled scripts are one.
        ids = [f"{topic}/settled", f"{topic}/whole"]
    out = copy.deepcopy(story)
    deck = out.setdefault("deck", {})
    found = dict(lines(out))
    for one in gone:
        found.pop(one, None)
    for one in ids:
        if text.strip():
            found[one] = text
        else:
            found.pop(one, None)
    if found:
        deck["lines"] = found
    else:
        deck.pop("lines", None)
    return out


# ---------------------------------------------------------------------------
# A person's own typed slide text (deck.text)
# ---------------------------------------------------------------------------
#: The longest typed text (or recorded original) a person may save, in characters.
TEXT_MAX = 2000
TEXT_BLOCK_ID = "tellr-text"
# A topic id, then the element's child-index path from its section.
_TEXT_ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/(\d{1,3}(?:\.\d{1,3}){0,15})$")
# Task 16e: the ids a person's typed text goes under. A leaf is ``<topic>/<path>`` (``_TEXT_ID`` itself, which the layout
# ids use too, so it stays as it is). A run of words beside an element is ``<topic>/<path>~<k>`` (``k`` 0 to 999) and a
# link's address is ``<topic>/<path>@href``.
_TYPED_ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/(\d{1,3}(?:\.\d{1,3}){0,15})(?:~(\d{1,3})|(@href))?$")
# A link address a person may set: https: or http: with a host, or mailto:, with no whitespace or control character.
_ADDRESS = re.compile(r"^(?:https?://[^\s/?#]+\S*|mailto:\S+)$")


def texts(story: Any) -> Dict[str, Dict[str, str]]:
    """The story's ``deck.text``: ``{id: {"old", "text"}}``, keeping only well-formed entries. ``{}`` when none."""
    deck = story.get("deck") if isinstance(story, dict) else None
    found = deck.get("text") if isinstance(deck, dict) else None
    if not isinstance(found, dict):
        return {}
    return {k: {"old": v["old"], "text": v["text"]} for k, v in found.items()
            if isinstance(k, str) and isinstance(v, dict)
            and isinstance(v.get("old"), str) and isinstance(v.get("text"), str)}


def _with_text_block(deck_html: str, found: Dict[str, Dict[str, str]]) -> str:
    """The built deck with its typed text as a JSON block in ``<head>``, escaped as the lines block is."""
    if not found:
        return deck_html
    return _with_json_block(deck_html, TEXT_BLOCK_ID, found)


def with_text(story: dict, text_id: Any, old: Any, text: Any) -> dict:
    """A copy of *story* with one typed-text override set in ``deck.text``. A blank text deletes it (and the last
    one deletes the map), so the slide shows html-it's own text again; an existing entry keeps its stored ``old``.
    Raises ValueError for an id of the wrong shape or a topic the deck lacks, a non-string, a value over
    ``TEXT_MAX``, or a text with a line break or control character."""
    match = _TYPED_ID.fullmatch(text_id) if isinstance(text_id, str) else None
    if match is None:
        raise ValueError("That is not text of this deck.")
    if not isinstance(old, str) or not isinstance(text, str):
        raise ValueError("Slide text is plain text.")
    if match.group(4) and text != "" and (len(text) > TEXT_MAX or _ADDRESS.fullmatch(text) is None
                                           or any(unicodedata.category(c) == "Cc" for c in text)):
        raise ValueError("Use an address that starts with https://, http:// or mailto:.")
    if len(old) > TEXT_MAX or len(text) > TEXT_MAX:
        raise ValueError(f"Slide text is at most {TEXT_MAX} characters.")
    if any(unicodedata.category(c) == "Cc" or c in "\u2028\u2029" for c in text):
        raise ValueError("Slide text is one line, with no line break or control character.")
    if match.group(1) not in {t.id for t in topics(story)}:
        raise ValueError("That is not text of this deck.")
    out = copy.deepcopy(story)
    deck = out.setdefault("deck", {})
    found = texts(out)
    if text.strip() == "":
        found.pop(text_id, None)
    elif text_id in found:
        found[text_id] = {"old": found[text_id]["old"], "text": text}
    else:
        found[text_id] = {"old": old, "text": text}
    if found:
        deck["text"] = found
    else:
        deck.pop("text", None)
    return out


# ---------------------------------------------------------------------------
# Builds: Medium, On and Off (Task 17a)
# ---------------------------------------------------------------------------
BUILDS_LEVELS = ("medium", "on", "off")


def on_deck(story: dict) -> str:
    """The story's ``deck.html`` built with ``deck.builds`` at level On: html-it's own deck, every build in it. Line
    ids, whole-slide script gaps and the code rules for ``deck.builds.topics`` are all checked against it."""
    out = copy.deepcopy(story)
    if not isinstance(out.get("deck"), dict):
        out["deck"] = {}
    out["deck"]["builds"] = {"level": "on"}
    out["deck"].pop("builds_level", None)
    return render(out, "deck.html")


def builds_level(story: Any) -> str:
    """The level the story's own ``deck.builds`` builds at: ``medium`` unless it names ``on`` or ``off``."""
    deck = story.get("deck") if isinstance(story, dict) else None
    value = deck.get("builds") if isinstance(deck, dict) else None
    return kit()["deck"].builds_choice(value, [], set())[0]


def _builds_line(note: tuple) -> str:
    """The reply line for one builds note. A general deck only ever gives the ``level`` and ``unknown`` notes; the
    rest are the preset's ``builds_choice`` notes."""
    kind = note[0]
    if kind == "level":
        return "Builds: the level was not medium, on or off, so the deck builds as Medium."
    if kind == "unknown":
        return f"Builds: left out {json.dumps(note[1], ensure_ascii=False)}, which is not a slide in this deck."
    if kind == "never":
        return f"Builds: left out {note[1]}, which always shows whole."
    if kind == "no-builds":
        return f"Builds: left out {note[1]}, which has no builds."
    if kind == "cap":
        return f"Builds: kept 2 of the {note[2]} slides chosen ({', '.join(note[1])})."
    if note[1]:
        return f"Builds: no slide chosen can build, so these build: {', '.join(note[1])}."
    return "Builds: no slide chosen can build, so every slide shows whole."


def with_builds(story: Any) -> Tuple[Any, List[str]]:
    """*story* with its effective ``deck.builds`` (``level`` and ``topics``, nothing else) and the plain reply lines
    for each correction the code rules made. ``topics`` is always the list Medium would build. A story the kit cannot
    build is returned unchanged with no lines. Never raises for a bad ``deck.builds``."""
    if not isinstance(story, dict):
        return story, []
    try:
        deck_html = on_deck(story)
    except ValueError:
        return story, []
    sections = topic_sections(deck_html)
    ids = list(sections)
    built = {sid for sid, sec in sections.items() if _BUILD_NUMBER.search(sec)}
    deck = story.get("deck")
    value = deck.get("builds") if isinstance(deck, dict) else None
    if GEN.is_general(story):
        # Medium builds every diagram topic with every step (decision 10); deck.builds.topics no longer chooses, and
        # the only notes are a bad level and an unknown id.
        kinds, _ = kit()["deck"].general_kinds_and_agenda(deck_html)
        level, topics, notes = kit()["deck"].general_builds_choice(
            copy.deepcopy(value), ids, built, kinds, diagrams=kit()["deck"].general_diagram_ids(story))
    else:
        level, topics, notes = kit()["deck"].builds_choice(copy.deepcopy(value), ids, built)
    out = copy.deepcopy(story)
    if not isinstance(out.get("deck"), dict):
        out["deck"] = {}
    out["deck"]["builds"] = {"level": level, "topics": list(topics)}
    return out, [_builds_line(n) for n in notes]


def keep_lines(story: dict, current: Optional[dict], *, pasted: bool) -> dict:
    """*story* with the stored story's lines put back: a model never replaces, adds or drops a person's line.

    A written or revised story keeps only the stored lines; any ``deck.lines`` the model wrote goes. A pasted story
    keeps its own lines under the stored ones. A stored line whose id the new deck no longer has is dropped; a build
    key (``<topic>/@<build id>``) is kept while that topic in the new On deck still has a step with that build id."""
    stored = lines(current)
    own = lines(story) if pasted else {}
    merged = {**own, **stored}
    out = copy.deepcopy(story)
    deck = out.get("deck")
    if not isinstance(deck, dict):
        return out
    deck.pop("lines", None)
    if merged:
        on = on_deck(out)
        valid = line_ids(on)
        if any(_BUILD_LINE_ID.match(k) for k in merged):
            valid |= {f"{tid}/@{bid}" for tid, (_, steps) in _steps_by_topic(on).items()
                      for _, bid, _ in steps if bid is not None}
        merged = {k: v for k, v in merged.items() if k in valid}
    if merged:
        deck["lines"] = merged
    return out


# Keys under the story's ``deck`` object that hold a person's own edits. A model turn never writes, drops or
# changes them, and the Story view never shows or writes them.
PERSON_EDIT_KEYS: tuple = ("lines", "text", "layout", "look", "added", "deleted", "builds_level")

# The most JSON a saved story edit may carry (bytes).
STORY_EDIT_MAX_BYTES = 262144


def keep_person_edits(story: dict, current: Optional[dict], *, pasted: bool) -> dict:
    """*story* with every stored person edit put back: ``keep_lines`` first, then each other ``PERSON_EDIT_KEYS`` key.

    A stored value replaces whatever the new story has. A key the stored story lacks is removed from a written story,
    and a pasted story keeps its own value for it. Neither argument is changed.

    A topic whose visual changed shape (``_visual_shape``) loses its stored ``layout``, ``added`` and ``deleted``
    entries: their keys are child-index paths with no ``old`` guard, so on a new shape they would land on another
    element. Typed text keeps its own ``old`` guard (R-layout)."""
    stored_deck = current.get("deck") if isinstance(current, dict) else None
    stored_deck = stored_deck if isinstance(stored_deck, dict) else {}
    base = copy.deepcopy(story)
    if any(k in stored_deck for k in PERSON_EDIT_KEYS) and not isinstance(base.get("deck"), dict):
        base["deck"] = {}
    out = keep_lines(base, current, pasted=pasted)
    deck = out.get("deck")
    if not isinstance(deck, dict):
        return out
    reshaped = _reshaped_topics(story, current)
    for key in PERSON_EDIT_KEYS:
        if key == "lines":
            continue
        if key in stored_deck:
            value = copy.deepcopy(stored_deck[key])
            if reshaped and key in _PATH_KEYED_EDITS and isinstance(value, dict):
                value = {k: v for k, v in value.items()
                         if not (isinstance(k, str) and k.split("/", 1)[0] in reshaped)}
                if not value:
                    deck.pop(key, None)
                    continue
            deck[key] = value
        elif not pasted:
            deck.pop(key, None)
    return out


# The person edits keyed by an element's place in its topic (``<topic>/<path>`` or ``<topic>/h<n>``).
_PATH_KEYED_EDITS = ("layout", "added", "deleted")


def _visual_shape(topic: Any) -> tuple:
    """A topic's visual structure: ``GEN.visual_signature`` plus, in part order, each ``sides`` side's point count
    and each ``states`` part's option count. Those counts change the markup but not the signature."""
    visual = topic.get("visual") if isinstance(topic, dict) else None
    counts = []
    for part in GEN.visual_parts(visual):
        if part.get("part") == "sides":
            counts.append(tuple(len(side.get("points") or []) if isinstance(side, dict) else 0
                                for side in (part.get("left"), part.get("right"))))
        elif part.get("part") == "states":
            options = part.get("options")
            counts.append(len(options) if isinstance(options, list) else 0)
    return GEN.visual_signature(topic), tuple(counts)


def _reshaped_topics(story: Any, current: Any) -> set:
    """Ids of topics in both stories whose visual shape differs between them."""
    def by_id(s):
        topics = s.get("topics") if isinstance(s, dict) else None
        return {t["id"]: t for t in topics or [] if isinstance(t, dict) and isinstance(t.get("id"), str)}

    old = by_id(current)
    return {tid for tid, t in by_id(story).items() if tid in old and _visual_shape(t) != _visual_shape(old[tid])}


def story_for_editing(story: dict) -> dict:
    """A copy of *story* without any person edit under ``deck``: what the Story view shows and saves."""
    out = copy.deepcopy(story)
    deck = out.get("deck") if isinstance(out, dict) else None
    if isinstance(deck, dict):
        for key in PERSON_EDIT_KEYS:
            deck.pop(key, None)
    return out


def databricks_install() -> bool:
    """Is this a marked Databricks install? Opens its own session; any error is logged and reads as False."""
    try:
        from src.core.database import get_db_session
        from src.services import workspace_settings

        with get_db_session() as session:
            return workspace_settings.databricks_install_db(session)
    except Exception:
        logger.warning("databricks install marker read failed", exc_info=True)
        return False


def _drop_stale_accents(story: dict) -> dict:
    """A Story-view save only: drop ``accent`` from every topic whose title no longer ends with it, so a headline
    edit saves and the kit falls back to ``split_title``. The writer path keeps the check's error (T12d, I2)."""
    for topic in story.get("topics") or []:
        if not isinstance(topic, dict) or "accent" not in topic:
            continue
        accent, title = topic.get("accent"), topic.get("title")
        if not (isinstance(accent, str) and isinstance(title, str) and accent.strip()
                and title.strip().endswith(accent.strip())):
            del topic["accent"]
    return story


def save_story_edit(session_id: str, story: dict, *, expected_version: Optional[int]) -> dict:
    """Save an edited story on the deck owner, outside any turn, with no model call and no save point.

    Mirrors :func:`save_line`: the owner hop, a stale ``expected_version`` is ``VersionConflictError``, and
    ``HtmlitStoryNotBuiltError`` when there is no story. A general edit is normalized first
    (:func:`htmlit_general.normalize_general`: its title and end topics and ids). The edit's docs links are set by name
    (:func:`with_product_docs`, keeping the edit's own links on unlisted names), then it is checked with
    ``links=True`` (``ValueError`` carrying the check's errors), then the stored person edits are put back over it.
    Returns ``{"version": int}``."""
    from src.api.services.session_manager import VersionConflictError, get_session_manager
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    with get_db_session() as db:
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
        if row is None or owner.slide_deck is None:
            raise HtmlitStoryNotBuiltError(["This deck has no html-it story yet."])
        if expected_version is not None and row.version != expected_version:
            raise VersionConflictError(row.version, expected_version)
        # A general story gets its mode, title, title and end topics and ids first (correction 13).
        if GEN.is_general(story):
            story = _drop_stale_accents(GEN.normalize_general(story))
        # Every listed product's docs link is set from its name, and a person's own link on an unlisted name is kept,
        # before the checks, as on a turn (Task 13).
        from src.services import workspace_settings

        story = with_product_docs(
            story, keep_from=story,
            databricks=GEN.is_general(story) and workspace_settings.databricks_install_db(db))
        story, _ = with_builds(story)
        checked = check_story(story, links=True)
        if checked.errors:
            raise ValueError(checked.errors)
        merged = keep_person_edits(story, json.loads(row.story_json), pasted=False)
        version = _write(db, owner.id, merged)
        deck = owner.slide_deck
        deck.title = story.get("title") or deck.title
        deck.slide_count = topic_count(merged)
        deck.deck_json = None
        record_shared_deck_mutation(
            db,
            requesting_session=session,
            deck_owner=owner,
            deck=deck,
            actor=MutationActor(session.session_id, session.graph_release_id),
            operation="save_deck",
            object_type="deck",
            object_id=None,
        )
        return {"version": version}


def save_line(session_id: str, line_id: str, text: str, *, expected_version: Optional[int]) -> dict:
    """Save one of a person's lines on the deck owner's story, outside any turn, with no model call.

    Mirrors PR #395's notes save: a stale ``expected_version`` is ``VersionConflictError``, the story version goes
    up, one ``update_slide`` mutation event is recorded against the topic, and no save point is made (the next
    turn's save point, or a manual one, carries the line). Raises ``HtmlitStoryNotBuiltError`` when the session has
    no html-it story, and ValueError for a line ``with_line`` refuses or a story that no longer passes its checks."""
    from src.api.services.session_manager import VersionConflictError, get_session_manager
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    with get_db_session() as db:
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
        if row is None or owner.slide_deck is None:
            raise HtmlitStoryNotBuiltError(["This deck has no html-it story yet."])
        if expected_version is not None and row.version != expected_version:
            raise VersionConflictError(row.version, expected_version)
        stored = json.loads(row.story_json)
        story = with_line(stored, line_id, text)
        checked = check_story(story)
        if checked.errors:
            raise ValueError("The deck could not be built with that line.")
        version = _write(db, owner.id, story)
        record_shared_deck_mutation(
            db,
            requesting_session=session,
            deck_owner=owner,
            deck=owner.slide_deck,
            actor=MutationActor(session.session_id, session.graph_release_id),
            operation="update_slide",
            object_type="deck",
            object_id=line_id.split("/", 1)[0],
        )
        # Read back under the wire id, against the On deck with_line checked it on (a line of a build Medium shows
        # whole reads back too). The line itself does not change the deck's steps, so that deck is the cached one.
        saved = deck_lines(on_deck(stored), lines(story))
        return {"id": line_id, "text": saved.get(line_id, ""), "version": version}


def save_text(session_id: str, text_id: str, old: str, text: str, *, expected_version: Optional[int]) -> dict:
    """Save one of a person's typed-text overrides on the deck owner's story, outside any turn, with no model call.

    Mirrors ``save_line``: a stale ``expected_version`` is ``VersionConflictError``, the version goes up, one
    ``update_slide`` mutation event is recorded against the topic, and no save point is made. Raises
    ``HtmlitStoryNotBuiltError`` when the session has no html-it story, and ValueError for a value ``with_text``
    refuses or a story that no longer passes its checks."""
    from src.api.services.session_manager import VersionConflictError, get_session_manager
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    with get_db_session() as db:
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
        if row is None or owner.slide_deck is None:
            raise HtmlitStoryNotBuiltError(["This deck has no html-it story yet."])
        if expected_version is not None and row.version != expected_version:
            raise VersionConflictError(row.version, expected_version)
        story = with_text(json.loads(row.story_json), text_id, old, text)
        checked = check_story(story)
        if checked.errors:
            raise ValueError("The deck could not be built with that text.")
        version = _write(db, owner.id, story)
        record_shared_deck_mutation(
            db,
            requesting_session=session,
            deck_owner=owner,
            deck=owner.slide_deck,
            actor=MutationActor(session.session_id, session.graph_release_id),
            operation="update_slide",
            object_type="deck",
            object_id=text_id.split("/", 1)[0],
        )
        return {"id": text_id, "text": texts(story).get(text_id, {}).get("text", ""), "version": version}


# ---------------------------------------------------------------------------
# A person's own moved and resized boxes (deck.layout)
# ---------------------------------------------------------------------------
LAYOUT_BLOCK_ID = "tellr-layout"
ADDED_BLOCK_ID = "tellr-added"
DELETED_BLOCK_ID = "tellr-deleted"
#: The properties a layout entry may hold (Task 16b grows Task 9's three with #406's fill, border, stacking and
#: position properties). The derived ones (``margin-right``, ``margin-bottom``, ``max-width``, ``flex``,
#: ``isolation``) are never stored.
LAYOUT_PROPERTIES = ("translate", "width", "height", "background-color", "border-color", "border-width",
                     "border-style", "position", "left", "top", "z-index")
# The deck's own value rules (box_layout.py): canonical whole numbers, no "+", no leading zero, never "-0".
_LAYOUT_TRANSLATE = re.compile(r"^(0|-?[1-9][0-9]{0,3})px (0|-?[1-9][0-9]{0,3})px$")
_LAYOUT_SIZE = re.compile(r"^([1-9][0-9]{0,3})px$")
# #406's value rules (handLayout.ts CANONICAL, textStyle.ts parseColor): ASCII digits only, as JavaScript's \d.
_PX = re.compile(r"^(-?[0-9]+(?:\.[0-9]+)?)px$", re.I)
_INTEGER = re.compile(r"^-?[0-9]+$")
_HEX = re.compile(r"^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$", re.I)
_NUM = r"([0-9]{1,3}(?:\.[0-9]+)?)"
_ALPHA = r"([0-9]*\.?[0-9]+%?)"
_RGB_COMMA = re.compile(rf"^rgba?\(\s*{_NUM}\s*,\s*{_NUM}\s*,\s*{_NUM}\s*(?:,\s*{_ALPHA}\s*)?\)$", re.I)
_RGB_SPACE = re.compile(rf"^rgba?\(\s*{_NUM}\s+{_NUM}\s+{_NUM}\s*(?:/\s*{_ALPHA}\s*)?\)$", re.I)
#: The canvas range of a hand ``left``/``top`` (#406 uses its 1280 slide; html-it's canvas is 1360).
_POSITION_LIMIT = 1360
_Z_INDEX_LIMIT = 1000
_BORDER_WIDTH_MAX = 20


def _js_round(x: float) -> int:
    """JavaScript's ``Math.round``: the nearest integer, a half rounding up (never Python's half-even). ``x - floor(x)``
    is exact for a double, so the largest double below 0.5 rounds to 0 as in JavaScript."""
    f = math.floor(x)
    return int(f) + 1 if x - f >= 0.5 else int(f)


def _ascii_lower(s: str) -> str:
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in s)


def _px_value(value: str, low: int, high: int) -> Optional[str]:
    m = _PX.fullmatch(value)
    if not m:
        return None
    n = _js_round(float(m.group(1)))
    return f"{n}px" if low <= n <= high else None


def _keyword(value: str, allowed: tuple) -> Optional[str]:
    v = _ascii_lower(value)
    return v if v in allowed else None


def _channel(s: str) -> Optional[int]:
    n = float(s)
    return _js_round(n) if 0 <= n <= 255 else None


def _alpha(s: Optional[str]) -> Optional[float]:
    if s is None:
        return 1.0
    pct = s.endswith("%")
    n = float(s[:-1] if pct else s)
    a = n / 100 if pct else n
    return a if 0 <= a <= 1 else None


def _color(value: str) -> Optional[str]:
    """``transparent``, or a literal hex / ``rgb()`` / ``rgba()`` colour as lower-case ``#rrggbb`` (``#rrggbbaa`` when not
    opaque), as ``textStyle.ts`` ``normaliseColor`` writes it; else None."""
    if _ascii_lower(value) == "transparent":
        return "transparent"
    v = value.strip()
    hex_match = _HEX.fullmatch(v)
    if hex_match:
        h = hex_match.group(1).lower()
        if len(h) <= 4:
            h = "".join(c + c for c in h)
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
    else:
        m = _RGB_COMMA.fullmatch(v) or _RGB_SPACE.fullmatch(v)
        if not m:
            return None
        r, g, b = (_channel(m.group(i)) for i in (1, 2, 3))
        a = _alpha(m.group(4))
        if r is None or g is None or b is None or a is None:
            return None
    alpha_byte = _js_round(a * 255)
    tail = f"{alpha_byte:02x}" if alpha_byte < 255 else ""
    return f"#{r:02x}{g:02x}{b:02x}{tail}"


def _z_index(value: str) -> Optional[str]:
    if not _INTEGER.fullmatch(value):
        return None
    n = int(value)
    return str(n) if -_Z_INDEX_LIMIT <= n <= _Z_INDEX_LIMIT else None


def _layout_value_ok(prop: Any, value: Any) -> bool:
    """Whether *value* is a valid Task 9 canvas value for *prop*: a translate within +-1360 by +-765 canvas px, a width
    of 8 to 1360 px or a height of 8 to 765 px, each already canonical."""
    if not isinstance(value, str):
        return False
    if prop == "translate":
        m = _LAYOUT_TRANSLATE.fullmatch(value)
        return bool(m) and abs(int(m.group(1))) <= 1360 and abs(int(m.group(2))) <= 765
    if prop in ("width", "height"):
        m = _LAYOUT_SIZE.fullmatch(value)
        return bool(m) and 8 <= int(m.group(1)) <= (1360 if prop == "width" else 765)
    return False


def canonical_layout_value(prop: Any, value: Any) -> Optional[str]:
    """The value a layout entry stores for *prop*, or None to refuse it: the server's one rule, mirroring #406's
    ``handLayout.ts`` ``CANONICAL`` (after its trim) and ``textStyle.ts`` ``parseColor``/``toHex``.

    ``translate``, ``width`` and ``height`` keep Task 9's rule (only an already canonical whole px, which comes back as
    given). Colours are ``transparent`` or a literal hex / ``rgb()`` / ``rgba()`` as lower-case hex; ``border-width``
    px 0 to 20; ``border-style`` ``solid`` | ``none``; ``position`` ``relative`` | ``absolute``; ``left``/``top`` px
    -1360 to 1360; ``z-index`` an integer -1000 to 1000. Px are rounded as JavaScript's ``Math.round``, ``-0`` is
    ``0`` and ASCII keywords are lower-cased."""
    if not isinstance(prop, str) or not isinstance(value, str) or prop not in LAYOUT_PROPERTIES:
        return None
    if prop in ("translate", "width", "height"):
        return value if _layout_value_ok(prop, value) else None
    v = value.strip()
    if prop in ("background-color", "border-color"):
        return _color(v)
    if prop == "border-width":
        return _px_value(v, 0, _BORDER_WIDTH_MAX)
    if prop == "border-style":
        return _keyword(v, ("solid", "none"))
    if prop == "position":
        return _keyword(v, ("relative", "absolute"))
    if prop in ("left", "top"):
        return _px_value(v, -_POSITION_LIMIT, _POSITION_LIMIT)
    return _z_index(v)


def layouts(story: Any) -> Dict[str, Dict[str, str]]:
    """The story's ``deck.layout``: ``{id: {prop: value}}``, keeping only string ids with object values, and in each
    only the ``LAYOUT_PROPERTIES`` holding a value that is already canonical (``canonical_layout_value(p, v) == v``).
    A copy's id (``<topic>/h<n>``) is kept only while ``deck.added`` holds its copy. An entry left empty is dropped;
    ``{}`` when none. The entries are fresh dicts."""
    deck = story.get("deck") if isinstance(story, dict) else None
    found = deck.get("layout") if isinstance(deck, dict) else None
    if not isinstance(found, dict):
        return {}
    copies = added(story)
    out: Dict[str, Dict[str, str]] = {}
    for k, v in found.items():
        if not isinstance(k, str) or not isinstance(v, dict):
            continue
        if _ADDED_ID.fullmatch(k) and k not in copies:
            continue
        entry = {p: v[p] for p in LAYOUT_PROPERTIES if p in v and canonical_layout_value(p, v[p]) == v[p]}
        if entry:
            out[k] = entry
    return out


def _with_layout_block(deck_html: str, found: Dict[str, Dict[str, str]]) -> str:
    """The built deck with its layout as a JSON block in ``<head>``, escaped as the lines block is."""
    if not found:
        return deck_html
    return _with_json_block(deck_html, LAYOUT_BLOCK_ID, found)


def _with_hand_blocks(deck_html: str, copies: Dict[str, Any], gone: Dict[str, Any]) -> str:
    """The built deck with its copies (``tellr-added``) and deleted elements (``tellr-deleted``) as JSON blocks in
    ``<head>``, each only when not empty, escaped as the lines block is. box_layout.py's patch applies them at boot."""
    if copies:
        deck_html = _with_json_block(deck_html, ADDED_BLOCK_ID, copies)
    if gone:
        deck_html = _with_json_block(deck_html, DELETED_BLOCK_ID, gone)
    return deck_html


def with_layout(story: dict, layout_id: Any, styles: Optional[dict], *, _topic_ids: Optional[set] = None) -> dict:
    """A copy of *story* with one element's layout set in ``deck.layout``: a dict replaces the whole entry with its
    canonical values (``canonical_layout_value``), ``None`` deletes it (and the last delete removes the map), so the
    element shows where html-it put it.

    The id is a path id (``<topic>/<child path>``) or a copy's id (``<topic>/h<n>``); a dict for a copy's id needs its
    ``deck.added`` entry, while ``None`` deletes with or without it. Raises ValueError, in this order, for an id of the
    wrong shape, ``styles`` neither ``None`` nor a dict, an empty dict, a property outside ``LAYOUT_PROPERTIES``, a
    value the property's rule refuses, a copy that does not exist, and only then (building the deck) a topic the deck
    lacks."""
    match = None
    if isinstance(layout_id, str):
        match = _TEXT_ID.fullmatch(layout_id) or _ADDED_ID.fullmatch(layout_id)
    if match is None:
        raise ValueError("That is not a box of this deck.")
    if styles is not None and not isinstance(styles, dict):
        raise ValueError("A box's layout is a set of properties, or none.")
    canonical: Dict[str, str] = {}
    if styles is not None:
        if not styles:
            raise ValueError("A box's layout names at least one property.")
        if any(k not in LAYOUT_PROPERTIES for k in styles):
            raise ValueError("A box's layout holds only " + ", ".join(LAYOUT_PROPERTIES) + ".")
        for prop, value in styles.items():
            value = canonical_layout_value(prop, value)
            if value is None:
                raise ValueError(
                    "A box moves by whole px within the 1360 by 765 canvas, its width is 8 to 1360 px and its height 8 "
                    "to 765 px, its fill and border colour are a hex, rgb() or rgba() colour or transparent, its border "
                    "is 0 to 20 px, solid or none, and its stacking is -1000 to 1000.")
            canonical[prop] = value
        if _ADDED_ID.fullmatch(layout_id) and layout_id not in added(story):
            raise ValueError("That copy is not on this deck.")
    topic_ids = _topic_ids if _topic_ids is not None else {t.id for t in topics(story)}
    if match.group(1) not in topic_ids:
        raise ValueError("That is not a box of this deck.")
    out = copy.deepcopy(story)
    found = layouts(out)
    if styles is None:
        raw = out.get("deck", {}).get("layout") if isinstance(out.get("deck"), dict) else None
        if layout_id not in found and not (isinstance(raw, dict) and layout_id in raw):
            return out
        found.pop(layout_id, None)
    else:
        found[layout_id] = {p: canonical[p] for p in LAYOUT_PROPERTIES if p in canonical}
    deck = out.setdefault("deck", {})
    if found:
        deck["layout"] = found
    else:
        deck.pop("layout", None)
    return out


# ---------------------------------------------------------------------------
# A person's own copies and deleted elements (deck.added, deck.deleted)
# ---------------------------------------------------------------------------
#: A copy's id: its topic, then ``h<n>`` (1 to 999).
_ADDED_ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/h([1-9][0-9]{0,2})$")
_PATH_ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/([0-9]{1,3}(?:\.[0-9]{1,3}){0,15})$")
_REL_PATH = re.compile(r"^[0-9]{1,3}(?:\.[0-9]{1,3}){0,15}$")
_TAG_NAME = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
#: The most text entries one copy carries.
COPY_TEXTS_MAX = 200


def _copy_text_ok(value: Any) -> bool:
    return (isinstance(value, str) and value.strip() != "" and len(value) <= TEXT_MAX
            and not any(unicodedata.category(c) == "Cc" or c in "\u2028\u2029" for c in value))


def _added_entry_error(added_id: Any, entry: Any) -> Optional[str]:
    """Why *entry* is not a valid ``deck.added`` entry under *added_id*, or None. Task 16c adds the kinds ``text`` and
    ``box``, exactly ``{"kind", "text"}``. A copy (Task 16b) is:
    exactly ``{"kind": "copy", "of", "tag", "texts", "hidden"}``, ``of`` a path id on the copy's own topic, ``hidden``
    the unique relative paths (``texts`` key syntax, never ``""``, at most ``COPY_TEXTS_MAX``) of the elements that were
    deleted in the source when it was duplicated."""
    m = _ADDED_ID.fullmatch(added_id) if isinstance(added_id, str) else None
    if m is None:
        return "That is not a copy of this deck."
    if isinstance(entry, dict) and entry.get("kind") in ("text", "box"):
        # Task 16c: a text box or a box is exactly {"kind", "text"}; the text may be empty.
        if set(entry) != {"kind", "text"}:
            return "A text box or box names its kind and its text."
        text = entry["text"]
        if not isinstance(text, str) or len(text) > TEXT_MAX or re.sub(r"\s+", " ", text).strip() != text \
                or any(unicodedata.category(c) == "Cc" or c in "\u2028\u2029" for c in text):
            return f"A text box or box holds one line of at most {TEXT_MAX} characters, with no control character."
        return None
    if not isinstance(entry, dict) or set(entry) != {"kind", "of", "tag", "texts", "hidden"} or entry["kind"] != "copy":
        return "A copy names its kind, the element it copies, its tag, its text and its hidden parts."
    of = entry["of"]
    of_match = _PATH_ID.fullmatch(of) if isinstance(of, str) else None
    if of_match is None or of_match.group(1) != m.group(1):
        return "A copy copies an element of its own topic."
    if not isinstance(entry["tag"], str) or not _TAG_NAME.fullmatch(entry["tag"]):
        return "A copy names the lower-case tag of the element it copies."
    found = entry["texts"]
    if not isinstance(found, dict) or len(found) > COPY_TEXTS_MAX:
        return f"A copy carries at most {COPY_TEXTS_MAX} texts."
    for key, value in found.items():
        if not isinstance(key, str) or not (key == "" or _REL_PATH.fullmatch(key)):
            return "A copy's text is named by its path inside the copy."
        if not _copy_text_ok(value):
            return f"A copy's text is one line of at most {TEXT_MAX} characters, with no control character."
    hidden = entry["hidden"]
    if not isinstance(hidden, list) or len(hidden) > COPY_TEXTS_MAX:
        return f"A copy hides at most {COPY_TEXTS_MAX} of its parts, as a list."
    if not all(isinstance(path, str) and _REL_PATH.fullmatch(path) for path in hidden) or len(set(hidden)) != len(hidden):
        return "A copy names each hidden part once, by its path inside the copy."
    return None


def _deleted_entry_error(path_id: Any, entry: Any) -> Optional[str]:
    """Why *entry* is not a valid ``deck.deleted`` entry under *path_id*, or None: exactly ``{"tag"}`` on a path id."""
    if not isinstance(path_id, str) or _PATH_ID.fullmatch(path_id) is None:
        return "That is not an element of this deck."
    if not isinstance(entry, dict) or set(entry) != {"tag"} or not isinstance(entry["tag"], str) \
            or not _TAG_NAME.fullmatch(entry["tag"]):
        return "A deleted element names its lower-case tag."
    return None


def added(story: Any) -> Dict[str, Dict[str, Any]]:
    """The story's ``deck.added``: ``{added_id: entry}``, keeping only valid copies (the deck is not built here), as
    fresh copies. ``{}`` when none."""
    deck = story.get("deck") if isinstance(story, dict) else None
    found = deck.get("added") if isinstance(deck, dict) else None
    if not isinstance(found, dict):
        return {}
    return {k: copy.deepcopy(v) for k, v in found.items() if _added_entry_error(k, v) is None}


def deleted(story: Any) -> Dict[str, Dict[str, str]]:
    """The story's ``deck.deleted``: ``{path_id: {"tag"}}``, keeping only valid entries, as fresh copies. ``{}`` when
    none."""
    deck = story.get("deck") if isinstance(story, dict) else None
    found = deck.get("deleted") if isinstance(deck, dict) else None
    if not isinstance(found, dict):
        return {}
    return {k: {"tag": v["tag"]} for k, v in found.items() if _deleted_entry_error(k, v) is None}


# save_hand_edits takes keyword arguments named ``added`` and ``deleted``, which shadow these two readers there.
_added_of = added
_deleted_of = deleted


def _with_person_map(story: dict, key: str, item_id: str, entry: Optional[dict], current: Dict[str, Any]) -> dict:
    out = copy.deepcopy(story)
    if entry is None:
        current.pop(item_id, None)
    else:
        current[item_id] = copy.deepcopy(entry)
    deck = out.setdefault("deck", {})
    if current:
        deck[key] = current
    else:
        deck.pop(key, None)
    return out


def with_added(story: dict, added_id: Any, entry: Optional[dict], *, _topic_ids: Optional[set] = None) -> dict:
    """A copy of *story* with one copy set in ``deck.added`` (``None`` deletes it, and the last delete removes the key).
    Raises ValueError for a bad id, a bad entry or a topic the deck lacks."""
    if entry is None:
        if not isinstance(added_id, str) or _ADDED_ID.fullmatch(added_id) is None:
            raise ValueError("That is not a copy of this deck.")
    else:
        error = _added_entry_error(added_id, entry)
        if error:
            raise ValueError(error)
    topic_ids = _topic_ids if _topic_ids is not None else {t.id for t in topics(story)}
    if added_id.split("/", 1)[0] not in topic_ids:
        raise ValueError("That is not a copy of this deck.")
    return _with_person_map(story, "added", added_id, entry, added(story))


def with_deleted(story: dict, path_id: Any, entry: Optional[dict], *, _topic_ids: Optional[set] = None) -> dict:
    """A copy of *story* with one built element deleted in ``deck.deleted`` (``None`` shows it again, and the last one
    removes the key). A copy is never deleted here (its ``deck.added`` entry goes instead). Raises ValueError for a bad
    id, a bad entry or a topic the deck lacks."""
    if entry is None:
        if not isinstance(path_id, str) or _PATH_ID.fullmatch(path_id) is None:
            raise ValueError("That is not an element of this deck.")
    else:
        error = _deleted_entry_error(path_id, entry)
        if error:
            raise ValueError(error)
    topic_ids = _topic_ids if _topic_ids is not None else {t.id for t in topics(story)}
    if path_id.split("/", 1)[0] not in topic_ids:
        raise ValueError("That is not an element of this deck.")
    return _with_person_map(story, "deleted", path_id, entry, deleted(story))


def save_layout(session_id: str, layout_id: str, styles: Optional[dict], *,
                expected_version: Optional[int]) -> dict:
    """Save one of a person's moved or resized boxes on the deck owner's story, outside any turn, with no model call.

    Mirrors ``save_text``: a stale ``expected_version`` is ``VersionConflictError``, the version goes up, one
    ``update_slide`` mutation event is recorded against the topic, and no save point is made. Raises
    ``HtmlitStoryNotBuiltError`` when the session has no html-it story, and ValueError for a value ``with_layout``
    refuses or a story that no longer passes its checks. ``styles`` in the answer is the stored entry, or ``None``."""
    from src.api.services.session_manager import VersionConflictError, get_session_manager
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    with get_db_session() as db:
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
        if row is None or owner.slide_deck is None:
            raise HtmlitStoryNotBuiltError(["This deck has no html-it story yet."])
        if expected_version is not None and row.version != expected_version:
            raise VersionConflictError(row.version, expected_version)
        story = with_layout(json.loads(row.story_json), layout_id, styles)
        checked = check_story(story)
        if checked.errors:
            raise ValueError("The deck could not be built with that layout.")
        version = _write(db, owner.id, story)
        record_shared_deck_mutation(
            db,
            requesting_session=session,
            deck_owner=owner,
            deck=owner.slide_deck,
            actor=MutationActor(session.session_id, session.graph_release_id),
            operation="update_slide",
            object_type="deck",
            object_id=layout_id.split("/", 1)[0],
        )
        return {"id": layout_id, "styles": layouts(story).get(layout_id), "version": version}


#: The most elements one hand layout gesture may change (the deck's selection cap, #406's MAX_POINTED).
LAYOUTS_MAX = 20


def _with_layouts(story: dict, items: Any) -> dict:
    """A copy of *story* with every item of *items* (a list of 1 to ``LAYOUTS_MAX`` ``{id, styles}`` with unique ids)
    applied through ``with_layout``. Raises ValueError for the whole batch, with ``with_layout``'s own message for an
    item it refuses."""
    if not isinstance(items, list):
        raise ValueError("A batch of layouts is a list of boxes.")
    if not 1 <= len(items) <= LAYOUTS_MAX:
        raise ValueError(f"A batch of layouts holds 1 to {LAYOUTS_MAX} boxes.")
    for item in items:
        if not isinstance(item, dict) or set(item) != {"id", "styles"}:
            raise ValueError("Each box in a batch names its id and its styles.")
    ids = [item["id"] for item in items if isinstance(item["id"], str)]
    if len(set(ids)) != len(ids):
        raise ValueError("A batch of layouts names each box once.")
    topic_ids = {t.id for t in topics(story)}
    out = story
    for item in items:
        out = with_layout(out, item["id"], item["styles"], _topic_ids=topic_ids)
    return out


def save_layouts(session_id: str, items: Any, *, expected_version: Optional[int]) -> dict:
    """Save one hand layout gesture that changed 2 to 20 boxes (1 is accepted too) in ONE story save, outside any turn,
    with no model call. Mirrors ``save_layout``: one version bump, one ``update_slide`` event per topic touched, no
    save point, the same refusals; any invalid item refuses the whole batch with nothing written. Answers
    ``{"items": [{"id", "styles"}, ...], "version"}``, each ``styles`` the stored entry or ``None``."""
    from src.api.services.session_manager import VersionConflictError, get_session_manager
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    with get_db_session() as db:
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
        if row is None or owner.slide_deck is None:
            raise HtmlitStoryNotBuiltError(["This deck has no html-it story yet."])
        if expected_version is not None and row.version != expected_version:
            raise VersionConflictError(row.version, expected_version)
        story = _with_layouts(json.loads(row.story_json), items)
        checked = check_story(story)
        if checked.errors:
            raise ValueError("The deck could not be built with that layout.")
        version = _write(db, owner.id, story)
        touched: List[str] = []
        for item in items:
            topic = item["id"].split("/", 1)[0]
            if topic not in touched:
                touched.append(topic)
        for topic in touched:
            record_shared_deck_mutation(
                db,
                requesting_session=session,
                deck_owner=owner,
                deck=owner.slide_deck,
                actor=MutationActor(session.session_id, session.graph_release_id),
                operation="update_slide",
                object_type="deck",
                object_id=topic,
            )
        found = layouts(story)
        return {"items": [{"id": item["id"], "styles": found.get(item["id"])} for item in items], "version": version}


def _hand_list(items: Any, value_key: str, what: str) -> list:
    """*items* checked as one list of a hand gesture: a list of at most ``LAYOUTS_MAX`` ``{id, <value_key>}`` with
    string ids, each id once. Raises ValueError."""
    if not isinstance(items, list):
        raise ValueError(f"A hand edit's {what} is a list.")
    if len(items) > LAYOUTS_MAX:
        raise ValueError(f"A hand edit changes at most {LAYOUTS_MAX} elements in its {what}.")
    for item in items:
        if not isinstance(item, dict) or set(item) != {"id", value_key} or not isinstance(item["id"], str):
            raise ValueError(f"Each item of a hand edit's {what} names its id and its {value_key}.")
    ids = [item["id"] for item in items]
    if len(set(ids)) != len(ids):
        raise ValueError(f"A hand edit's {what} names each element once.")
    return items


def _with_hand_edits(story: dict, layout: Any, added_items: Any, deleted_items: Any) -> dict:
    """A copy of *story* with one Duplicate or Delete gesture applied: ``added`` first (``with_added``), then ``layout``
    (``with_layout``), then ``deleted`` (``with_deleted``). Raises ValueError for the whole gesture, with the refusing
    function's own message for an item it refuses."""
    _hand_list(layout, "styles", "layout")
    _hand_list(added_items, "entry", "copies")
    _hand_list(deleted_items, "entry", "deletes")
    if not (layout or added_items or deleted_items):
        raise ValueError("A hand edit changes at least one element.")
    topic_ids = {t.id for t in topics(story)}
    out = story
    for item in added_items:
        out = with_added(out, item["id"], item["entry"], _topic_ids=topic_ids)
    for item in layout:
        out = with_layout(out, item["id"], item["styles"], _topic_ids=topic_ids)
    for item in deleted_items:
        out = with_deleted(out, item["id"], item["entry"], _topic_ids=topic_ids)
    return out


def save_hand_edits(session_id: str, *, layout: Any, added: Any, deleted: Any,
                    expected_version: Optional[int]) -> dict:
    """Save one hand gesture (a Duplicate or a Delete: its copies, layouts and deletes) in ONE story save, outside any
    turn, with no model call. Mirrors ``save_layouts``: one version bump, one ``update_slide`` event per topic touched,
    no save point, the same refusals; any invalid item refuses the whole gesture with nothing written. Each list holds
    at most ``LAYOUTS_MAX`` items with unique ids, and the gesture at least one item. Answers ``{"layout": [{id,
    styles}], "added": [{id, entry}], "deleted": [{id, entry}], "version"}``, each value the stored one or ``None``."""
    from src.api.services.session_manager import VersionConflictError, get_session_manager
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    added_items, deleted_items = added, deleted
    with get_db_session() as db:
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
        if row is None or owner.slide_deck is None:
            raise HtmlitStoryNotBuiltError(["This deck has no html-it story yet."])
        if expected_version is not None and row.version != expected_version:
            raise VersionConflictError(row.version, expected_version)
        story = _with_hand_edits(json.loads(row.story_json), layout, added_items, deleted_items)
        checked = check_story(story)
        if checked.errors:
            raise ValueError("The deck could not be built with that hand edit.")
        version = _write(db, owner.id, story)
        touched: List[str] = []
        for item in [*added_items, *layout, *deleted_items]:
            topic = item["id"].split("/", 1)[0]
            if topic not in touched:
                touched.append(topic)
        for topic in touched:
            record_shared_deck_mutation(
                db,
                requesting_session=session,
                deck_owner=owner,
                deck=owner.slide_deck,
                actor=MutationActor(session.session_id, session.graph_release_id),
                operation="update_slide",
                object_type="deck",
                object_id=topic,
            )
        stored_layout, stored_added, stored_deleted = layouts(story), _added_of(story), _deleted_of(story)
        return {
            "layout": [{"id": item["id"], "styles": stored_layout.get(item["id"])} for item in layout],
            "added": [{"id": item["id"], "entry": stored_added.get(item["id"])} for item in added_items],
            "deleted": [{"id": item["id"], "entry": stored_deleted.get(item["id"])} for item in deleted_items],
            "version": version,
        }


# ---------------------------------------------------------------------------
# A person's look: the design system the deck is dressed in
# ---------------------------------------------------------------------------
def look_id(story: Any) -> Optional[int]:
    """The design system id in ``deck.look``, or None for an absent or misshapen value."""
    deck = story.get("deck") if isinstance(story, dict) else None
    look = deck.get("look") if isinstance(deck, dict) else None
    value = look.get("design_system_id") if isinstance(look, dict) else None
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return None


def with_look(story: dict, design_system_id: Optional[int]) -> dict:
    """A copy of *story* with ``deck.look`` set to the design system, or removed for None. Reads no database."""
    out = copy.deepcopy(story)
    if design_system_id is None:
        deck = out.get("deck")
        if isinstance(deck, dict):
            deck.pop("look", None)
        return out
    if not isinstance(design_system_id, int) or isinstance(design_system_id, bool) or design_system_id < 1:
        raise ValueError("The design system id must be a whole number of 1 or more.")
    deck = out.get("deck")
    if not isinstance(deck, dict):
        deck = out["deck"] = {}
    deck["look"] = {"design_system_id": design_system_id}
    return out


def save_look(session_id: str, design_system_id: Optional[int], *, expected_version: Optional[int]) -> dict:
    """Save which design system dresses the deck (or clear it), outside any turn, with no model call.

    Mirrors ``save_layout``: a stale ``expected_version`` is ``VersionConflictError``, no save point is made, and
    ``HtmlitStoryNotBuiltError`` means no html-it story. A design system that is missing, inactive or the built-in
    html-it one is refused with ValueError."""
    from src.api.services.session_manager import VersionConflictError, get_session_manager
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck
    from src.services import htmlit_brand
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    with get_db_session() as db:
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
        if row is None or owner.slide_deck is None:
            raise HtmlitStoryNotBuiltError(["This deck has no html-it story yet."])
        if expected_version is not None and row.version != expected_version:
            raise VersionConflictError(row.version, expected_version)
        if design_system_id is not None and htmlit_brand.brand_from_design_system(db, design_system_id) is None:
            raise ValueError("That design system is not available. Pick another one.")
        story = with_look(json.loads(row.story_json), design_system_id)
        checked = check_story(story)
        if checked.errors:
            raise ValueError("The deck could not be built with that look.")
        version = _write(db, owner.id, story)
        record_shared_deck_mutation(
            db,
            requesting_session=session,
            deck_owner=owner,
            deck=owner.slide_deck,
            actor=MutationActor(session.session_id, session.graph_release_id),
            operation="write_deck_level",
            object_type="deck",
            object_id=None,
        )
        return {"design_system_id": look_id(story), "version": version}


# ---------------------------------------------------------------------------
# A person's builds level: how many slides reveal one part at a time
# ---------------------------------------------------------------------------
BUILDS_SELECT_LEVELS: tuple = BUILDS_LEVELS


def person_builds_level(story: Any) -> Optional[str]:
    """The level in ``deck.builds_level`` when it is medium, on or off, else None (absent or misshapen)."""
    deck = story.get("deck") if isinstance(story, dict) else None
    value = deck.get("builds_level") if isinstance(deck, dict) else None
    if isinstance(value, str) and value in BUILDS_SELECT_LEVELS:
        return value
    return None


def effective_builds_level(story: Any) -> str:
    """What the deck builds at and the select shows: the person's level, else the story's own ``deck.builds.level``
    when valid, else medium."""
    person = person_builds_level(story)
    if person is not None:
        return person
    return builds_level(story)


def with_builds_level(story: dict, level: str) -> dict:
    """A copy of *story* with ``deck.builds_level`` set. Reads no database and never changes ``deck.builds``."""
    if not isinstance(level, str) or level not in BUILDS_SELECT_LEVELS:
        raise ValueError("The builds level must be medium, on or off.")
    out = copy.deepcopy(story)
    deck = out.get("deck")
    if not isinstance(deck, dict):
        deck = out["deck"] = {}
    deck["builds_level"] = level
    return out


def save_builds_level(session_id: str, level: str, *, expected_version: Optional[int]) -> dict:
    """Save the person's builds level, outside any turn, with no model call and no save point.

    Mirrors :func:`save_look`: a stale ``expected_version`` is ``VersionConflictError`` and
    ``HtmlitStoryNotBuiltError`` means no html-it story."""
    from src.api.services.session_manager import VersionConflictError, get_session_manager
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    with get_db_session() as db:
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
        if row is None or owner.slide_deck is None:
            raise HtmlitStoryNotBuiltError(["This deck has no html-it story yet."])
        if expected_version is not None and row.version != expected_version:
            raise VersionConflictError(row.version, expected_version)
        story = with_builds_level(json.loads(row.story_json), level)
        checked = check_story(story)
        if checked.errors:
            raise ValueError("The deck could not be built with that builds level.")
        version = _write(db, owner.id, story)
        record_shared_deck_mutation(
            db,
            requesting_session=session,
            deck_owner=owner,
            deck=owner.slide_deck,
            actor=MutationActor(session.session_id, session.graph_release_id),
            operation="write_deck_level",
            object_type="deck",
            object_id=None,
        )
        return {"builds_level": level, "version": version}


# ---------------------------------------------------------------------------
# The story from a chat turn
# ---------------------------------------------------------------------------
_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def _parse_json(text: str) -> Optional[Any]:
    text = (text or "").strip()
    for candidate in (text, *(m.group(1) for m in _FENCE.finditer(text))):
        try:
            return json.loads(candidate)
        except ValueError:
            pass
    a, z = text.find("{"), text.rfind("}")
    if 0 <= a < z:
        try:
            return json.loads(text[a:z + 1])
        except ValueError:
            return None
    return None


def story_in_message(message: str) -> Optional[dict]:
    """A message that carries a whole html-it story (for example one Solution
    Builder wrote) is used as is. It must look like a story: title and story.
    A general story is taken when its JSON has ``"mode": "general"`` and a
    non-empty ``topics`` list, and comes back normalized (R-route)."""
    found = _parse_json(message)
    if isinstance(found, dict) and found.get("mode") == "general" and isinstance(found.get("topics"), list) \
            and found["topics"]:
        return GEN.normalize_general(found)
    if isinstance(found, dict) and "title" in found and isinstance(found.get("story"), dict):
        return found
    return None


# ---------------------------------------------------------------------------
# Docs links on every Databricks name
# ---------------------------------------------------------------------------
# html-it's builder links a product's name on the platform topic only when the
# product carries ``docs``, and Tellr's kit patch ``platform_docs.py`` links each
# name in a quiet platform row from the kit's ``NAME_DOCS``. Both come from this
# one list. A name gets a link when Databricks documents it as a Databricks
# feature; another vendor's product or a client's own system is not listed and
# shows without a link. This rule is Databricks-specific, so a later setting can
# turn it off.
#
# Each entry: the canonical name, its AWS page, its Azure page, and the other
# names it goes by. Every page was fetched live on 2026-12-11 with no redirect
# followed: each answered 200, AWS titles end "| Databricks on AWS", Azure
# titles end "| Microsoft Learn" and name " - Azure Databricks" (Azure Databricks docs live
# on Microsoft Learn; docs.databricks.com/azure/en/ redirects to a 404). The
# title of each page is in the comment above its entry, AWS first. Add a page
# only after the same check; tests/unit/test_htmlit_product_docs.py's network
# test checks them all again.
AWS_DOCS = "https://docs.databricks.com/aws/en/"
AZURE_DOCS = "https://learn.microsoft.com/en-us/azure/databricks/"
DOCS_CLOUDS = ("aws", "azure")

_A, _Z = AWS_DOCS, AZURE_DOCS
_PRODUCT_DOC_ENTRIES: Tuple[Tuple[str, str, Optional[str], Tuple[str, ...]], ...] = (
    # "What is Unity Catalog?" / "What is Unity Catalog?"
    ("Unity Catalog", _A + "data-governance/unity-catalog/", _Z + "data-governance/unity-catalog/", ("UC",)),
    # "Row filters and column masks" / "Row filters and column masks"
    ("Row filters and column masks", _A + "data-governance/unity-catalog/filters-and-masks/",
     _Z + "data-governance/unity-catalog/filters-and-masks/",
     ("Row filters", "Column masks", "Row filters and masks")),
    # "Audit log reference" / "Diagnostic log reference" (Azure's name for the same log)
    ("Audit logs", _A + "admin/account-settings/audit-logs", _Z + "admin/account-settings/audit-logs",
     ("Audit log", "Audit logging")),
    # "System tables reference" / "System tables reference"
    ("System tables", _A + "admin/system-tables/", _Z + "admin/system-tables/", ()),
    # "Create and manage classic compute policies" / the same
    ("Compute policies", _A + "admin/clusters/policies", _Z + "admin/clusters/policies", ("Cluster policies",)),
    # "Configure classic private connectivity to Databricks" / "Private Link concepts"
    ("Private Link", _A + "security/network/classic/privatelink",
     _Z + "security/network/concepts/privatelink-concepts", ("PrivateLink", "AWS PrivateLink")),
    # "Customer-managed keys for encryption" / the same
    ("Customer-managed keys", _A + "security/keys/customer-managed-keys", _Z + "security/keys/customer-managed-keys",
     ("Customer managed keys", "CMK")),
    # "Genie" / "Genie"
    ("Genie", _A + "genie/", _Z + "genie/", ()),
    # "Genie Agents" / "Genie Agents"
    ("Genie Agents", _A + "genie-agents/", _Z + "genie-agents/", ("Genie Agent", "Genie space", "Genie spaces")),
    # "Genie One" / "Genie One"
    ("Genie One", _A + "genie-one/", _Z + "genie-one/", ()),
    # "Genie Code" / "Genie Code"
    ("Genie Code", _A + "genie-code/", _Z + "genie-code/", ()),
    # "Dashboards" / "Dashboards"
    ("AI/BI dashboards", _A + "dashboards/", _Z + "dashboards/", ("AI/BI dashboard", "Dashboards", "Dashboard")),
    # "Genie Ontology" / "Genie Ontology"
    ("Genie Ontology", _A + "genie/genie-ontology", _Z + "genie/genie-ontology/", ()),
    # "Develop agents on Databricks" / "Develop agents on Azure Databricks"
    ("Agent Bricks", _A + "agents", _Z + "agents/", ()),
    # "Use Knowledge Assistant to create a high-quality chatbot over your documents" / the same
    ("Knowledge Assistant", _A + "agents/agent-bricks/knowledge-assistant",
     _Z + "agents/agent-bricks/knowledge-assistant", ()),
    # "Use Supervisor Agent to create a coordinated multi-agent system (legacy)" / the same. Supervisor Agent is
    # itself a legacy offering ("not recommended for new systems"), and this is the only page about it on either
    # cloud: there is no newer Supervisor Agent page to choose.
    ("Supervisor agent", _A + "agents/agent-bricks/multi-agent-supervisor",
     _Z + "agents/agent-bricks/multi-agent-supervisor", ()),
    # "Databricks Apps" / "Databricks Apps"
    ("Databricks Apps", _A + "dev-tools/databricks-apps/", _Z + "dev-tools/databricks-apps/", ("Databricks App",)),
    # "Lakebase Postgres" / "Lakebase Postgres"
    ("Lakebase", _A + "oltp/projects", _Z + "oltp/projects/", ("Lakebase Postgres",)),
    # "Spark Declarative Pipelines on Lakeflow" / the same
    ("Lakeflow pipelines", _A + "ldp/", _Z + "ldp/",
     ("Lakeflow pipeline", "Lakeflow Declarative Pipelines", "Lakeflow Spark Declarative Pipelines",
      "Spark Declarative Pipelines", "Delta Live Tables", "DLT")),
    # "Lakeflow Jobs" / "Lakeflow Jobs"
    ("Lakeflow Jobs", _A + "jobs/", _Z + "jobs/", ("Lakeflow Job", "Databricks Jobs")),
    # "Lakeflow Connect connector concepts" / the same
    ("Lakeflow Connect", _A + "ingestion/lakeflow-connect/", _Z + "ingestion/lakeflow-connect/", ()),
    # "Data engineering with Databricks" / the same
    ("Lakeflow", _A + "data-engineering/", _Z + "data-engineering/", ()),
    # "Zerobus Ingest overview" / the same
    ("Zerobus Ingest", _A + "ingestion/zerobus-overview", _Z + "ingestion/zerobus-overview", ("Zerobus",)),
    # "What is a data lakehouse?" / the same
    ("Lakehouse", _A + "lakehouse/", _Z + "lakehouse/", ()),
    # "What is Delta Lake in Databricks?" / "What is Delta Lake in Azure Databricks?"
    ("Delta Lake", _A + "delta/", _Z + "delta/", ("Delta tables", "Delta")),
    # "What is Apache Iceberg in Databricks?" / "What is Apache Iceberg in Azure Databricks?"
    ("Apache Iceberg", _A + "iceberg/", _Z + "iceberg/", ("Iceberg", "Iceberg tables")),
    # "Data warehousing on Databricks" / "Data warehousing on Azure Databricks" (Learn's title carries the section
    # breadcrumb: "... - Azure Databricks - Databricks SQL | Microsoft Learn")
    ("Databricks SQL", _A + "sql/", _Z + "sql/", ("DBSQL", "SQL warehouse", "SQL warehouses")),
    # "Model Serving" / "Model Serving"
    ("Model Serving", _A + "machine-learning/model-serving/", _Z + "machine-learning/model-serving/",
     ("Mosaic AI Model Serving",)),
    # "Databricks AI Search" / the same (the page reads "formerly Databricks Vector Search")
    ("Vector Search", _A + "ai-search/ai-search", _Z + "ai-search/ai-search",
     ("AI Search", "Databricks AI Search", "Mosaic AI Vector Search")),
    # "MLflow on Databricks" / the same
    ("MLflow", _A + "mlflow/", _Z + "mlflow/", ("Managed MLflow",)),
    # "What is OpenSharing?" / the same
    ("OpenSharing", _A + "opensharing", _Z + "opensharing/", ("Delta Sharing",)),
    # "Unity Catalog metric views" / the same
    ("Metric views", _A + "uc-semantics/metric-views", _Z + "uc-semantics/metric-views/",
     ("Metric view", "Unity Catalog metric views")),
    # "Connect to serverless compute" / the same
    ("Serverless compute", _A + "compute/serverless/", _Z + "compute/serverless/", ("Serverless",)),
    # "AI governance with Unity Gateway" / the same
    ("Unity Gateway", _A + "ai-gateway/", _Z + "ai-gateway/", ("Unity AI Gateway", "AI Gateway")),
    # "Groups" / "Groups"
    ("Groups", _A + "admin/users-groups/groups", _Z + "admin/users-groups/groups", ("Account groups",)),
    # "Manage privileges in Unity Catalog" / the same
    ("Privileges", _A + "data-governance/unity-catalog/manage-privileges/",
     _Z + "data-governance/unity-catalog/manage-privileges/",
     ("Grants and privileges", "Grants", "Unity Catalog privileges")),
    # "Workspace-catalog binding" / the same (the AWS page catalogs/binding redirects here)
    ("Workspace-catalog binding", _A + "data-governance/unity-catalog/access-control/workspace-catalog-binding",
     _Z + "data-governance/unity-catalog/access-control/workspace-catalog-binding",
     ("Catalog to workspace binding", "Workspace binding")),
    # "Governed tags" / "Governed tags"
    ("Governed tags", _A + "admin/governed-tags/", _Z + "admin/governed-tags/", ()),
    # "Attribute-based access control in Unity Catalog" / the same
    ("ABAC policies", _A + "data-governance/unity-catalog/abac/", _Z + "data-governance/unity-catalog/abac/",
     ("ABAC", "Attribute-based access control")),
)

#: Canonical product name -> its AWS docs page (checked 2026-12-11).
PRODUCT_DOCS: Dict[str, str] = {name: aws for name, aws, _azure, _aliases in _PRODUCT_DOC_ENTRIES}


def _keyed(text: str) -> Tuple[str, List[int]]:
    """*text* as a matching key (casefolded, ``-`` read as a space, whitespace collapsed) and, for each key
    character, the index of the character of *text* it came from."""
    out: List[str] = []
    where: List[int] = []
    space = True
    for i, ch in enumerate(text):
        if ch == "-" or ch.isspace():
            if not space:
                out.append(" ")
                where.append(i)
                space = True
            continue
        for c in ch.casefold():
            out.append(c)
            where.append(i)
        space = False
    if out and out[-1] == " ":
        out.pop()
        where.pop()
    return "".join(out), where


def _doc_key(name: str) -> str:
    return _keyed(name)[0]


# Each name and alias's key -> its entry's index, and one whole-phrase pattern per key.
_ENTRY_BY_KEY: Dict[str, int] = {
    _doc_key(n): i for i, (name, _aws, _azure, aliases) in enumerate(_PRODUCT_DOC_ENTRIES) for n in (name, *aliases)
}
_KEY_PATTERNS = [(re.compile(rf"(?<!\w){re.escape(k)}(?!\w)"), i) for k, i in _ENTRY_BY_KEY.items()]


def _registry_matches(text: str) -> List[Tuple[int, int, int]]:
    """Every registry name or alias in *text* as a whole phrase, ``(start, end, entry index)`` on *text* itself, in
    order. A match lying inside a longer match's span is dropped ("Lakeflow" inside "Lakeflow pipelines")."""
    key, where = _keyed(text)
    found = [(m.start(), m.end(), i) for pattern, i in _KEY_PATTERNS for m in pattern.finditer(key)]
    kept = [f for f in found
            if not any(o[0] <= f[0] and f[1] <= o[1] and (o[1] - o[0]) > (f[1] - f[0]) for o in found)]
    return sorted({(where[s], where[e - 1] + 1, i) for s, e, i in kept})


def _entry_of(name: Any) -> Optional[int]:
    """The registry entry a name places in (contract C3): its exact key, else the one entry all its whole-phrase
    matches belong to. None for no match or matches of two entries."""
    if not isinstance(name, str):
        return None
    key = _doc_key(name)
    if not key:
        return None
    if key in _ENTRY_BY_KEY:
        return _ENTRY_BY_KEY[key]
    entries = {i for _s, _e, i in _registry_matches(name)}
    return entries.pop() if len(entries) == 1 else None


def _page(entry: int, cloud: str) -> Optional[str]:
    _name, aws, azure, _aliases = _PRODUCT_DOC_ENTRIES[entry]
    return azure if cloud == "azure" else aws


def docs_page(name: Any, cloud: str = "aws") -> Optional[str]:
    """The docs page Tellr links *name* to on *cloud*'s docs (``"aws"`` or ``"azure"``), or None when the name is
    not listed: no registry name in it, or names of two different entries."""
    entry = _entry_of(name)
    return None if entry is None else _page(entry, cloud)


def docs_cloud(story: Any) -> str:
    """The deck's docs cloud: ``story["deck"]["docs_cloud"]`` when it is ``"aws"`` or ``"azure"``, else ``"aws"``.
    ``check_story(..., links=True)`` refuses any other value."""
    deck = story.get("deck") if isinstance(story, dict) else None
    value = deck.get("docs_cloud") if isinstance(deck, dict) else None
    return value if isinstance(value, str) and value in DOCS_CLOUDS else "aws"


def name_docs() -> Dict[str, Dict[str, str]]:
    """Every registry name and alias -> its page, per cloud: what the kit's ``NAME_DOCS`` is filled with."""
    out: Dict[str, Dict[str, str]] = {cloud: {} for cloud in DOCS_CLOUDS}
    for i, (name, _aws, _azure, aliases) in enumerate(_PRODUCT_DOC_ENTRIES):
        for cloud in DOCS_CLOUDS:
            page = _page(i, cloud)
            if page:
                for n in (name, *aliases):
                    out[cloud][n] = page
    return out


def with_general_link_docs(story: Any, *, databricks: bool) -> Any:
    """A general story with its topic links' docs pages set by exact name, only on a Databricks install.

    On a marked install (*databricks* True) a topic link whose label's exact key is a registry key gets that
    entry's page for the deck's cloud. Only the exact key counts, never a whole-phrase match, so "Community groups"
    keeps its URL. Every other link, and every story on an unmarked install, is kept as written. It never raises
    and the argument is not changed."""
    if not databricks or not isinstance(story, dict) or not isinstance(story.get("topics"), list):
        return story
    cloud = docs_cloud(story)
    out = copy.deepcopy(story)
    for topic in out["topics"]:
        links = topic.get("links") if isinstance(topic, dict) else None
        if not isinstance(links, list):
            continue
        for link in links:
            if not isinstance(link, dict) or not isinstance(link.get("label"), str):
                continue
            entry = _ENTRY_BY_KEY.get(_doc_key(link["label"]))
            page = _page(entry, cloud) if entry is not None else None
            if page:
                link["url"] = page
    return out


def with_product_docs(story: Any, *, keep_from: Any = None, databricks: bool = False) -> Any:
    """A copy of *story* with every product's ``docs`` set from its name (contract C4).

    A listed name (:func:`docs_page` gives a page for the deck's cloud) gets that page, whatever URL was there. An
    unlisted name loses ``docs``, except a person's own link: when *keep_from* has a product with the same name
    (by key) and the same ``docs``, it stays. A model answer passes the stored story, a paste and a Story view
    save pass themselves. Anything that is not a story with a list of products is returned unchanged. It never
    raises, and neither argument is changed. A general story takes the narrow link rule of
    :func:`with_general_link_docs` instead (*databricks* is the install marker, passed in); a preset story ignores
    *databricks*."""
    if GEN.is_general(story):
        return with_general_link_docs(story, databricks=databricks)
    if not isinstance(story, dict) or not isinstance(story.get("products"), list):
        return story
    out = copy.deepcopy(story)
    cloud = docs_cloud(out)
    kept: Dict[str, set] = {}
    if isinstance(keep_from, dict) and isinstance(keep_from.get("products"), list):
        for p in keep_from["products"]:
            if isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("docs"), str):
                kept.setdefault(_doc_key(p["name"]), set()).add(p["docs"])
    for product in out["products"]:
        if not isinstance(product, dict):
            continue
        name, docs = product.get("name"), product.get("docs")
        page = docs_page(name, cloud)
        if page:
            product["docs"] = page
        elif not (isinstance(name, str) and isinstance(docs, str) and docs in kept.get(_doc_key(name), ())):
            product.pop("docs", None)
    return out


def docs_gaps(story: Any) -> List[str]:
    """The product names with no docs page in Tellr's list that end with no link, in product order, the first
    spelling once per name. A person's own link kept on an unlisted name is no gap. A general story has none."""
    if GEN.is_general(story):
        return []
    if not isinstance(story, dict) or not isinstance(story.get("products"), list):
        return []
    cloud, seen, out = docs_cloud(story), set(), []
    for p in story["products"]:
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) or p.get("docs"):
            continue
        key = _doc_key(p["name"])
        if docs_page(p["name"], cloud) is None and key and key not in seen:
            seen.add(key)
            out.append(p["name"])
    return out


def _docs_errors(story: dict) -> List[str]:
    """The ``links=True`` checks on the story: its docs cloud, and every listed name linked to its own page. A general
    story has only the docs cloud check (ruling R-docs), even when it carries a stray ``products`` list."""
    deck = story.get("deck")
    if isinstance(deck, dict) and "docs_cloud" in deck and not (
            isinstance(deck["docs_cloud"], str) and deck["docs_cloud"] in DOCS_CLOUDS):
        return ['deck/docs_cloud: must be "aws" or "azure"']
    if GEN.is_general(story):
        return []
    products = story.get("products")
    if not isinstance(products, list):
        return []
    cloud, errors = docs_cloud(story), []
    for i, p in enumerate(products):
        if not isinstance(p, dict):
            continue
        page = docs_page(p.get("name"), cloud)
        if page and p.get("docs") != page:
            errors.append(f'products/{i}/docs: "{p["name"]}" must link to its page in Tellr\'s list, {page}')
    return errors


class _PlatformRows(HTMLParser):
    """The ``.layer`` rows of a platform section: each row's kind (``used`` or ``quiet``) and its ``.lp`` parts in
    order, a part being ``("text", s)`` or ``("a", text, href)``. Markup inside ``.lp`` other than links is read
    as its text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: List[Dict[str, Any]] = []
        self._row: Optional[Dict[str, Any]] = None
        self._lp_depth = 0  # >0 while inside the row's .lp span
        self._link: Optional[list] = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if self._lp_depth:
            if tag == "span":
                self._lp_depth += 1
            if tag == "a" and self._link is None:
                self._link = ["a", "", a.get("href") or ""]
            return
        if tag == "div" and "layer" in classes:
            self._row = {"kind": "used" if "used" in classes else "quiet", "parts": []}
            self.rows.append(self._row)
        elif tag == "span" and "lp" in classes and self._row is not None:
            self._lp_depth = 1

    def handle_endtag(self, tag):
        if not self._lp_depth:
            return
        if tag == "a" and self._link is not None:
            self._row["parts"].append(tuple(self._link))
            self._link = None
        elif tag == "span":
            self._lp_depth -= 1
            if not self._lp_depth:
                self._row = None

    def handle_data(self, data):
        if not self._lp_depth:
            return
        if self._link is not None:
            self._link[1] += data
        else:
            self._row["parts"].append(("text", data))


def _platform_rows(deck_html: str) -> List[Dict[str, Any]]:
    sections = topic_sections(deck_html)
    if "platform" not in sections:
        return []
    parser = _PlatformRows()
    parser.feed(sections["platform"])
    parser.close()
    return parser.rows


def topic_sections(deck_html: str) -> Dict[str, str]:
    """Each topic's ``<section>`` of a built deck, byte for byte, by topic id, in deck order."""
    out: Dict[str, str] = {}
    for m in _SECTION.finditer(deck_html):
        sid = _ATTR("data-slide-id").search(m.group(1))
        if sid:
            out[sid.group(1)] = m.group(0)
    return out


def platform_links(deck_html: str) -> Dict[str, str]:
    """Every linked name in the platform topic's rows, its visible text (whitespace collapsed) -> its ``href``, in
    deck order. A deck with no platform topic gives ``{}``."""
    out: Dict[str, str] = {}
    for row in _platform_rows(deck_html):
        for part in row["parts"]:
            if part[0] == "a":
                out.setdefault(" ".join(part[1].split()), part[2])
    return out


def _platform_link_errors(deck_html: str, cloud: str) -> List[str]:
    """Every registry name on the built platform topic that is not inside a link to its own page (contract C6).

    A quiet row is html-it's own names, so every registry name in its plain text counts. A used row is the story's
    products, joined by a dot: a plain product counts only when its whole name is listed, so an unlisted product
    (gentle, contract C4) is never an error. A link on a name the list does not hold is a person's own."""
    errors: List[str] = []
    for row in _platform_rows(deck_html):
        for part in row["parts"]:
            if part[0] == "a":
                text = " ".join(part[1].split())
                page = docs_page(text, cloud)
                if page and part[2] != page:
                    errors.append(f'platform: "{text}" has no docs link')
                continue
            text = part[1]
            if row["kind"] == "quiet":
                names = [text[s:e] for s, e, _i in _registry_matches(text)]
            else:
                names = [n for n in (x.strip() for x in text.split("·")) if n and docs_page(n, cloud)]
            errors += [f'platform: "{" ".join(n.split())}" has no docs link' for n in names]
    return list(dict.fromkeys(errors))


def _docs_list() -> str:
    return "\n".join(
        f"- {name}" + (f" (also: {', '.join(aliases)})" if aliases else "")
        for name, _aws, _azure, aliases in _PRODUCT_DOC_ENTRIES
    )


def _positioning_names() -> Tuple[List[str], List[str]]:
    pack = json.loads((KIT / "positioning_data.json").read_text(encoding="utf-8"))
    verticals = [v["vertical"] for v in pack.get("verticals", [])]
    layers = [f'{l["layer"]} (answers: {", ".join(l.get("answers") or [])})' for l in pack.get("layers", [])]
    return verticals, layers


WRITE_RULES = """\
You write ONE html-it story file, demo_story.json, for a Databricks presenter.
html-it's own builder turns it into the whole deck, its presenter view and a
talk-track runbook. You write only the story: never HTML, never styles.

Follow html-it's story guide, its JSON Schema, and its worked example below.
- Choose "mode": "demo" only when the REQUEST describes a live demo with acts
  (what is clicked and shown). Otherwise choose "mode": "pov", a point of view
  with no live demo, and leave out "acts".
- Use only names, figures and dates that are in the REQUEST and DATA. Mark
  synthetic or example figures "illustrative": true. Never invent a customer
  figure.
- "vertical" is exactly one of the VERTICALS below, or left out in POV mode
  when none fits. Each product's "layer" is one of the LAYERS below, and its
  "c" one of the C's that layer answers.
- Name each product by a PRODUCT DOCS name where one fits. Tellr sets every
  docs link from the name, so never write "docs". A product with no listed
  name shows without a link.
- Set "deck.docs_cloud": "azure" only when the REQUEST asks for Azure
  Databricks docs. Otherwise leave it out: the links go to the AWS docs.
- Write the optional "deck" block: a "title_lead" and "title_accent" for each
  topic, as a conclusion about this story, short spoken lines, and a
  "glossary" for every domain acronym the story uses.
- Short plain sentences, no dashes, no hype words. Never name a person's pay.
- Write "deck.whole_say" for every topic that has builds: two to four short
  spoken beats for the slide shown whole, ending on the topic's settled
  question. Key each entry by the topic's id.
- Write "deck.builds". Use "level": "medium" unless the REQUEST asks for builds
  on every slide ("on") or for no builds ("off").
- With "medium", list in "topics" at most two topic ids whose builds carry the
  message. Every other topic shows whole, and the presenter reads its whole_say.
- Choose only from big-picture, story, live-demo, one-decision and platform.
  Never list title, intro, phases, close or end.
- Choose a topic only when it is a story turn (a later card changes how the
  earlier ones read, such as the signal and then the stakes) or when it reveals
  something new to this audience.
- Prefer the topic that carries the story's main turn. one-decision and
  platform reveal items of equal weight, so choose them only when one of their
  parts is new to this audience.
- Still write deck.whole_say for every topic that has builds in the full deck.
  It is the script for every topic that shows whole.
- Use only names and figures from DATA and REQUEST. Never invent one.

Return ONLY the JSON object. No prose, no code fences.
"""

REVISE_RULES = """\
Revise the html-it story below to do what the REQUEST asks. Keep everything
the request does not touch exactly as it is, and keep every rule above.
When CHANGES names target positions, they are topics in deck order, counting
from 0. Change those topics and keep every other topic exactly as it is.
deck.lines holds lines a person wrote for the presenter. Keep it exactly as it
is; it overrides the line it names, so write the rest around it.
Keep "deck.builds" exactly as it is unless the REQUEST asks to change which
slides build, or to build every slide or none.
Return ONLY the full revised JSON object, in the same shape. No prose, no code
fences.
"""


def build_prompt(payload: dict, errors: Optional[List[str]] = None) -> str:
    """The story writer's whole prompt, from the payload ``story_writer.story_payload`` builds.

    The payload's keys are ``request``, ``outline``, ``changes``, ``data``,
    ``architect_message`` and ``current_story``. With a current story the prompt
    asks for a revision (and carries ``changes`` when the architect named any);
    without one it carries the architect's outline. *errors* is the retry's
    feedback: every check problem from the last answer."""
    verticals, layers = _positioning_names()
    parts = [
        WRITE_RULES,
        "VERTICALS:\n" + "\n".join(f"- {v}" for v in verticals),
        "LAYERS:\n" + "\n".join(f"- {l}" for l in layers),
        "PRODUCT DOCS (the names Tellr links to their own docs pages; \"also\" lists other names for the same product):\n" + _docs_list(),
        "HTML-IT STORY GUIDE (DEMO_PACKAGE.md):\n" + (KIT / "DEMO_PACKAGE.md").read_text(encoding="utf-8"),
        "JSON SCHEMA (demo_story.schema.json):\n" + (KIT / "demo_story.schema.json").read_text(encoding="utf-8"),
        "WORKED EXAMPLE, POV MODE (examples/pov-package/pov_story.json), for a deck with no live demo."
        " Copy its shape, never its facts:\n"
        + (KIT / "examples" / "pov-package" / "pov_story.json").read_text(encoding="utf-8"),
        "WORKED EXAMPLE, DEMO MODE (examples/demo-package/demo_story.json), only for a source that describes"
        " a live demo with acts. Copy its shape, never its facts:\n"
        + (KIT / "examples" / "demo-package" / "demo_story.json").read_text(encoding="utf-8"),
    ]
    current = payload.get("current_story")
    if current is not None:
        parts += [REVISE_RULES, "CURRENT STORY:\n" + json.dumps(current, indent=1)]
        if payload.get("changes"):
            parts.append("CHANGES:\n" + json.dumps(payload["changes"], indent=1))
    elif payload.get("outline"):
        parts.append("OUTLINE (the architect's plan; follow its order and points):\n"
                     + json.dumps(payload["outline"], indent=1))
    parts += [
        "REQUEST:\n" + (payload.get("request") or ""),
        "WHAT THE ARCHITECT TOLD THE USER:\n" + (payload.get("architect_message") or ""),
        "DATA:\n" + json.dumps(payload.get("data") or {}, indent=1),
    ]
    if errors:
        parts.append("Your last answer did not build. Fix every one of these and return the whole story again:\n"
                     + "\n".join(f"- {e}" for e in errors))
    return "\n\n".join(parts)
