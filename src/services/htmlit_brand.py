"""A Tellr design system gives an html-it deck its look.

A deck's story can name one design system (``deck.look``). At serve time this module reads that design system's
colour tokens, body font and logo, and writes one ``<style id="tellr-brand">`` block into the built deck, plus the
logo in place of html-it's own lockup. The build cache never holds the branded copy (see
``htmlit_deck.branded``), so a design-system edit shows on the next serve.

What does not map (html-it keeps its own look for each of these):

* the design system's slide templates and layouts (``design_system_template``);
* type-scale, spacing and shadow tokens;
* the brand's written rules (README, SKILL and compiled prompt text), which the story writer does not see;
* a second, dark palette: dark keeps html-it's own, with the brand accent;
* token names that match no row of the colour table;
* chart colours past ``--chart-1``;
* tint fills;
* icons, illustrations and backgrounds;
* fonts without files, or over the font budget;
* the runbook, which keeps html-it's look;
* a logo on the navy title topics may lack contrast: html-it's own lockup has a white-word variant there, a
  customer logo does not.

Also known and accepted:

* the kit sets the ``font:`` shorthand with "DM Sans" on some elements, so those keep DM Sans;
* a brand that turns a card's fill and border invisible makes that card no longer a box the person can move.
"""
from __future__ import annotations

import base64
import html as _html
import posixpath
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

FONT_BUDGET_BYTES = 2_000_000
LOGO_MAX_BYTES = 512 * 1024
_CACHE_SIZE = 32

_COLOUR = re.compile(r"#[0-9A-Fa-f]{3,8}")
_COLOUR_FN = re.compile(r"(rgb|rgba|hsl|hsla)\(\s*[0-9.,%\s/]+\)")
_FAMILY = re.compile(r"[A-Za-z0-9 _-]{1,64}")
_WEIGHT = re.compile(r"[1-9]00")
_HUMP = re.compile(r"(?<=[a-z])(?=[A-Z])")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")

_LOGO_MIMES = ("image/svg+xml", "image/png", "image/jpeg", "image/webp")
_LOCKUP = '<svg class="lockup" role="img" aria-label="Databricks"><use href="#db-lockup"/></svg>'

# (words that must include one of, words that must also include one of or None, kit variables)
_ROWS: Tuple[Tuple[Tuple[str, ...], Optional[Tuple[str, ...]], Tuple[str, ...]], ...] = (
    (("accent", "primary", "brand"), ("ink", "dark"), ("--accent-ink", "--accent-fill")),
    (("border", "line", "divider", "stroke", "outline"), None, ("--line", "--line-strong")),
    (("muted", "subtle", "secondary", "tertiary"), None, ("--muted", "--ink-2")),
    (("background", "bg", "canvas", "page"), None, ("--bg",)),
    (("surface", "paper", "card", "panel"), None, ("--paper",)),
    (("ink", "text", "foreground", "fg", "heading"), None, ("--ink", "--navy", "--logo-word")),
    (("primary", "brand", "accent"), None, ("--accent", "--red", "--chart-1", "--logo-mark")),
)
_R1, _R7 = 0, 6

_FONT_FORMATS = {"woff2": "woff2", "woff": "woff", "ttf": "truetype", "otf": "opentype"}
_FONT_MIMES = {
    "font/woff2": "woff2",
    "font/woff": "woff",
    "application/font-woff": "woff",
    "font/ttf": "ttf",
    "application/x-font-ttf": "ttf",
    "font/otf": "otf",
    "application/x-font-otf": "otf",
    "application/vnd.ms-opentype": "otf",
}
_CANON_MIME = {"woff2": "font/woff2", "woff": "font/woff", "ttf": "font/ttf", "otf": "font/otf"}
_STYLES = ("normal", "italic", "oblique")


@dataclass(frozen=True)
class Brand:
    """What a deck takes from one design system. Every value is already checked; nothing else reaches the deck."""

    design_system_id: int
    name: str
    light: Dict[str, str]
    accent_dark: Optional[str]
    font_family: Optional[str]
    font_faces: Tuple[str, ...]
    logo_data_url: Optional[str]


