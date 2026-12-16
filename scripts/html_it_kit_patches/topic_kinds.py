"""Tellr's local patch to the vendored html-it deck builder: a general story builds one topic per entry, by its kind.

Why: html-it's ``build_demo_deck.py`` builds the fixed ten-topic demo or POV deck (the preset) and needs a vertical,
products, an audience and the positioning pack. Tellr also builds a general deck: ``{"mode": "general", "title",
"topics": [...], "deck": {...}}``, any number of topics, each one slide kind (``title``, ``section``, ``points``,
``compare``, ``figures``, ``close``, ``end``), with neutral copy and no Databricks content.

This patch appends one block before the file's ``if __name__ == "__main__":`` lines. The block defines
``is_general(story)``, ``PRESET_IDS``, ``general_topic_ids(topics)`` (a topic keeps its own valid, unique, non-preset
id, else it gets ``<kind>-<n>``), ``GENERAL_GLOSSARY`` (html-it's ``GLOSSARY`` without its Databricks and health
entries), ``GENERAL_LOGO_SLOT`` (the empty span Tellr's look swaps for its logo), ``GENERAL_CSS`` (one
``<style id="htmlit-general">`` block, every colour from the kit's own variables), ``general_headline(topic)`` and
``class GeneralDeck`` (one method per kind). It then rebinds ``build``: every preset story goes to the earlier
``build`` unchanged (``_preset_build``), so every preset deck stays byte for byte the same; a general story is built
by ``_general_build``, which runs the same passes html-it's ``build`` runs (``clean_story``, the tab title, the notes
asides, acronyms, the spoken lines, the whole-slide scripts and the rail) through their module names at call time.

The content kinds follow html-it's template topics: ``points`` is one card of items (a ``goto`` item is a path card
that jumps to its topic, a ``detail`` item a button that opens its panel), ``compare`` two cards with the change
between them (hidden, with no build, when unset), ``figures`` one card per figure and ``close`` one card per point.
Each item is one build, every detail trigger is a ``<button type="button">``, and each content topic ends with its
new-tab links. Every content topic also gets a whole-slide script (``data-whole-say``): the story's
``deck.whole_say`` entry, else its default settled say (the headline, then each item). The general ``build`` then
applies ``deck.builds`` (Medium, On, Off) as the ``builds_level`` patch's wrapper does, with
``general_builds_choice``: title, section and end topics never build, and the Medium fallback is the first two built
topics that are not an agenda (``general_kinds_and_agenda`` reads the kinds and the agenda ids from the On deck; Tellr's
``with_builds`` calls it too); it names the level on ``<body>``. html-it's command line (``main()``) still calls
``story_warnings``, which reads preset fields, so it builds preset stories only; Tellr never calls ``main()``.

Delete this patch, and its entry in scripts/sync_html_it_kit.sh, once a synced html-it release builds a general story
itself.

Usage: python3 -I topic_kinds.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import re
import sys

TARGET = "build_demo_deck.py"
MARKER = "# tellr:topic_kinds"

OLD = '\n\nif __name__ == "__main__":\n    main()\n'

_BLOCK = MARKER + r'''
# Tellr's local patch (scripts/html_it_kit_patches/topic_kinds.py): a general story ("mode": "general", or a topics
# list and no preset story) builds one topic per entry, by its kind. Every preset story goes to the build above.
PRESET_IDS = ("title", "big-picture", "intro", "story", "live-demo", "one-decision", "platform", "phases", "close",
              "end")
GENERAL_KINDS = ("title", "section", "points", "compare", "figures", "close", "end")
GENERAL_GLOSSARY = {a: v for a, v in GLOSSARY.items() if a not in ("UC", "AI/BI", "SA", "POV", "RN")}
GENERAL_LOGO_SLOT = '<span class="tellr-logo-slot" hidden></span>'
# The neutral end copy (Tellr's htmlit_general.NEUTRAL_END, restated: the kit never imports Tellr).
GENERAL_END = {"title": "Thank you", "subtitle": "Questions and next steps"}
GENERAL_TITLE_SAY = "Welcome, everyone. Thank you for the time today."
GENERAL_END_SAY = "Thank you, everyone."
GENERAL_END_CAPTION = "Thank you."
GENERAL_BRAND_SHAPES = ('      <div class="brand-shapes" aria-hidden="true"><i class="tri"></i><i class="cir"></i>'
                        '<i class="sq"></i></div>')
_GENERAL_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_GENERAL_KIND_ID = re.compile(r"[a-z][a-z0-9-]{0,29}")

# The general kinds' styles. Every colour is a kit variable, a color-mix() of them, transparent or currentColor, so a
# look's colours reach the brand topics too. The shell's brand-topic rules hard-code their colours; each is restated
# here for general sections, more specific and later. --on-ground is the light text on the Navy ground in both themes.
GENERAL_CSS = """
html:not([data-theme="dark"]) section[data-topic-kind]{--on-ground:var(--paper)}
html[data-theme="dark"] section[data-topic-kind]{--on-ground:var(--ink)}
section[data-topic-kind].slide.title-topic,section[data-topic-kind].slide.section-topic,section[data-topic-kind].slide.end-topic{color:var(--on-ground); --logo-mark:var(--accent); --logo-word:var(--on-ground)}
section[data-topic-kind].title-topic h1,section[data-topic-kind].section-topic h1{color:var(--on-ground)}
section[data-topic-kind].title-topic .eyebrow,section[data-topic-kind].section-topic .eyebrow{color:color-mix(in oklab, var(--accent) 45%, var(--on-ground))}
section[data-topic-kind].title-topic .byline{color:color-mix(in oklab, var(--on-ground) 78%, var(--navy))}
section[data-topic-kind].title-topic .byline b{color:var(--on-ground)}
section[data-topic-kind].title-topic .brand-shapes i{background:var(--accent)}
section[data-topic-kind].section-topic .brand-shapes i{background:color-mix(in oklab, var(--on-ground) 8%, transparent)}
section[data-topic-kind].title-topic .pnum,section[data-topic-kind].section-topic .pnum{color:color-mix(in oklab, var(--on-ground) 60%, var(--navy))}
section[data-topic-kind].end-topic .hd{margin:auto; padding-right:0; text-align:center}
section[data-topic-kind].end-topic h1{font-size:72px}
section[data-topic-kind].end-topic .sub{margin:16px 0 0; font-size:24px; line-height:1.4; color:color-mix(in oklab, var(--on-ground) 78%, var(--navy))}
section[data-topic-kind] .eyebrow:empty,section[data-topic-kind] .byline:has(> b:empty),section[data-topic-kind].end-topic .sub:empty{display:none}
section[data-topic-kind] .icard.points{flex:0 1 auto; width:min(100%, 880px); height:auto; padding:22px 28px}
section[data-topic-kind] .icard.points .iq .qt{font-size:22px}
section[data-topic-kind] .icard.points .iq .qs{font-size:16px}
section[data-topic-kind] button.iq{display:block; width:100%; margin:0; padding:9px 0; font:inherit; color:currentColor; background:transparent; border:0; border-top:1px solid var(--line); border-radius:0; text-align:left; cursor:pointer}
section[data-topic-kind] .icard.points > .iq:first-child{border-top:0; padding-top:0}
section[data-topic-kind] .icard.points > .iq:not(:first-child){border-top:1px solid var(--line); padding-top:9px}
section[data-topic-kind] .icard.points > .iact:first-child{margin-top:0}
section[data-topic-kind] .icard.points > .iact:not(:first-child){margin-top:8px}
section[data-topic-kind] .icard.points:has(> :nth-child(4)){width:min(100%, 1120px); padding:10px 24px}
section[data-topic-kind] .icard.points:has(> :nth-child(4)) .iq .qt{font-size:18px; line-height:1.15}
section[data-topic-kind] .icard.points:has(> :nth-child(4)) .iq .qs{font-size:14px; line-height:1.2; margin-top:0}
section[data-topic-kind] .icard.points:has(> :nth-child(4)) > button.iq,section[data-topic-kind] .icard.points:has(> :nth-child(4)) > .iq:not(:first-child){padding-top:4px; padding-bottom:4px}
section[data-topic-kind] .icard.points:has(> :nth-child(4)) > .iact:not(:first-child){margin-top:4px}
section[data-topic-kind] .icard.points:has(> :nth-child(4)) > .iact{padding:4px 12px; gap:8px}
section[data-topic-kind] .icard.points:has(> :nth-child(4)) > .iact .it{line-height:1.15}
section[data-topic-kind] .icard.points:has(> :nth-child(4)) > .iact .is{line-height:1.2; margin-top:0}
section[data-topic-kind] .compare.two{grid-template-columns:1fr 1fr}
section[data-topic-kind] .stage:has(.icard.points > :nth-child(4)),section[data-topic-kind] .stage:has(.compare-card p:nth-of-type(2)){padding:2px 0 0}
section[data-topic-kind] .compare:has(.compare-card p:nth-of-type(2)) .compare-card{min-height:0; padding:20px 22px}
section[data-topic-kind] .compare:has(.compare-card p:nth-of-type(2)) .compare-card h2{font-size:28px; margin:10px 0 6px}
section[data-topic-kind] .compare:has(.compare-card p:nth-of-type(2)) .compare-card p{line-height:1.3}
section[data-topic-kind] .compare:has(.compare-card p:nth-of-type(2)) .compare-card .detail-open{margin-top:10px}
section[data-topic-kind] .compare:has(.compare-card p:nth-of-type(3)) .compare-card{padding:14px 18px}
section[data-topic-kind] .compare:has(.compare-card p:nth-of-type(3)) .compare-card h2{font-size:24px; margin:6px 0 4px}
section[data-topic-kind] .compare:has(.compare-card p:nth-of-type(3)) .compare-card p{font-size:15px; line-height:1.25}
section[data-topic-kind] .compare:has(.compare-card p:nth-of-type(3)) .compare-card p + p{margin-top:4px}
section[data-topic-kind] .compare:has(.compare-card p:nth-of-type(3)) .compare-card .detail-open{margin-top:8px}
section[data-topic-kind] .compare-card .detail-open{display:inline-block; margin-top:14px; padding:6px 12px; font:inherit; font-size:12px; font-weight:600; letter-spacing:.1em; text-transform:uppercase; color:var(--accent-ink); background:transparent; border:1px solid var(--line-strong); border-radius:999px; cursor:pointer}
section[data-topic-kind="figures"] .hero{gap:32px}
section[data-topic-kind="figures"] .hero>.node+.node::before{content:none}
section[data-topic-kind] .links{flex:none; display:flex; flex-wrap:wrap; justify-content:center; gap:6px 20px; padding-top:6px; font-size:14px}
section[data-topic-kind] .links a{color:var(--accent-ink); text-decoration:none; border-bottom:1px dotted currentColor}
section[data-topic-kind] .links a:hover{color:var(--accent)}
section[data-topic-kind] .qs:empty,section[data-topic-kind] .is:empty,section[data-topic-kind] .node .s:empty,section[data-topic-kind] .compare-card h2:empty,section[data-topic-kind] .links:empty,section[data-topic-kind] .compare.two .change-card{display:none}
section[data-topic-kind] :is(.eyebrow,.node .k,.compare-card .label,.iact .in,.iact .ig){font-family:inherit}
section[data-topic-kind] .iact .in{color:var(--on-ground)}
html.htmlit-capture section[data-topic-kind] .detail-open{display:none!important}
@media print{section[data-topic-kind] .detail-open{display:none!important}}
"""


def is_general(story):
    """True for a general story: "mode" is "general", or "topics" is a list and there is no preset "story" object."""
    if not isinstance(story, dict):
        return False
    return story.get("mode") == "general" or (isinstance(story.get("topics"), list) and "story" not in story)


def general_topic_ids(topics):
    """Each topic's id, in order. A topic keeps its own id when it is a string of the general form, not a preset id
    and not kept by an earlier topic; any other topic gets <kind>-<n>, the smallest n >= 1 that no topic keeps and no
    earlier topic got. Deterministic; never changes *topics*."""
    own = []
    kept = set()
    for t in topics:
        tid = t.get("id") if isinstance(t, dict) else None
        if isinstance(tid, str) and _GENERAL_ID.fullmatch(tid) and tid not in PRESET_IDS and tid not in kept:
            kept.add(tid)
            own.append(tid)
        else:
            own.append(None)
    used = set(kept)
    out = []
    for t, tid in zip(topics, own):
        if tid is None:
            kind = t.get("kind") if isinstance(t, dict) else None
            kind = kind if isinstance(kind, str) and _GENERAL_KIND_ID.fullmatch(kind) else "topic"
            n = 1
            while f"{kind}-{n}" in used:
                n += 1
            tid = f"{kind}-{n}"
            used.add(tid)
        out.append(tid)
    return out


def _general_text(t, key):
    v = t.get(key) if isinstance(t, dict) else None
    return v.strip() if isinstance(v, str) else ""


def general_headline(t):
    """A topic's h1 markup: its accent (a suffix of its title) in span.g, else split_title's last words."""
    title = _general_text(t, "title")
    accent = _general_text(t, "accent")
    if accent and title.endswith(accent):
        return headline(title[:-len(accent)].strip(), accent)
    return headline(*split_title(title))


def _general_hd(eyebrow, h1):
    return (f'      <header class="hd">\n        <div class="eyebrow">{e(eyebrow)}</div>\n'
            f'        <h1>{h1}</h1>\n      </header>')


def _general_list(d, key):
    v = d.get(key) if isinstance(d, dict) else None
    return v if isinstance(v, list) else []


def _general_sentence(text):
    """*text* as a sentence: a full stop added when it ends with no . ! or ?."""
    t = (text or "").strip()
    return t if not t or t[-1] in ".!?" else t + "."


def _general_point(p):
    """A points item as (text, sub, goto, detail); a string is its own text."""
    if isinstance(p, dict):
        return tuple(_general_text(p, k) for k in ("text", "sub", "goto", "detail"))
    return (p.strip() if isinstance(p, str) else "", "", "", "")


def _general_links(t):
    """div.links: one new-tab link per entry of the topic's links, empty (nothing between its tags) with none."""
    out = []
    for link in _general_list(t, "links"):
        url = _general_text(link, "url")
        if url:
            label = _general_text(link, "label") or url
            out.append(f'<a href="{e(url)}" target="_blank" rel="noopener">{e(label)} ↗</a>')
    return '      <div class="links">' + "".join(out) + "</div>"


