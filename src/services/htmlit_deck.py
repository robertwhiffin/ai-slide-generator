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
   message that already is a story (a tool such as Solution Builder hands one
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
   loaded in process the way Enrich loads them (``modules/pov_deck.py``).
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
import pathlib
import re
import sys
import threading
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel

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
            _kit.update(mods)
    return _kit


def kit_version() -> str:
    m = re.search(r"^\| Version \| ([^|]+?) \|", (KIT / "PROVENANCE.md").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "unknown"


def _schema() -> dict:
    return json.loads((KIT / "demo_story.schema.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Build and check
# ---------------------------------------------------------------------------
def _key(story: dict) -> str:
    body = json.dumps(story, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(body).hexdigest() + ":" + kit_version()


def _build_all(story: dict) -> dict:
    k = kit()
    try:
        deck_html = _with_lines_block(k["deck"].build(story, PRESENTER_NAME), lines(story))
        deck_html = _with_text_block(deck_html, texts(story))
        return {"deck.html": _with_layout_block(deck_html, layouts(story)),
                "runbook.html": k["runbook"].render(story, "deck.html")}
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


def branded(story: dict, html: str, *, db=None, fonts: bool = True) -> str:
    """*html* with the look the story names (``deck.look``), or unchanged.

    A story with no look touches no database. A design system that is gone, inactive or the html-it row, or a
    database error, leaves html-it's own look: a deck keeps serving rather than failing. The build cache never holds
    the branded copy. With ``fonts=False`` the look's ``@font-face`` rules are left out (its colours, font family
    and logo stay): a topic thumbnail needs no web font."""
    ds_id = look_id(story)
    if ds_id is None:
        return html
    from src.services import htmlit_brand

    try:
        if db is not None:
            brand = htmlit_brand.brand_from_design_system(db, ds_id)
        else:
            from src.core.database import get_db_session

            with get_db_session() as s:
                brand = htmlit_brand.brand_from_design_system(s, ds_id)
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
    deck_html = branded(story, render(story, "deck.html"))
    saved = lines(story)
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


def check_story(story: Any) -> StoryCheck:
    """Schema, link schemes and both builds make ``errors``; whole-slide
    script gaps and stray ``deck.whole_say`` keys make ``gaps``."""
    if not isinstance(story, dict):
        return StoryCheck(["the story must be one JSON object"], [])
    import jsonschema

    validator = jsonschema.Draft202012Validator(_schema())
    errors = []
    for err in sorted(validator.iter_errors(story), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in err.absolute_path) or "(top level)"
        errors.append(f"{where}: {err.message[:MAX_ERROR_CHARS]}")
    errors += _url_errors(story)
    if errors:
        return StoryCheck(errors, [])
    try:
        deck = render(story, "deck.html")
        render(story, "runbook.html")
    except ValueError as exc:
        return StoryCheck([f"build: {exc}"], [])
    ids = [t.id for t in topics_from_deck(deck)]
    gaps = [f"{sid}: no whole-slide script (deck.whole_say)" for sid in kit()["deck"].whole_say_gaps(deck)]
    stray = sorted(set(((story.get("deck") or {}).get("whole_say") or {})) - set(ids))
    gaps += [f"whole_say.{k}: names no topic in the deck" for k in stray]
    return StoryCheck([], gaps)


def warnings(story: dict) -> List[str]:
    """html-it's own story warnings plus its prose lint's hard findings. Shown, never enforced."""
    k = kit()
    out = list(k["deck"].story_warnings(story))
    for which in ("deck.html", "runbook.html"):
        try:
            text = k["lint"]._strip_html(render(story, which))
        except ValueError:
            continue
        for f in k["lint"].lint_text(text):
            if f.get("severity") == "hard":
                out.append(f"{which.split('.')[0]}: {f['rule']} \"{f['match']}\"")
    return list(dict.fromkeys(out))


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
    deck = bake_lines(render(story, "deck.html"), lines(story))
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


def with_line(story: dict, line_id: Any, text: Any) -> dict:
    """A copy of *story* with one line set in ``deck.lines``, as plain text. An empty (or blank) text deletes the
    key, and the last one deletes the map, so the line falls back to the model's. Raises ValueError for an id the
    built deck does not have, a text that is not a string, or one over ``LINE_MAX`` characters."""
    if not isinstance(line_id, str) or not _LINE_ID.match(line_id):
        raise ValueError("That is not a line of this deck.")
    if not isinstance(text, str):
        raise ValueError("A line is plain text.")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > LINE_MAX:
        raise ValueError(f"A line is at most {LINE_MAX} characters.")
    if line_id not in line_ids(render(story, "deck.html")):
        raise ValueError("That is not a line of this deck.")
    out = copy.deepcopy(story)
    deck = out.setdefault("deck", {})
    found = dict(lines(out))
    if text.strip():
        found[line_id] = text
    else:
        found.pop(line_id, None)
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
    match = _TEXT_ID.fullmatch(text_id) if isinstance(text_id, str) else None
    if match is None:
        raise ValueError("That is not text of this deck.")
    if not isinstance(old, str) or not isinstance(text, str):
        raise ValueError("Slide text is plain text.")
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


def keep_lines(story: dict, current: Optional[dict], *, pasted: bool) -> dict:
    """*story* with the stored story's lines put back: a model never replaces, adds or drops a person's line.

    A written or revised story keeps only the stored lines; any ``deck.lines`` the model wrote goes. A pasted story
    keeps its own lines under the stored ones. A stored line whose id the new deck no longer has is dropped."""
    stored = lines(current)
    own = lines(story) if pasted else {}
    merged = {**own, **stored}
    out = copy.deepcopy(story)
    deck = out.get("deck")
    if not isinstance(deck, dict):
        return out
    deck.pop("lines", None)
    if merged:
        valid = line_ids(render(out, "deck.html"))
        merged = {k: v for k, v in merged.items() if k in valid}
    if merged:
        deck["lines"] = merged
    return out


# Keys under the story's ``deck`` object that hold a person's own edits. A model turn never writes, drops or
# changes them, and the Story view never shows or writes them.
PERSON_EDIT_KEYS: tuple = ("lines", "text", "layout", "look")

# The most JSON a saved story edit may carry (bytes).
STORY_EDIT_MAX_BYTES = 262144


def keep_person_edits(story: dict, current: Optional[dict], *, pasted: bool) -> dict:
    """*story* with every stored person edit put back: ``keep_lines`` first, then each other ``PERSON_EDIT_KEYS`` key.

    A stored value replaces whatever the new story has. A key the stored story lacks is removed from a written story,
    and a pasted story keeps its own value for it. Neither argument is changed."""
    stored_deck = current.get("deck") if isinstance(current, dict) else None
    stored_deck = stored_deck if isinstance(stored_deck, dict) else {}
    base = copy.deepcopy(story)
    if any(k in stored_deck for k in PERSON_EDIT_KEYS) and not isinstance(base.get("deck"), dict):
        base["deck"] = {}
    out = keep_lines(base, current, pasted=pasted)
    deck = out.get("deck")
    if not isinstance(deck, dict):
        return out
    for key in PERSON_EDIT_KEYS:
        if key == "lines":
            continue
        if key in stored_deck:
            deck[key] = copy.deepcopy(stored_deck[key])
        elif not pasted:
            deck.pop(key, None)
    return out


def story_for_editing(story: dict) -> dict:
    """A copy of *story* without any person edit under ``deck``: what the Story view shows and saves."""
    out = copy.deepcopy(story)
    deck = out.get("deck") if isinstance(out, dict) else None
    if isinstance(deck, dict):
        for key in PERSON_EDIT_KEYS:
            deck.pop(key, None)
    return out


def save_story_edit(session_id: str, story: dict, *, expected_version: Optional[int]) -> dict:
    """Save an edited story on the deck owner, outside any turn, with no model call and no save point.

    Mirrors :func:`save_line`: the owner hop, a stale ``expected_version`` is ``VersionConflictError``, and
    ``HtmlitStoryNotBuiltError`` when there is no story. The edit is checked as sent (``ValueError`` carrying the
    check's errors), then the stored person edits are put back over it. Returns ``{"version": int}``."""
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
        checked = check_story(story)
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
        story = with_line(json.loads(row.story_json), line_id, text)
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
        return {"id": line_id, "text": lines(story).get(line_id, ""), "version": version}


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
#: The properties a layout entry may hold, each a whole number of canvas px (the 1360x765 canvas).
LAYOUT_PROPERTIES = ("translate", "width", "height")
# The deck's own value rules (box_layout.py): canonical whole numbers, no "+", no leading zero, never "-0".
_LAYOUT_TRANSLATE = re.compile(r"^(0|-?[1-9][0-9]{0,3})px (0|-?[1-9][0-9]{0,3})px$")
_LAYOUT_SIZE = re.compile(r"^([1-9][0-9]{0,3})px$")


def _layout_value_ok(prop: Any, value: Any) -> bool:
    """Whether *value* is a valid layout value for *prop*: a translate within +-1360 by +-765 canvas px, a width of 8
    to 1360 px or a height of 8 to 765 px."""
    if not isinstance(value, str):
        return False
    if prop == "translate":
        m = _LAYOUT_TRANSLATE.fullmatch(value)
        return bool(m) and abs(int(m.group(1))) <= 1360 and abs(int(m.group(2))) <= 765
    if prop in ("width", "height"):
        m = _LAYOUT_SIZE.fullmatch(value)
        return bool(m) and 8 <= int(m.group(1)) <= (1360 if prop == "width" else 765)
    return False


def layouts(story: Any) -> Dict[str, Dict[str, str]]:
    """The story's ``deck.layout``: ``{id: {prop: value}}``, keeping only string ids with object values, and in each
    only ``translate``, ``width`` and ``height`` holding a valid value. An entry left empty is dropped; ``{}`` when
    none. The entries are fresh dicts."""
    deck = story.get("deck") if isinstance(story, dict) else None
    found = deck.get("layout") if isinstance(deck, dict) else None
    if not isinstance(found, dict):
        return {}
    out: Dict[str, Dict[str, str]] = {}
    for k, v in found.items():
        if not isinstance(k, str) or not isinstance(v, dict):
            continue
        entry = {p: v[p] for p in LAYOUT_PROPERTIES if p in v and _layout_value_ok(p, v[p])}
        if entry:
            out[k] = entry
    return out


def _with_layout_block(deck_html: str, found: Dict[str, Dict[str, str]]) -> str:
    """The built deck with its layout as a JSON block in ``<head>``, escaped as the lines block is."""
    if not found:
        return deck_html
    return _with_json_block(deck_html, LAYOUT_BLOCK_ID, found)


def with_layout(story: dict, layout_id: Any, styles: Optional[dict]) -> dict:
    """A copy of *story* with one box's layout set in ``deck.layout``: a dict replaces the whole entry, ``None``
    deletes it (and the last delete removes the map), so the box shows where html-it put it.

    Raises ValueError, in this order, for an id of the wrong shape, ``styles`` neither ``None`` nor a dict, an empty
    dict, a property other than ``translate``, ``width`` and ``height``, a value that is not a valid whole-px string in
    range, and only then (building the deck) a topic the deck lacks."""
    match = _TEXT_ID.fullmatch(layout_id) if isinstance(layout_id, str) else None
    if match is None:
        raise ValueError("That is not a box of this deck.")
    if styles is not None and not isinstance(styles, dict):
        raise ValueError("A box's layout is a set of properties, or none.")
    if styles is not None:
        if not styles:
            raise ValueError("A box's layout names at least one of translate, width and height.")
        if any(k not in LAYOUT_PROPERTIES for k in styles):
            raise ValueError("A box's layout holds only translate, width and height.")
        for prop, value in styles.items():
            if not _layout_value_ok(prop, value):
                raise ValueError(
                    "A box moves by whole px within the 1360 by 765 canvas, and its width is 8 to 1360 px and its "
                    "height 8 to 765 px.")
    if match.group(1) not in {t.id for t in topics(story)}:
        raise ValueError("That is not a box of this deck.")
    out = copy.deepcopy(story)
    found = layouts(out)
    if styles is None:
        if layout_id not in found:
            return out
        found.pop(layout_id)
    else:
        found[layout_id] = {p: styles[p] for p in LAYOUT_PROPERTIES if p in styles}
    deck = out.setdefault("deck", {})
    if found:
        deck["layout"] = found
    else:
        deck.pop("layout", None)
    return out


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
    Builder wrote) is used as is. It must look like a story: title and story."""
    found = _parse_json(message)
    if isinstance(found, dict) and "title" in found and isinstance(found.get("story"), dict):
        return found
    return None


# ---------------------------------------------------------------------------
# Docs links on every product
# ---------------------------------------------------------------------------
# html-it's builder links a product's name on the platform topic only when the
# product carries ``docs``. These are the only pages a written or revised story
# may link: each was fetched live on 2026-12-07 and loads a page about that
# product on the AWS docs. Add a page only after the same check.
#
# Each entry: the canonical name, its page, and the other names it goes by.
_PRODUCT_DOC_ENTRIES: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("Unity Catalog", "https://docs.databricks.com/aws/en/data-governance/unity-catalog/", ("UC",)),
    ("Row filters and column masks",
     "https://docs.databricks.com/aws/en/data-governance/unity-catalog/filters-and-masks/",
     ("Row filters", "Column masks", "Row filters and masks")),
    ("Audit logs", "https://docs.databricks.com/aws/en/admin/account-settings/audit-logs",
     ("Audit log", "Audit logging")),
    ("System tables", "https://docs.databricks.com/aws/en/admin/system-tables/", ()),
    ("Compute policies", "https://docs.databricks.com/aws/en/admin/clusters/policies",
     ("Cluster policies",)),
    ("Private Link", "https://docs.databricks.com/aws/en/security/network/classic/privatelink",
     ("PrivateLink", "AWS PrivateLink")),
    ("Customer-managed keys", "https://docs.databricks.com/aws/en/security/keys/customer-managed-keys",
     ("Customer managed keys", "CMK")),
    ("Genie", "https://docs.databricks.com/aws/en/genie/", ()),
    ("Genie Agents", "https://docs.databricks.com/aws/en/genie-agents/",
     ("Genie Agent", "Genie space", "Genie spaces")),
    ("Genie One", "https://docs.databricks.com/aws/en/genie-one/", ()),
    ("Genie Code", "https://docs.databricks.com/aws/en/genie-code/", ()),
    ("AI/BI dashboards", "https://docs.databricks.com/aws/en/dashboards/",
     ("AI/BI dashboard", "Dashboards", "Dashboard")),
    ("Genie Ontology", "https://docs.databricks.com/aws/en/genie/genie-ontology", ()),
    ("Agent Bricks", "https://docs.databricks.com/aws/en/agents", ()),
    ("Knowledge Assistant",
     "https://docs.databricks.com/aws/en/agents/agent-bricks/knowledge-assistant", ()),
    ("Databricks Apps", "https://docs.databricks.com/aws/en/dev-tools/databricks-apps/",
     ("Databricks App",)),
    ("Lakebase", "https://docs.databricks.com/aws/en/oltp/projects", ("Lakebase Postgres",)),
    ("Lakeflow pipelines", "https://docs.databricks.com/aws/en/ldp/",
     ("Lakeflow pipeline", "Lakeflow Declarative Pipelines", "Lakeflow Spark Declarative Pipelines",
      "Spark Declarative Pipelines", "Delta Live Tables", "DLT")),
    ("Lakeflow Jobs", "https://docs.databricks.com/aws/en/jobs/",
     ("Lakeflow Job", "Databricks Jobs")),
    ("Lakeflow Connect", "https://docs.databricks.com/aws/en/ingestion/lakeflow-connect/", ()),
    ("Lakeflow", "https://docs.databricks.com/aws/en/data-engineering/", ()),
    ("Zerobus Ingest", "https://docs.databricks.com/aws/en/ingestion/zerobus-overview",
     ("Zerobus",)),
    ("Delta Lake", "https://docs.databricks.com/aws/en/delta/", ("Delta tables", "Delta")),
    ("Apache Iceberg", "https://docs.databricks.com/aws/en/iceberg/",
     ("Iceberg", "Iceberg tables")),
    ("Databricks SQL", "https://docs.databricks.com/aws/en/sql/",
     ("DBSQL", "SQL warehouse", "SQL warehouses")),
    ("Model Serving", "https://docs.databricks.com/aws/en/machine-learning/model-serving/",
     ("Mosaic AI Model Serving",)),
    # The page reads "Databricks AI Search (formerly Databricks Vector Search)".
    ("Vector Search", "https://docs.databricks.com/aws/en/ai-search/ai-search",
     ("AI Search", "Databricks AI Search", "Mosaic AI Vector Search")),
    ("MLflow", "https://docs.databricks.com/aws/en/mlflow/", ("Managed MLflow",)),
    ("OpenSharing", "https://docs.databricks.com/aws/en/opensharing", ("Delta Sharing",)),
    ("Metric views", "https://docs.databricks.com/aws/en/uc-semantics/metric-views",
     ("Metric view", "Unity Catalog metric views")),
    ("Serverless compute", "https://docs.databricks.com/aws/en/compute/serverless/",
     ("Serverless",)),
    ("Unity Gateway", "https://docs.databricks.com/aws/en/ai-gateway/",
     ("Unity AI Gateway", "AI Gateway")),
)

#: Canonical product name -> its docs page (checked 2026-12-07).
PRODUCT_DOCS: Dict[str, str] = {name: url for name, url, _ in _PRODUCT_DOC_ENTRIES}

#: One page per layer in ``positioning_data.json``, for a product the table does
#: not name (checked 2026-12-07).
LAYER_DOC_PAGES: Dict[str, str] = {
    "Open infrastructure": "https://docs.databricks.com/aws/en/lakehouse/",
    "Agentic data": "https://docs.databricks.com/aws/en/data-engineering/",
    "Unified governance": "https://docs.databricks.com/aws/en/data-governance/",
    "Enterprise context": "https://docs.databricks.com/aws/en/genie/genie-ontology",
    "Agentic work": "https://docs.databricks.com/aws/en/genie/",
    "Agentic development": "https://docs.databricks.com/aws/en/agents",
    "Agentic apps": "https://docs.databricks.com/aws/en/dev-tools/databricks-apps/",
}

_DOCS_URLS = frozenset(PRODUCT_DOCS.values()) | frozenset(LAYER_DOC_PAGES.values())


def _doc_key(name: str) -> str:
    return " ".join(name.split()).casefold()


_DOCS_BY_NAME: Dict[str, str] = {
    _doc_key(n): url for name, url, aliases in _PRODUCT_DOC_ENTRIES for n in (name, *aliases)
}


def product_docs_url(name: Any, layer: Any) -> Optional[str]:
    """The docs page for a product: by name or alias (any case), else its layer's page."""
    if isinstance(name, str) and _doc_key(name) in _DOCS_BY_NAME:
        return _DOCS_BY_NAME[_doc_key(name)]
    if isinstance(layer, str):
        return LAYER_DOC_PAGES.get(layer)
    return None


def with_product_docs(story: Any) -> Any:
    """A copy of *story* with a listed ``docs`` page on every product it can place.

    A product keeps ``docs`` only when it is exactly a page in the table; any
    other value is replaced from the table, by name and then by layer, and
    dropped when neither is known. Anything that is not a story with a list of
    products is returned unchanged. It never raises, so ``docs`` never fails a
    turn. A pasted story does not come through here: it is saved as is."""
    if not isinstance(story, dict) or not isinstance(story.get("products"), list):
        return story
    out = copy.deepcopy(story)
    for product in out["products"]:
        if not isinstance(product, dict) or product.get("docs") in _DOCS_URLS:
            continue
        url = product_docs_url(product.get("name"), product.get("layer"))
        if url:
            product["docs"] = url
        else:
            product.pop("docs", None)
    return out


def _docs_list() -> str:
    return "\n".join(
        [f"- {name}: {url}" for name, url in PRODUCT_DOCS.items()]
        + ["Layer pages, for a product not named above:"]
        + [f"- {layer}: {url}" for layer, url in LAYER_DOC_PAGES.items()]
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
- Every product carries "docs": the PRODUCT DOCS page for that product, or
  its layer's page when the product is not listed. Choose only from PRODUCT
  DOCS below. Never write any other docs address.
- Write the optional "deck" block: a "title_lead" and "title_accent" for each
  topic, as a conclusion about this story, short spoken lines, and a
  "glossary" for every domain acronym the story uses.
- Short plain sentences, no dashes, no hype words. Never name a person's pay.
- Write "deck.whole_say" for every topic that has builds: two to four short
  spoken beats for the slide shown whole, ending on the topic's settled
  question. Key each entry by the topic's id.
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
        "PRODUCT DOCS (the only docs pages a product may link):\n" + _docs_list(),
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