def _words(name: Any) -> List[str]:
    """The words of a token or font-token name: split at lower-to-upper humps, lowercased, split on non-alphanumerics."""
    text = _HUMP.sub(" ", str(name))
    return [w for w in _NON_ALNUM.split(text.lower()) if w]


def _plain_colour(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    v = value.strip()
    if _COLOUR.fullmatch(v) or _COLOUR_FN.fullmatch(v):
        return v
    return None


def _row_of(words: List[str]) -> Optional[int]:
    have = set(words)
    for i, (first, second, _vars) in enumerate(_ROWS):
        if have.intersection(first) and (second is None or have.intersection(second)):
            return i
    return None


def _map_colours(tokens: List[Tuple[str, Any]]) -> Tuple[Dict[str, str], Optional[str]]:
    taken: Dict[int, str] = {}
    for name, value in tokens:
        colour = _plain_colour(value)
        if colour is None:
            continue
        row = _row_of(_words(name))
        if row is None or row in taken:
            continue
        taken[row] = colour
    accent = taken.get(_R7)
    if _R1 not in taken and _R7 in taken:
        taken[_R1] = taken[_R7]
    light: Dict[str, str] = {}
    for row, colour in taken.items():
        for var in _ROWS[row][2]:
            light[var] = colour
    return light, accent


def _format_of(asset) -> Optional[str]:
    fmt = _FONT_MIMES.get((asset.mime or "").strip().lower())
    if fmt:
        return fmt
    ext = posixpath.splitext(asset.filename or "")[1].lstrip(".").lower()
    return ext if ext in _FONT_FORMATS else None


def _family_entries(font_mapping: Any) -> List[dict]:
    families = font_mapping.get("families") if isinstance(font_mapping, dict) else None
    if not isinstance(families, list):
        return []
    return [
        f for f in families
        if isinstance(f, dict) and isinstance(f.get("family"), str) and _FAMILY.fullmatch(f["family"])
    ]


def _choose_family(families: List[dict]) -> Optional[dict]:
    def token_words(f: dict) -> set:
        tokens = f.get("tokens")
        out: set = set()
        for t in tokens if isinstance(tokens, list) else []:
            out.update(_words(t))
        return out

    for wanted in (("body", "sans", "base", "text", "primary"), ("heading", "display", "title")):
        for f in families:
            if token_words(f).intersection(wanted):
                return f
    for f in families:
        low = f["family"].lower()
        if "mono" not in low and "code" not in low:
            return f
    return None


def _font_faces(family: dict, fonts: Dict[str, Any]) -> Tuple[str, ...]:
    faces: List[str] = []
    spent = 0
    variants = family.get("variants")
    for variant in variants if isinstance(variants, list) else []:
        if not isinstance(variant, dict):
            continue
        files = variant.get("files")
        sources: List[str] = []
        size = 0
        for path in files if isinstance(files, list) else []:
            if not isinstance(path, str):
                continue
            asset = fonts.get(posixpath.basename(path))
            fmt = _format_of(asset) if asset is not None else None
            if asset is None or fmt is None:
                continue
            b64 = base64.b64encode(asset.data).decode("ascii")
            sources.append(f'url("data:{_CANON_MIME[fmt]};base64,{b64}") format("{_FONT_FORMATS[fmt]}")')
            size += len(asset.data)
        if not sources:
            continue
        if spent + size > FONT_BUDGET_BYTES:
            break
        spent += size
        weight = str(variant.get("weight"))
        weight = weight if _WEIGHT.fullmatch(weight) else "400"
        style = variant.get("style")
        style = style if style in _STYLES else "normal"
        faces.append(
            f'@font-face{{font-family:"{family["family"]}";src:{",".join(sources)};'
            f"font-weight:{weight};font-style:{style}}}"
        )
    return tuple(faces)


def _logo_data_url(assets: List[Any]) -> Optional[str]:
    for kind in ("logo", "lockup"):
        for a in assets:
            if a.kind == kind and a.mime in _LOGO_MIMES and len(a.data) <= LOGO_MAX_BYTES:
                return f"data:{a.mime};base64,{base64.b64encode(a.data).decode('ascii')}"
    return None


def _build(db, row) -> Brand:
    from src.database.models.design_system import DesignSystemAsset, DesignSystemToken

    ds_id = row.id
    tokens = (
        db.query(DesignSystemToken.name, DesignSystemToken.value)
        .filter(DesignSystemToken.design_system_id == ds_id)
        .order_by(DesignSystemToken.id)
        .all()
    )
    light, accent = _map_colours([(t[0], t[1]) for t in tokens])
    assets = (
        db.query(DesignSystemAsset)
        .filter(DesignSystemAsset.design_system_id == ds_id, DesignSystemAsset.kind.in_(("font", "logo", "lockup")))
        .order_by(DesignSystemAsset.id)
        .all()
    )
    family = _choose_family(_family_entries(row.font_mapping_json))
    faces: Tuple[str, ...] = ()
    if family is not None:
        fonts = {a.filename: a for a in assets if a.kind == "font"}
        faces = _font_faces(family, fonts)
    return Brand(
        design_system_id=ds_id,
        name=row.name,
        light=light,
        accent_dark=accent,
        font_family=family["family"] if family else None,
        font_faces=faces,
        logo_data_url=_logo_data_url(assets),
    )


_cache: "OrderedDict[tuple, Brand]" = OrderedDict()
_cache_lock = threading.Lock()


def clear_brand_cache() -> None:
    with _cache_lock:
        _cache.clear()


def brand_from_design_system(db, design_system_id: int) -> Optional[Brand]:
    """The look of a design system, or None when it is missing, inactive or the built-in html-it row.

    One small query per call reads ``(id, version, updated_at)``; the tokens and assets are read only when that key
    is not in the in-process cache (32 entries, least recently used out first)."""
    from src.database.models.design_system import DesignSystem
    from src.services import htmlit_deck

    row = (
        db.query(
            DesignSystem.id, DesignSystem.version, DesignSystem.updated_at, DesignSystem.is_active,
            DesignSystem.created_by, DesignSystem.name,
        )
        .filter(DesignSystem.id == design_system_id)
        .first()
    )
    if row is None or not row.is_active or row.created_by == htmlit_deck.CREATED_BY:
        return None
    key = (row.id, row.version, row.updated_at)
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None:
            _cache.move_to_end(key)
            return hit
    full = (
        db.query(DesignSystem.id, DesignSystem.name, DesignSystem.font_mapping_json)
        .filter(DesignSystem.id == design_system_id)
        .first()
    )
    brand = _build(db, full if full is not None else row)
    with _cache_lock:
        _cache[key] = brand
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return brand


def _style_block(brand: Brand) -> str:
    parts: List[str] = list(brand.font_faces)
    if brand.light:
        decls = ";".join(f"{k}:{v}" for k, v in brand.light.items())
        parts.append(f'html:not([data-theme="dark"]){{{decls}}}')
    if brand.accent_dark:
        parts.append(f'html[data-theme="dark"]{{--accent:{brand.accent_dark};--red:{brand.accent_dark}}}')
    if brand.font_family:
        parts.append(f'html,body{{font-family:"{brand.font_family}", "DM Sans", system-ui, sans-serif}}')
    return '<style id="tellr-brand">' + "\n".join(parts) + "</style>"


def apply_brand(deck_html: str, brand: Optional[Brand]) -> str:
    """*deck_html* with the brand's style block before the first ``</head>`` and its logo for html-it's lockup
    (a preset deck) or for the general deck's hidden logo slot (title and end topics; no logo leaves it hidden).

    None returns the input unchanged, and so does a document with no ``</head>``."""
    if brand is None:
        return deck_html
    at = deck_html.find("</head>")
    if at < 0:
        return deck_html
    out = deck_html[:at] + _style_block(brand) + deck_html[at:]
    if brand.logo_data_url:
        img = f'<img class="lockup" alt="{_html.escape(brand.name, quote=True)}" src="{brand.logo_data_url}">'
        out = out.replace(_LOCKUP, img)
        from src.services import htmlit_deck

        # A general deck's title and end topics carry the kit's hidden slot; the logo takes its place.
        out = out.replace(htmlit_deck.kit()["deck"].GENERAL_LOGO_SLOT, img)
    return out