def _general_stage(body, panels):
    """div.stage: the hero or compare, then one detail panel per detail, in item order."""
    return ('      <div class="stage">\n' + body + "".join("\n        " + p for p in panels)
            + "\n      </div>")


class GeneralDeck:
    """The sections of a general story, one per topic, by kind (one method per kind)."""

    def __init__(self, story):
        self.s = story
        self.d = story.get("deck") if isinstance(story.get("deck"), dict) else {}
        topics = story.get("topics")
        self.items = topics if isinstance(topics, list) else []
        self.ids = general_topic_ids(self.items)
        # Each content topic's default whole-slide script, filled as topics() renders them (R-whole).
        self.whole = {}
        # A section's eyebrow: its own, else "Part N", N counted over the sections before the end topic.
        self.eyebrows = {}
        n, seen_end = 0, False
        for i, t in enumerate(self.items):
            kind = t.get("kind") if isinstance(t, dict) else None
            if kind == "end":
                seen_end = True
            if kind != "section":
                continue
            if not seen_end:
                n += 1
            self.eyebrows[i] = _general_text(t, "eyebrow") or f"Part {n}"

    def topics(self):
        out = []
        for i, t in enumerate(self.items):
            kind = t.get("kind") if isinstance(t, dict) else None
            if kind not in GENERAL_KINDS:
                raise ValueError(f"topic {i + 1}: {kind!r} is not a general topic kind")
            render = getattr(self, kind, None)
            if render is None:
                raise ValueError(f"topic {i + 1}: the general topic kind {kind!r} has no renderer yet")
            out.append(render(t, self.ids[i], i))
        return out

    def _topic(self, t, tid, i, kind, label, caption, say, inner, cls):
        """topic() for a general section: its own say and cue win, the first section is the active one, and the
        opening tag names the kind right after its id."""
        first = i == 0
        section = topic(tid, label, caption, _general_text(t, "say") or say, inner,
                        cls=cls + (" active" if first else ""), settled_cue=_general_text(t, "cue") or None,
                        active=first)
        mark = f'data-slide-id="{tid}"'
        return section.replace(mark, mark + f' data-topic-kind="{kind}"', 1)

    def title(self, t, tid, i):
        text = _general_text(t, "title")
        subtitle = _general_text(t, "subtitle")
        inner = (_general_hd(_general_text(t, "eyebrow"), general_headline(t)) + "\n"
                 + f'      <div class="byline"><b>{e(subtitle)}</b></div>\n'
                 + f"      {GENERAL_LOGO_SLOT}\n{GENERAL_BRAND_SHAPES}\n{CAPTIONBAR}\n      "
                 + notes(tid, "Open the session", _general_text(t, "notes")))
        return self._topic(t, tid, i, "title", "Title", text, GENERAL_TITLE_SAY, inner, "slide title-topic")

    def section(self, t, tid, i):
        text = _general_text(t, "title")
        inner = (f'      <header class="hd">\n        <div class="eyebrow">{e(self.eyebrows.get(i, ""))}</div>\n'
                 f"        <h1>{e(text)}</h1>\n      </header>\n"
                 + f"{GENERAL_BRAND_SHAPES}\n{CAPTIONBAR}\n      "
                 + notes(tid, "Mark the turn", _general_text(t, "notes")))
        return self._topic(t, tid, i, "section", text, text, text, inner, "slide section-topic")

    def _content(self, t, tid, i, kind, stage, paragraphs):
        """A content section: the header, the stage, the links, the caption bar and the notes. Its default settled
        script is the headline as one sentence, then each item as its own paragraph (R-whole). The whole-slide
        script adds the topic's own say last."""
        text = _general_text(t, "title")
        inner = (_general_hd(_general_text(t, "eyebrow"), general_headline(t)) + "\n" + stage + "\n"
                 + _general_links(t) + f"\n{CAPTIONBAR}\n      " + notes(tid, "Talk track", _general_text(t, "notes")))
        say = "\n\n".join([_general_sentence(text)] + paragraphs)
        own = _general_text(t, "say").strip()
        # At Medium and Off the whole-slide script replaces the settled one, so the topic's own say rides along as
        # its last paragraph, unless it already is the default text (T12d, B3).
        self.whole[tid] = say if not own or own == say else say + "\n\n" + own
        return self._topic(t, tid, i, kind, text, text, say, inner, "slide")

    def points(self, t, tid, i):
        """One card of items: a plain item is div.iq, an item with a detail is button.iq (its panel follows the
        hero), and an item with goto is a path card, button.iact, that jumps to its topic and shows its number."""
        items, panels, paragraphs = [], [], []
        for n, p in enumerate(_general_list(t, "points"), 1):
            text, sub, goto, more = _general_point(p)
            if goto:
                at = self.ids.index(goto) + 1 if goto in self.ids else ""
                items.append(f'<button type="button" class="step iact" data-goto="{e(goto)}" '
                             f'{build_attrs(n - 1, f"point-{n}", text, text)}><span class="in">{at}</span>'
                             f'<span><span class="it">{e(text)}</span><span class="is">{e(sub)}</span></span>'
                             '<span class="ig">&#9656;</span></button>')
            else:
                panel = f"{tid}-{n}" if more else None
                tag = "button" if more else "div"
                opening = '<button type="button" class="step iq"' if more else '<div class="step iq"'
                items.append(f'{opening} {build_attrs(n - 1, f"point-{n}", text, text, inspect=panel)}'
                             + (' aria-expanded="false"' if more else "")
                             + f'><span class="qt">{e(text)}</span><span class="qs">{e(sub)}</span></{tag}>')
                if more:
                    panels.append(detail(panel, text + " detail", e(more)))
            paragraphs.append(_general_sentence(text) + (" " + _general_sentence(sub) if sub else ""))
        body = ('        <div class="hero">\n          <div class="icard points">\n'
                + "".join(f"            {x}\n" for x in items) + "          </div>\n        </div>")
        return self._content(t, tid, i, "points", _general_stage(body, panels), paragraphs)

    def _side(self, tid, side, s, b, bid, cls):
        """One compare card: its label, its title (empty when unset) and one p per point; a side with a detail
        ends with its Details button."""
        label, title, more = (_general_text(s, k) for k in ("label", "title", "detail"))
        pts = [p.strip() for p in _general_list(s, "points") if isinstance(p, str)]
        say = label + ": " + " ".join(_general_sentence(p) for p in pts) if pts else label
        parts = [f'<div class="label">{e(label)}</div>', f"<h2>{e(title)}</h2>"] + [f"<p>{e(p)}</p>" for p in pts]
        if more:
            parts.append(f'<button type="button" class="detail-open" data-inspect="{e(tid)}-{side}" '
                         'aria-expanded="false">Details</button>')
        card = (f'<article class="{cls}" {build_attrs(b, bid, say, say)}>\n            '
                + "\n            ".join(parts) + "\n          </article>")
        return card, say, (detail(f"{tid}-{side}", label + " detail", e(more)) if more else None)

    def compare(self, t, tid, i):
        """Two cards with the change between them. With no change the change card is still there, hidden and with
        no build, so the right card never moves; .compare is then .two."""
        left = t.get("left") if isinstance(t.get("left"), dict) else {}
        right = t.get("right") if isinstance(t.get("right"), dict) else {}
        change = _general_text(t, "change")
        left_card, left_say, left_panel = self._side(tid, "left", left, 0, "current", "step compare-card")
        right_card, right_say, right_panel = self._side(tid, "right", right, 2 if change else 1, "future",
                                                        "step compare-card future")
        if change:
            middle = (f'<article class="step change-card" {build_attrs(1, "change", change, change)}>\n'
                      f'            <span><span class="v">{vx(change)}</span></span>\n          </article>')
        else:
            middle = ('<article class="change-card" hidden>\n            <span><span class="v"></span></span>\n'
                      "          </article>")
        body = (f'        <div class="compare{"" if change else " two"}">\n          {left_card}\n          '
                f"{middle}\n          {right_card}\n        </div>")
        panels = [p for p in (left_panel, right_panel) if p]
        paragraphs = [_general_sentence(left_say)] + ([_general_sentence(change)] if change else []) + [
            _general_sentence(right_say)]
        return self._content(t, tid, i, "compare", _general_stage(body, panels), paragraphs)

    def figures(self, t, tid, i):
        """One card per figure, made by the kit's node(): label, value and note; a figure with a detail is a
        button whose panel follows the hero. No flow arrows: figures are independent numbers (GENERAL_CSS)."""
        cards, panels, paragraphs = [], [], []
        for n, f in enumerate(_general_list(t, "figures"), 1):
            label, value, note, more = (_general_text(f, k) for k in ("label", "value", "note", "detail"))
            say = f"{label}: {value}"
            panel = f"{tid}-{n}" if more else None
            cards.append(node(label, value, note, tag="button" if more else "div",
                              attrs=build_attrs(n - 1, f"figure-{n}", say, say, inspect=panel)))
            if more:
                panels.append(detail(panel, label + " detail", e(more)))
            paragraphs.append(_general_sentence(say))
        body = '        <div class="hero">\n' + "".join(f"          {c}\n" for c in cards) + "        </div>"
        return self._content(t, tid, i, "figures", _general_stage(body, panels), paragraphs)

    def close(self, t, tid, i):
        """One card per point, each only its value line; the last is the outcome. The shell's flow arrows stay."""
        pts = [p.strip() for p in _general_list(t, "points") if isinstance(p, str)]
        cards = []
        for n, p in enumerate(pts, 1):
            cls = "step node outcome" if n == len(pts) else "step node"
            cards.append(f'<div class="{cls}" {build_attrs(n - 1, f"close-{n}", p, p)}>'
                         f'<span><span class="v">{vx(p)}</span></span></div>')
        body = '        <div class="hero">\n' + "".join(f"          {c}\n" for c in cards) + "        </div>"
        return self._content(t, tid, i, "close", _general_stage(body, []), [_general_sentence(p) for p in pts])

    def end(self, t, tid, i):
        text = _general_text(t, "title") or GENERAL_END["title"]
        subtitle = _general_text(t, "subtitle") or GENERAL_END["subtitle"]
        inner = (f'      <header class="hd">\n        <h1>{e(text)}</h1>\n'
                 f'        <p class="sub">{e(subtitle)}</p>\n      </header>\n'
                 + f"      {GENERAL_LOGO_SLOT}\n{CAPTIONBAR}\n      "
                 + notes(tid, "Thank the room", _general_text(t, "notes")))
        return self._topic(t, tid, i, "end", "End", GENERAL_END_CAPTION, GENERAL_END_SAY, inner, "slide end-topic")


def _general_build(story, notes_name):
    """A general story's deck: the passes of html-it's build, over GeneralDeck's sections, with GENERAL_GLOSSARY."""
    story = clean_story(story)
    deck = story.get("deck") if isinstance(story.get("deck"), dict) else {}
    head, tail = shell()
    own = deck.get("glossary")
    glossary = {**GENERAL_GLOSSARY, **(own if isinstance(own, dict) else {})}
    # The tab title is the story title alone, with its own first use; the shell's own text counts as earlier use.
    name = story.get("title") if isinstance(story.get("title"), str) else ""
    title, _ = expand_acronyms(f"<title>{e(name.strip())}</title>", glossary)
    a, z = head.index("<title>"), head.index("</title>") + len("</title>")
    _, seen = expand_acronyms(head[z:], {})
    head = head[:a] + title + head[z:]
    head = head.replace('data-notes-url="DEMO_DECK_presenter.html"', f'data-notes-url="{e(notes_name)}"', 1)
    style = deck.get("style") if isinstance(deck.get("style"), dict) else {}
    if style.get("shimmer") is False:
        head = head.replace('<html lang="en" data-theme="warm">', '<html lang="en" data-theme="warm" class="no-shimmer">', 1)
    general = GeneralDeck(story)
    topics = "\n\n    ".join(general.topics())
    # Every content topic gets a whole-slide script: the story's deck.whole_say entry when it has one, else its
    # default settled say (R-whole). One map, so add_whole_say writes one attribute per section.
    whole = deck.get("whole_say")
    whole = {**general.whole, **{k: v for k, v in (whole.items() if isinstance(whole, dict) else ()) if v}}
    topics = add_whole_say(topics, whole)
    asides = NOTES_ASIDE.findall(topics)
    topics = NOTES_ASIDE.sub("\x00NOTES\x00", topics)
    topics, _ = expand_acronyms(topics, glossary, seen)
    notes_seen = set()
    for aside in asides:
        topics = topics.replace("\x00NOTES\x00", expand_acronyms(aside, glossary, notes_seen)[0], 1)
    topics = expand_spoken(topics, glossary)
    whole_seen = set()
    topics = WHOLE.sub(lambda m: m.group(1) + expand_acronyms(m.group(2), glossary, whole_seen)[0] + m.group(3), topics)
    rail_pattern = r'  <nav class="rail"[^>]*id="rail"[^>]*aria-label="[^"]*">.*?</nav>'
    generated_rail = generate_rail(topics)
    head = re.sub(rail_pattern, lambda m: generated_rail, head, count=1, flags=re.DOTALL)
    tail = re.sub(rail_pattern, lambda m: generated_rail, tail, count=1, flags=re.DOTALL)
    at = head.index("</head>")
    head = head[:at] + f'<script id="htmlit-general-space">{GENERAL_SPACE_JS}</script>\n<style id="htmlit-general">{GENERAL_CSS}</style>\n' + head[at:]
    return head + topics + tail


# Chrome drops a typed space when the editing host is itself a button (the compare card's Details), so it goes in by
# hand. It runs on window in the capture phase, ahead of the editor's own listener, and only for a button being typed in.
GENERAL_SPACE_JS = ("(function(){window.addEventListener('keydown',function(ev){var a=document.activeElement;"
                    "if(ev.key!==' '||ev.isComposing||ev.ctrlKey||ev.metaKey||ev.altKey||!a||a.tagName!=='BUTTON'||"
                    "!a.isContentEditable)return;ev.preventDefault();document.execCommand('insertText',false,' ');},true);})();")

GENERAL_BUILDS_NEVER_KINDS = ("title", "section", "end")


def general_builds_choice(value, ids, built, kinds, agenda=frozenset()):
    """builds_choice for a general deck: (level, topics, notes) for deck.builds *value*, the deck's topic *ids*, the
    set *built* of ids with builds in the On deck, *kinds* ({id: kind}) and the *agenda* ids (a points topic whose
    items jump). Never raises; the same notes as builds_choice. "never" is every title, section and end id; the
    Medium fallback is the first BUILDS_MAX_TOPICS built topics in deck order that are neither never nor an agenda
    (an agenda is a map, not a story turn). An explicit entry naming an agenda is honoured."""
    good = isinstance(value, dict) and isinstance(value.get("level"), str) and value["level"] in BUILDS_LEVELS
    level = value["level"] if good else "medium"
    notes = []
    if value is not None and not good:
        notes.append(("level",))
    kinds = kinds if isinstance(kinds, dict) else {}
    agenda = agenda or frozenset()
    never = {t for t in ids if kinds.get(t) in GENERAL_BUILDS_NEVER_KINDS}
    listed = value.get("topics") if isinstance(value, dict) else None
    listed = listed if isinstance(listed, list) else []
    valid = []
    for entry in listed:
        if not isinstance(entry, str) or entry not in ids:
            notes.append(("unknown", entry))
        elif entry in never:
            notes.append(("never", entry))
        elif entry not in built:
            notes.append(("no-builds", entry))
        elif entry not in valid:
            valid.append(entry)
    topics = valid[:BUILDS_MAX_TOPICS]
    if len(valid) > BUILDS_MAX_TOPICS:
        notes.append(("cap", list(topics), len(valid)))
    if not topics:
        topics = [t for t in ids if t in built and t not in never and t not in agenda][:BUILDS_MAX_TOPICS]
        if listed:
            notes.append(("fallback", list(topics)))
    return level, topics, (notes if level == "medium" else [])


def general_kinds_and_agenda(on):
    """(kinds, agenda) for general_builds_choice, read from the On deck *on*: kinds is {id: kind} from each section's
    data-topic-kind (None when absent), and agenda the ids whose body holds a path card, a data-goto="..." attribute.
    Words that only mention data-goto in an item's text are escaped in the deck, so they never make an agenda. Tellr's
    with_builds reads the same two values through this function."""
    kinds, agenda = {}, set()
    for m in _BUILDS_SECTION.finditer(on):
        sid = re.search(r'\sdata-slide-id="([^"]*)"', m.group(1))
        if not sid:
            continue
        kind = re.search(r'\sdata-topic-kind="([^"]*)"', m.group(1))
        kinds[sid.group(1)] = kind.group(1) if kind else None
        if re.search(r'\sdata-goto="', m.group(2)):
            agenda.add(sid.group(1))
    return kinds, frozenset(agenda)


def _general_levels(story, on):
    """The On deck *on* at the story's deck.builds level, as the builds_level wrapper applies it, but with
    general_builds_choice and the kinds and agenda of general_kinds_and_agenda. A Medium pick merges to two builds
    (general ids are never turn topics, so the split is the first item, then the rest); every other built topic is
    whole. Then <body> names the level."""
    sections = []
    for m in _BUILDS_SECTION.finditer(on):
        sid = re.search(r'\sdata-slide-id="([^"]*)"', m.group(1))
        if sid:
            sections.append((m, sid.group(1)))
    ids = [sid for _, sid in sections]
    built = {sid for m, sid in sections if _BUILDS_B.search(m.group(2))}
    kinds, agenda = general_kinds_and_agenda(on)
    value = (story.get("deck") or {}).get("builds") if isinstance(story.get("deck"), dict) else None
    level, topics, _ = general_builds_choice(value, ids, built, kinds, agenda)
    out, last = [], 0
    for m, sid in sections:
        if sid in built and level != "on":
            section = m.group(0)
            new = _builds_merged(sid, section) if level == "medium" and sid in topics else _builds_whole(section)
            out.append(on[last:m.start()] + new)
            last = m.end()
    on = "".join(out) + on[last:]
    at = on.index("<body") + len("<body")
    return on[:at] + ' data-builds-level="' + level + '"' + on[at:]


_preset_build = build


def build(story, notes_name):
    if not is_general(story):
        return _preset_build(story, notes_name)
    return _general_levels(story, _general_build(story, notes_name))
'''
NEW = "\n\n" + _BLOCK + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER not in text and (re.search(r"^def is_general\b", text, re.M) or "data-topic-kind" in text):
        raise ValueError(f"topic_kinds: {path}: html-it's builder already has its own is_general or "
                         "data-topic-kind, so html-it now builds a general story itself. Delete this patch and its "
                         "entry in scripts/sync_html_it_kit.sh.")
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"topic_kinds: {path}: the end of html-it's builder changed, so this patch no longer "
                         "matches it. If the synced release builds a general story itself, delete this patch; "
                         "if not, update topic_kinds.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"topic_kinds: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"topic_kinds: {n} patched, {len(results) - n} already patched")
