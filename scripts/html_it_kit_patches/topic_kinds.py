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
applies ``deck.builds`` (Medium, On, Off) through the ``builds_level`` patch's ``general_levels``: at Medium every
topic that passes the diagram test (``general_diagram_ids``) builds with every step, and every other topic shows whole
(``general_kinds_and_agenda`` reads the kinds and the agenda ids from the On deck; Tellr's ``with_builds`` calls it
too); it names the level on ``<body>``. html-it's command line (``main()``) still calls
``story_warnings``, which reads preset fields, so it builds preset stories only; Tellr never calls ``main()``.

A content topic may also carry a ``visual``: a tree of the kit's parts (``GENERAL_PARTS``: node, row, group, stack,
grid, sides, states). ``general_visual_ok`` says whether the renderer can read the tree; when it can, ``render_visual``
draws the hero from the parts and owns the steps, build ids, spoken words and escaping, and the section gains
``data-visual`` (``general_relation``, the one diagram test, also read through ``general_is_diagram`` and
``general_diagram_ids``). The visual's chips row and callout follow the stage, and ``general_fit`` sets the section's
``--hz`` so the hero fills the canvas. An unreadable tree builds as its topic's own kind.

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
# Every visual hero is at least 62% of the stage tall, and its parts stretch into that height (a row's cards as the
# kit's own cards are, a stack's layers, a group's and a grid's rows, the two sides' cards), so a short hero still
# fills the stage; general_fit grows a short hero's words into it. A row's label sits above its boxes, out of the
# flow, so the boxes take the row's whole height. A hero taller than the stage starts at its top (safe center), so it
# never rides up into the headline and its overflow shows below.
GENERAL_CSS = """
html:not([data-theme="dark"]) section[data-topic-kind]{--on-ground:var(--paper)}
html[data-theme="dark"] section[data-topic-kind]{--on-ground:var(--ink)}
section[data-topic-kind].slide.title-topic,section[data-topic-kind].slide.section-topic,section[data-topic-kind].slide.end-topic{background:var(--ground, var(--navy)); color:var(--on-ground); --logo-mark:var(--accent); --logo-word:var(--on-ground)}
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
section[data-topic-kind] .icard.decide{background:var(--ground, var(--navy)); border-color:var(--ground, var(--navy))}
html[data-theme="dark"] section[data-topic-kind] .icard.decide{border-color:var(--line-strong)}
section[data-topic-kind] .icard.decide .cap{color:var(--on-ground)}
section[data-topic-kind] .icard.decide .idec{color:var(--on-ground); border-top-color:color-mix(in oklab, var(--on-ground) 12%, transparent)}
section[data-topic-kind] .icard.decide .idec .ck{color:var(--on-ground); border-color:var(--on-ground)}
html.htmlit-capture section[data-topic-kind] .detail-open{display:none!important}
@media print{section[data-topic-kind] .detail-open{display:none!important}}
section[data-topic-kind] .hero.vis{gap:0; align-items:stretch}
section[data-topic-kind] .hero.vis > *{flex:1 1 auto; min-width:0}
section[data-topic-kind] .hero.vis > .node{flex:0 1 auto; width:min(100%, 480px)}
section[data-topic-kind] .hero.vis{min-height:62%}
section[data-topic-kind] .stage > .hero.vis{align-self:safe center}
section[data-topic-kind] .hero.vis :is(.stack,.compare){zoom:1; max-width:none}
section[data-topic-kind] .hero.vis .stack{justify-content:stretch}
section[data-topic-kind] .hero.vis .stack > *{flex:1 1 auto}
section[data-topic-kind] .hero.vis .compare{align-items:stretch}
section[data-topic-kind] .hero.vis .compare > .change-card{align-self:center}
section[data-topic-kind] .hero.vis .node{min-width:0; min-height:0; padding:20px 18px}
section[data-topic-kind] .hero.vis .node.quiet{background:transparent; border-style:dashed; box-shadow:none}
section[data-topic-kind] .vrow{display:flex; flex-wrap:wrap; align-items:stretch; justify-content:center; gap:14px 48px; width:100%}
section[data-topic-kind] .vrow > *{--grow:1; position:relative; flex:var(--grow) 1 0; min-width:0}
section[data-topic-kind] .vrow > .cap{flex:0 0 100%}
section[data-topic-kind] .vrow:has(> .cap){position:relative; padding-top:28px}
section[data-topic-kind] .vrow > .cap{position:absolute; top:0; left:0; right:0}
section[data-topic-kind] .vrow.flow > * + *::before{content:"→"; position:absolute; left:-38px; top:50%; transform:translateY(-50%); font-size:30px; font-weight:500; color:var(--green)}
section[data-topic-kind] .vrow.flow > .cap + *::before{content:none}
section[data-topic-kind] .hero.vis .stack[aria-label]::after{content:attr(aria-label); font-size:12px; font-weight:600; letter-spacing:.1em; text-transform:uppercase; text-align:center; color:var(--muted)}
section[data-topic-kind] :is(.vrow,.vgrid) > .cap{font-size:12px; font-weight:600; letter-spacing:.1em; text-transform:uppercase; text-align:center; color:var(--muted)}
section[data-topic-kind] .vgroup{display:grid; grid-template-columns:repeat(var(--cols,1), minmax(0,1fr)); gap:16px; align-content:start; width:100%}
section[data-topic-kind] .hero.vis > .vgroup{align-content:stretch}
section[data-topic-kind] .hero.vis > .vgroup:has(> .cap){grid-template-rows:min-content}
section[data-topic-kind] .vgroup > .cap{grid-column:1 / -1; margin-bottom:0}
section[data-topic-kind] .icard.vgroup{height:auto}
section[data-topic-kind] .vgroup.vgap-tight{gap:8px}
section[data-topic-kind] .vgroup.vgap-loose{gap:28px}
section[data-topic-kind] .icard.vgroup.vtone-sand{background:color-mix(in oklab, var(--sand) 38%, var(--paper))}
section[data-topic-kind] .icard.vgroup.vtone-mint{background:color-mix(in oklab, var(--mint) 30%, var(--paper))}
section[data-topic-kind] .vgrid{display:grid; grid-template-columns:minmax(120px, max-content) repeat(var(--cols,2), minmax(0,1fr)); gap:12px 16px; width:100%; align-items:stretch}
section[data-topic-kind] .vgrid > .cap{grid-column:1 / -1}
section[data-topic-kind] .hero.vis > .vgrid{grid-template-rows:min-content; align-content:stretch}
section[data-topic-kind] .hero.vis > .vgrid:has(> .cap){grid-template-rows:min-content min-content}
section[data-topic-kind] .vgrid > .vtick:first-child,section[data-topic-kind] .vgrid > .cap + .vtick{grid-column-start:2}
section[data-topic-kind] .vtick{padding-bottom:6px; border-bottom:1px solid var(--line); font-size:12px; font-weight:600; letter-spacing:.1em; text-transform:uppercase; text-align:center; color:var(--muted)}
section[data-topic-kind] .vtrack{grid-column:1 / -1; display:grid; grid-template-columns:subgrid; align-items:stretch}
section[data-topic-kind] .vlane{grid-column:1; align-self:center; font-size:12px; font-weight:600; letter-spacing:.1em; text-transform:uppercase; text-align:left; color:var(--accent-ink)}
section[data-topic-kind] .vtrack > :not(.vlane){grid-column:span var(--span,1)}
section[data-topic-kind] .vtrack > .node{max-width:none}
section[data-topic-kind] .hero.vis:has(> [data-sim-output]){gap:72px}
section[data-topic-kind] .vstates{display:flex; align-items:stretch; justify-content:center; gap:14px 48px; width:100%}
section[data-topic-kind] .vstates > *{position:relative; flex:1 1 0; min-width:0}
section[data-topic-kind] .vstates > * + *::before{content:"→"; position:absolute; left:-38px; top:50%; transform:translateY(-50%); font-size:30px; font-weight:500; color:var(--green)}
section[data-topic-kind] button.layer{width:100%; font:inherit; color:currentColor; text-align:left; cursor:pointer}
section[data-topic-kind] .node .s a{color:var(--accent-ink); text-decoration:none; border-bottom:1px dotted currentColor}
section[data-topic-kind] .vchips{flex:none; display:flex; flex-wrap:wrap; justify-content:center; gap:8px; padding-top:8px}
section[data-topic-kind] .vchip{padding:6px 14px; border:1px solid var(--line-strong); border-radius:999px; background:var(--paper); color:var(--ink-2); font-size:14px; font-weight:600}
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


def _general_side_say(s):
    """A compare side's spoken words: its label, then each point as a sentence."""
    label = _general_text(s, "label")
    pts = [p.strip() for p in _general_list(s, "points") if isinstance(p, str)]
    return label + ": " + " ".join(_general_sentence(p) for p in pts) if pts else label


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


# A content topic may carry a visual: a tree of the kit's parts (what slides are made of) that the renderer draws as
# the topic's hero. A shape the parts cannot make is answered by adding a part or a layout setting here.
# GENERAL_PARTS restates Tellr's htmlit_general.PART_KINDS (the kit never imports Tellr); a test pins the two equal.
GENERAL_PARTS = ("node", "row", "group", "stack", "grid", "sides", "states")
GENERAL_CONTENT_KINDS = ("points", "compare", "figures", "close")
GENERAL_VISUAL_DEPTH = 4
GENERAL_VISUAL_PARTS = 30
# Each list's count bounds in the visual contract, as (part, field): (lowest, highest).
_GENERAL_COUNTS = {("row", "parts"): (2, 6), ("group", "parts"): (1, 8), ("stack", "parts"): (2, 7),
                   ("grid", "axis"): (2, 6), ("grid", "lanes"): (1, 5), ("states", "options"): (2, 4),
                   ("states", "before"): (0, 3)}


def _general_count(x, lo, hi):
    return isinstance(x, list) and lo <= len(x) <= hi


def _general_int(x, lo, hi):
    return isinstance(x, int) and not isinstance(x, bool) and lo <= x <= hi


def _general_children(p):
    """A part's direct child parts in preorder: a grid's lane parts, a states part's before nodes, else its parts.
    Anything that is not a dict is skipped (the same walk as Tellr's htmlit_general)."""
    kind = p.get("part")
    if kind == "grid":
        lanes = p.get("lanes") if isinstance(p.get("lanes"), list) else []
        kids = [c for lane in lanes if isinstance(lane, dict) and isinstance(lane.get("parts"), list)
                for c in lane["parts"]]
    elif kind == "states":
        kids = p.get("before")
    else:
        kids = p.get("parts")
    return [c for c in kids if isinstance(c, dict)] if isinstance(kids, list) else []


def _general_preorder(p, out=None):
    out = [] if out is None else out
    out.append(p)
    for c in _general_children(p):
        _general_preorder(c, out)
    return out


def _general_fields_ok(p):
    """A part's own fields: a known part, an integer step when set, its required fields typed and each list's count in
    bounds. Its children are checked by the caller."""
    kind = p.get("part")
    if kind not in GENERAL_PARTS:
        return False
    if "step" in p and (isinstance(p["step"], bool) or not isinstance(p["step"], int)):
        return False
    for (k, field), (lo, hi) in _GENERAL_COUNTS.items():
        if k == kind and not (field == "before" and field not in p) and not _general_count(p.get(field), lo, hi):
            return False
    if kind == "node":
        return isinstance(p.get("value"), str)
    if kind in ("row", "group", "stack"):
        return all(isinstance(c, dict) for c in p["parts"])
    if kind == "grid":
        return all(isinstance(a, str) for a in p["axis"]) and all(
            isinstance(lane, dict) and isinstance(lane.get("parts"), list)
            and all(isinstance(c, dict) for c in lane["parts"]) for lane in p["lanes"])
    if kind == "sides":
        return all(isinstance(p.get(s), dict) and _general_count(p[s].get("points"), 1, 4) for s in ("left", "right"))
    return (isinstance(p.get("default"), str) and all(isinstance(o, dict) for o in p["options"])
            and all(isinstance(b, dict) and b.get("part") == "node" for b in p.get("before", [])))


def general_visual_ok(visual):
    """True only when the renderer can read the whole tree: a dict with a dict hero, every part known with its required
    fields typed, every list's count in bounds, depth GENERAL_VISUAL_DEPTH or less (the hero is level 1), at most
    GENERAL_VISUAL_PARTS parts, at most one states part, and no step inside a stepped part. String lengths, goto
    targets, id uniqueness and URLs are left to the story check: the renderer escapes every string, so it draws those
    trees safely. Never changes *visual*."""
    if not isinstance(visual, dict) or not isinstance(visual.get("hero"), dict):
        return False
    if "chips" in visual and not _general_count(visual["chips"], 0, 5):
        return False
    if "callout" in visual and not isinstance(visual["callout"], dict):
        return False
    seen = {"parts": 0, "states": 0}

    def ok(p, depth, stepped):
        if depth > GENERAL_VISUAL_DEPTH or not _general_fields_ok(p):
            return False
        seen["parts"] += 1
        seen["states"] += p["part"] == "states"
        if seen["parts"] > GENERAL_VISUAL_PARTS or seen["states"] > 1 or ("step" in p and stepped):
            return False
        return all(ok(c, depth + 1, stepped or "step" in p) for c in _general_children(p))

    return ok(visual["hero"], 1, False)


def _part_relation(p):
    kind = p.get("part") if isinstance(p, dict) else None
    kids = [c for c in (p.get("parts") or []) if isinstance(c, dict)] if isinstance(p, dict) else []
    if kind == "row" and p.get("flow", True) is not False and len(kids) >= 2:
        return "order"
    if kind == "stack" and len(kids) >= 2:
        return "layers"
    if kind == "sides" and isinstance(p.get("left"), dict) and isinstance(p.get("right"), dict):
        return "sides"
    if kind == "states" and len([o for o in p.get("options") or [] if isinstance(o, dict)]) >= 2:
        return "states"
    if kind == "grid":
        placed = [c for lane in p.get("lanes") or [] if isinstance(lane, dict)
                  for c in lane.get("parts") or [] if isinstance(c, dict)]
        if len(p.get("axis") or []) >= 2 and len(placed) >= 2:
            return "axis"
        kids = placed
    for c in kids:
        r = _part_relation(c)
        if r:
            return r
    return None


def general_relation(t):
    """The one diagram test: the relation a topic's slide draws, or None. A readable visual gives the first relation
    in a preorder walk from its hero (a node or a group adds none itself); with no readable visual, compare is sides
    and close with two or more points is order. Never changes *t*."""
    if not isinstance(t, dict):
        return None
    v = t.get("visual")
    if general_visual_ok(v):
        return _part_relation(v["hero"])
    if t.get("kind") == "compare":
        return "sides"
    if t.get("kind") == "close" and len([x for x in t.get("points") or [] if isinstance(x, str)]) >= 2:
        return "order"
    return None


def general_is_diagram(t):
    return general_relation(t) is not None


def general_diagram_ids(story):
    """The ids (general_topic_ids) of the story's content topics that pass the diagram test."""
    topics = story.get("topics") if isinstance(story, dict) else None
    topics = topics if isinstance(topics, list) else []
    return frozenset(tid for t, tid in zip(topics, general_topic_ids(topics))
                     if isinstance(t, dict) and t.get("kind") in GENERAL_CONTENT_KINDS and general_is_diagram(t))


# The automatic fit (--hz on the section): the hero's width in node boxes sets W and its height sets H, each added up
# through nesting (_general_extent), and the fit is the smaller, less a little when a chips row or a callout shares
# the stage.
GENERAL_FIT_W = {1: 1.35, 2: 1.30, 3: 1.20, 4: 1.05, 5: 0.95, 6: 0.88}
GENERAL_FIT_H = {1: 1.35, 2: 1.25, 3: 1.10, 4: 1.00, 5: 0.92, 6: 0.85}
GENERAL_FIT_EXTRAS = 0.05
GENERAL_FIT_RANGE = (0.80, 1.80)
# The fit's height check: the kit's type sizes and boxes, in the hero's own pixels, so general_fit can estimate how
# tall the drawn hero is at a zoom from its parts' own words, and lower the zoom until the stage holds it.
GENERAL_FIT_HERO_W = 1120        # the .hero max-width on the canvas, at any zoom
GENERAL_FIT_ROOM = 573           # the stage's height for the hero, with no chips row and no callout below it
GENERAL_FIT_CHIPS = (40, 36)     # a chips row's height: its first line, then each further line
GENERAL_FIT_CALLOUT = (74, 23)   # a callout's height: its first line of text, then each further line
GENERAL_FIT_SLACK = 0.94         # the estimate's margin: the hero may fill this share of the room
GENERAL_FIT_FILL = 0.62          # a short hero's words grow to this share of the room (GENERAL_CSS's 62% floor)
GENERAL_FIT_STEP = 0.01
GENERAL_FIT_HEADLINE = (0.5, 48, 1088, 56)  # the headline's width per character (em), size, width, and line height
GENERAL_FIT_TITLE = {"node": 24, "states": 24, "sides": 32}  # each part's biggest words: a node's value, a side's title
GENERAL_FIT_WORD = 1.15          # a whole word's margin over the average: bold words run wider than the estimate


def _general_chips(visual):
    return [c.strip() for c in _general_list(visual, "chips") if isinstance(c, str) and c.strip()]


def _general_callout(visual):
    """The visual's callout as (kind, label, text), or None when it has no text. The default label is the kit's own
    words for each callout kind."""
    c = visual.get("callout") if isinstance(visual, dict) else None
    text = _general_text(c, "text")
    if not text:
        return None
    ask = c.get("kind") == "ask"
    return ("ask" if ask else "note", _general_text(c, "label") or ("Worth confirming" if ask else "Good to know"),
            text)


def _general_extent(p):
    """(width, height) of a part in node boxes, added up through nesting the way the parts lay out: a row places its
    parts side by side (widths add, the tallest sets the height), a stack piles them (heights add, the widest sets
    the width), a group is a grid of equal columns (columns times its widest part, each grid row as tall as its
    tallest part), and a grid is its axis wide and its tick row plus each lane's tallest part tall."""
    kind, kids = p.get("part"), _general_children(p)
    ext = [_general_extent(c) for c in kids]
    if kind == "row" and ext:
        return sum(w for w, _ in ext), max(h for _, h in ext)
    if kind == "stack" and ext:
        return max(w for w, _ in ext), sum(h for _, h in ext)
    if kind == "group" and ext:
        cols = min(p["columns"] if _general_int(p.get("columns"), 1, 6) else 4, len(ext))
        rows = [ext[i:i + cols] for i in range(0, len(ext), cols)]
        return cols * max(w for w, _ in ext), sum(max(h for _, h in r) for r in rows)
    if kind == "grid":
        axis, lanes = p.get("axis"), p.get("lanes")
        w = max(1, len(axis) if isinstance(axis, list) else 0)
        h = 1
        for lane in lanes if isinstance(lanes, list) else []:
            placed = lane.get("parts") if isinstance(lane, dict) and isinstance(lane.get("parts"), list) else []
            placed = [c for c in placed if isinstance(c, dict)]
            h += max([1] + [_general_extent(c)[1] for c in placed])
        return w, h
    if kind == "sides":
        sides = [p.get(s) for s in ("left", "right")]
        return 3 if _general_text(p, "change") else 2, max([1] + [len(_general_list(s, "points")) for s in sides])
    if kind == "states":
        # The before nodes and the output side by side, the option buttons under them.
        return sum(w for w, _ in ext) + 1, max([1] + [h for _, h in ext]) + 1
    return 1, 1


def _general_lines(text, em, px, width, whole=False):
    """How many lines *text* wraps to at a *px* font in *width* pixels, each character *em* wide on average (a greedy
    fill, a word longer than the line taking as many lines as it spans). With *whole*, a word longer than the line
    (by GENERAL_FIT_WORD's margin) gives no count at all (infinity): the words wrap between words, never inside one."""
    if not text:
        return 0
    char, n, used = em * px, 1, 0.0
    for word in text.split():
        w = len(word) * char
        if whole and w * GENERAL_FIT_WORD > width:
            return float("inf")
        if w > width:
            n += (1 if used else 0) + int(w // max(width, 1))
            used = w % max(width, 1)
            continue
        if used and used + 0.3 * px + w > width:
            n, used = n + 1, w
        else:
            used = used + 0.3 * px + w if used else w
    return n


def _general_node_tall(p, width, whole=False):
    """A node box's height in *width* pixels: the kit's .node padding and border, its label, value, sub (with its
    source label) and tags lines. *whole* as in _general_lines."""
    w = width - 39
    sub = " ".join(x for x in (_general_text(p, "sub"), _general_text(p.get("source"), "label")) if x)
    tags = " · ".join(x.strip() for x in _general_list(p, "tags") if isinstance(x, str) and x.strip())
    h = 43 + (14.4 if _general_text(p, "label") else 0)
    h += 9 + 30.5 * max(1, _general_lines(_general_text(p, "value"), 0.55, 24, w, whole))
    h += 7 + 20.7 * _general_lines(sub, 0.5, 16, w, whole) if sub else 0
    h += 10 + 15.6 * _general_lines(tags, 0.58, 12, w, whole) if tags else 0
    return h


def _general_tall(p, width, spanned=False, whole=False):
    """The estimated height of part *p* drawn *width* pixels wide, in the hero's own pixels (before its zoom), from
    the kit's and GENERAL_CSS's sizes: a row's parts share its width by --grow, a group's columns split it, a stack
    piles its layers, a grid's lanes stack under its tick row. *spanned* is a grid cell, whose node fills its span.
    With *whole*, a word too long for its box makes the estimate infinite (see _general_lines)."""
    kind, kids = p.get("part"), _general_children(p)
    cap = 26 if _general_text(p, "label") else 0
    if kind == "node":
        return _general_node_tall(p, width if spanned else min(width, 380), whole)
    if kind == "row" and kids:
        grow = [_general_extent(c)[0] for c in kids]
        free = width - 48 * (len(kids) - 1)
        return cap + max(_general_tall(c, free * g / sum(grow), whole=whole) for c, g in zip(kids, grow))
    if kind == "group" and kids:
        cols = min(p["columns"] if _general_int(p.get("columns"), 1, 6) else 4, len(kids))
        gap = {"tight": 8, "loose": 28}.get(p.get("gap"), 16)
        cw = (width - 42 - gap * (cols - 1)) / cols
        rows = [kids[i:i + cols] for i in range(0, len(kids), cols)]
        return (38 + (12 + gap if cap else 0) + gap * (len(rows) - 1)
                + sum(max(_general_tall(c, cw, whole=whole) for c in r) for r in rows))
    if kind == "stack" and kids:
        layers = [31 + max(14.4, 24 * _general_lines(_general_text(c, "value"), 0.55, 18, width - 325, whole))
                  if c.get("part") == "node" else _general_tall(c, width, whole=whole) for c in kids]
        return sum(layers) + 10 * (len(layers) - 1) + (22 if cap else 0)
    if kind == "grid":
        axis, lanes = _general_list(p, "axis"), _general_list(p, "lanes")
        cols = max(1, len(axis))
        col = (width - 120 - 16 * cols) / cols
        h = 22 + (24 if cap else 0)
        for lane in lanes:
            placed = [c for c in _general_list(lane, "parts") if isinstance(c, dict)]
            spans = [c["span"] if _general_int(c.get("span"), 1, 6) else 1 for c in placed]
            h += 12 + max([0] + [_general_tall(c, col * n + 16 * (n - 1), spanned=True, whole=whole)
                                 for c, n in zip(placed, spans)])
        return h
    if kind == "sides":
        change = _general_text(p, "change")
        cw = ((width - 258) if change else (width - 24)) / 2 - 59
        cards = []
        for side in (p.get("left"), p.get("right")):
            pts = [x for x in _general_list(side, "points") if isinstance(x, str)]
            cards.append(71 + (48 if _general_text(side, "title") else 0) + (40 if _general_text(side, "detail") else 0)
                         + 25.6 * sum(_general_lines(x, 0.5, 18, cw, whole) for x in pts))
        return cap + max([250] + cards)
    if kind == "states":
        out = {"label": _general_text(p, "label")}
        opts = [o for o in _general_list(p, "options") if isinstance(o, dict)]
        d = next((o for o in opts if _general_text(o, "key") == p.get("default")), opts[0] if opts else {})
        out.update(value=_general_text(d, "value"), sub=_general_text(d, "sub"))
        boxes = kids + [dict(out, part="node")]
        w = (width - 48 * (len(boxes) - 1)) / len(boxes)
        return max(_general_tall(c, w, whole=whole) for c in boxes)
    return 0


def _general_title_px(p):
    """The biggest words' size in part *p*'s tree, in the hero's own pixels (GENERAL_FIT_TITLE), 0 for none."""
    return max([GENERAL_FIT_TITLE.get(p.get("part"), 0)] + [_general_title_px(c) for c in _general_children(p)])


def _general_room(visual, title=""):
    """The stage's height left for the hero, in canvas pixels: GENERAL_FIT_ROOM less each headline line after the
    first (the *title* wrapped at GENERAL_FIT_HEADLINE), and less the chips row and the callout under the stage, each
    by its estimated lines."""
    em, px, width, line = GENERAL_FIT_HEADLINE
    room = GENERAL_FIT_ROOM - line * max(0, _general_lines(title, em, px, width) - 1)
    chips = _general_chips(visual)
    if chips:
        lines, used = 1, 0.0
        for c in chips:
            w = len(c) * 8.4 + 38
            lines, used = (lines + 1, w) if used and used + w > 1180 else (lines, used + w)
        room -= GENERAL_FIT_CHIPS[0] + GENERAL_FIT_CHIPS[1] * (lines - 1)
    callout = _general_callout(visual)
    if callout:
        room -= GENERAL_FIT_CALLOUT[0] + GENERAL_FIT_CALLOUT[1] * (_general_lines(callout[2], 0.5, 16, 800) - 1)
    return room


def general_fit(visual, title=""):
    """The hero's fit, written as the section's --hz: min(W, H) from GENERAL_FIT_W and GENERAL_FIT_H (6 or more
    reads as 6), less GENERAL_FIT_EXTRAS with a chips row or a callout, rounded to two decimals and kept inside
    GENERAL_FIT_RANGE. Then the height check, against the stage's room under the topic's *title*: while the hero's
    estimated height at that zoom (_general_tall, at the width the zoom leaves it) is more than GENERAL_FIT_SLACK of
    the room, the fit steps down by GENERAL_FIT_STEP, never under the range. A short hero instead steps up, so its
    words grow into the stage GENERAL_CSS gives it: while its estimate stays inside GENERAL_FIT_FILL of the room with
    every word whole in its box (the estimate's *whole* mode, so the width holds too), and its biggest words
    (_general_title_px) stay smaller than the headline, to the range's top at most. Never changes *visual*."""
    hero = visual.get("hero") if isinstance(visual, dict) else None
    w, h = _general_extent(hero) if isinstance(hero, dict) else (1, 1)
    less = GENERAL_FIT_EXTRAS if _general_chips(visual) or _general_callout(visual) else 0
    lo, hi = GENERAL_FIT_RANGE
    fit = min(hi, max(lo, round(min(GENERAL_FIT_W[min(w, 6)], GENERAL_FIT_H[min(h, 6)]) - less, 2)))
    if isinstance(hero, dict):
        room = _general_room(visual, title)
        big = _general_title_px(hero)

        def tall(z, whole=False):
            return _general_tall(hero, GENERAL_FIT_HERO_W / z, whole=whole) * z

        while fit > lo and tall(fit) > room * GENERAL_FIT_SLACK:
            fit = max(lo, round(fit - GENERAL_FIT_STEP, 2))
        while fit < hi:
            z = round(fit + GENERAL_FIT_STEP, 2)
            if big * z >= GENERAL_FIT_HEADLINE[1] or tall(z, whole=True) > room * GENERAL_FIT_FILL:
                break
            fit = z
    return float(fit)


def _general_source_link(src):
    """A node source's new-tab link; only an http or https address becomes a link, any other gives its label alone."""
    url, label = _general_text(src, "url"), _general_text(src, "label")
    if not re.match(r"https?://", url, re.I):
        return e(label)
    return f'<a href="{e(url)}" target="_blank" rel="noopener">{e(label or url)} ↗</a>'


def _general_part_ids(hero):
    """{id(part or lane): its build id}. A part keeps its own id when it is in id form and no earlier part kept it,
    else it gets <part>-<n>, the smallest free n, in preorder; lanes follow as lane-<n>. These are the ids Tellr's
    normalizer writes, so a tree that was never normalized builds with the same ids. Never changes the tree."""
    parts = _general_preorder(hero)
    lanes = [lane for p in parts if p.get("part") == "grid" and isinstance(p.get("lanes"), list)
             for lane in p["lanes"] if isinstance(lane, dict)]
    used, out = set(), {}
    for items, prefix in ((parts, lambda p: p.get("part") if p.get("part") in GENERAL_PARTS else "part"),
                          (lanes, lambda lane: "lane")):
        kept, own = set(used), []
        for x in items:
            pid = x.get("id")
            good = isinstance(pid, str) and _GENERAL_ID.fullmatch(pid) is not None and pid not in kept
            own.append(good)
            if good:
                kept.add(pid)
        used |= kept
        for x, good in zip(items, own):
            if good:
                out[id(x)] = x["id"]
                continue
            name, n = prefix(x), 1
            while f"{name}-{n}" in used:
                n += 1
            out[id(x)] = f"{name}-{n}"
            used.add(out[id(x)])
    return out


def _general_at(attrs, style=""):
    """Attributes for an opening tag, with a leading space; empty when there are none."""
    joined = " ".join(x for x in (attrs, f'style="{style}"' if style else "") if x)
    return " " + joined if joined else ""


class _GeneralVisual:
    """One visual tree drawn from the kit's parts. Steps, build ids and the spoken words are decided here, never by
    the model; every model string goes through e() once, or vx() for a card value."""

    def __init__(self, t, tid):
        self.t, self.tid = t, tid
        self.hero = t["visual"]["hero"]
        self.ids = _general_part_ids(self.hero)
        # Detail panels in drawing order, and the one states part's controls (a direct child of .stage).
        self.panels, self.controls = [], ""
        # True when a sides hero steps its own cards: left, change, right.
        self.cards = False
        declared = [p for p in _general_preorder(self.hero) if "step" in p]
        kind = self.hero.get("part")
        if declared:
            # Only parts that carry a step are steps, ranked by their step value (gaps compact).
            ranks = sorted({p["step"] for p in declared})
            self.steps = {id(p): ranks.index(p["step"]) for p in declared}
        elif kind == "sides":
            self.steps, self.cards = {}, True
        elif kind == "states":
            # The before nodes, then the output (keyed apart from the part itself).
            before = _general_children(self.hero)
            self.steps = {id(b): n for n, b in enumerate(before)}
            self.steps[("out", id(self.hero))] = len(before)
        else:
            kids = (self.hero["lanes"] if kind == "grid"
                    else self.hero["parts"] if kind in ("row", "group", "stack") else [self.hero])
            self.steps = {id(k): n for n, k in enumerate(kids)}
        self.builds = {}

    @staticmethod
    def _option(p):
        """A states part's keyed options, and the default one (the first when the default names none)."""
        opts = [o for o in p["options"] if _general_text(o, "key")]
        default = next((o for o in opts if _general_text(o, "key") == p["default"]), opts[0] if opts else {})
        return opts, default

    def _out_words(self, p):
        """A states output's spoken words: the states label and the default option's value, then its sub."""
        _, d = self._option(p)
        label, value, sub = _general_text(p, "label"), _general_text(d, "value"), _general_text(d, "sub")
        head = f"{label}: {value}" if label and value else value or label
        return " ".join(s for s in (_general_sentence(head), _general_sentence(sub)) if s)

    def words(self, x):
        """A part's or a lane's spoken words, as sentences: a node is its label and value, then its sub; a sides part
        its label, the left side, the change, then the right side; a states part its before nodes, then its output; a container is its label, then
        each of its parts' words."""
        if x.get("part") == "node":
            label, value, sub = (_general_text(x, k) for k in ("label", "value", "sub"))
            head = f"{label}: {value}" if label and value else value or label
            return " ".join(s for s in (_general_sentence(head), _general_sentence(sub)) if s)
        if x.get("part") == "sides":
            said = [_general_text(x, "label"), _general_side_say(x["left"]), _general_text(x, "change"),
                    _general_side_say(x["right"])]
            return " ".join(_general_sentence(s) for s in said if s)
        if x.get("part") == "states":
            said = [self.words(c) for c in _general_children(x)] + [self._out_words(x)]
            return " ".join(s for s in said if s)
        if x.get("part") == "grid":
            kids = x["lanes"]
        elif "part" in x:
            kids = _general_children(x)
        else:
            kids = [c for c in x.get("parts") or [] if isinstance(c, dict)]
        said = [_general_sentence(_general_text(x, "label"))] + [self.words(c) for c in kids]
        return " ".join(s for s in said if s)

    def step(self, x):
        """(attributes, is_step) for a part or lane: build_attrs with its own words when it is a step."""
        if id(x) not in self.steps:
            return "", False
        b, bid = self.steps[id(x)], self.ids[id(x)]
        say = self.words(x) or _general_sentence(_general_text(self.t, "title")) or bid
        self.builds.setdefault(b, []).append(say)
        return build_attrs(b, bid, say, say), True

    def draw(self, p, style="", own=True):
        """*p*'s markup. *style* is a grid lane's span or a row's share; *own* is False when a wrapper already carries p's step."""
        attrs, stepped = self.step(p) if own else ("", False)
        kind = p["part"]
        step = " step" if stepped else ""
        label = _general_text(p, "label")
        cap = f'<div class="cap">{e(label)}</div>' if label else ""
        if kind == "node":
            tone = p.get("tone")
            cls = ("node" + step + (" outcome" if p.get("emphasis") is True else "")
                   + (" source" if tone == "start" else "") + (" quiet" if tone == "quiet" else ""))
            tags = [x.strip() for x in _general_list(p, "tags") if isinstance(x, str) and x.strip()]
            extra = f'<span class="s m">{e(" · ".join(tags))}</span>' if tags else ""
            value, sub = _general_text(p, "value"), _general_text(p, "sub")
            trigger, tag = self.trigger(p, label or value), "div"
            if trigger:
                attrs, tag = " ".join(x for x in (attrs, trigger) if x), "button"
            s_html = None
            if isinstance(p.get("source"), dict):
                # A trigger is a button, and a button holds no link: it shows the source's label alone.
                src = e(_general_text(p["source"], "label")) if trigger else _general_source_link(p["source"])
                s_html = " ".join(x for x in (e(sub), src) if x)
            out = node(label, value, sub, extra=extra, cls=cls, tag=tag, attrs=_general_at(attrs, style).lstrip(),
                       s_html=s_html)
            # A jump is no disclosure, so its button carries no aria-expanded.
            return out.replace(' aria-expanded="false"', "", 1) if "data-goto=" in trigger else out
        if kind == "sides":
            return self.sides(p, attrs, step, style)
        if kind == "states":
            return self.states(p, attrs, step, style)
        if kind == "row":
            flow = " flow" if p.get("flow", True) is not False else ""
            # A part more than one box wide takes a matching share of the row (--grow, read by GENERAL_CSS).
            grow = [_general_extent(c)[0] for c in p["parts"]]
            return (f'<div class="vrow{flow}{step}"{_general_at(attrs, style)}>' + cap
                    + "".join(self.draw(c, style=f"--grow:{g}" if g > 1 else "") for c, g in zip(p["parts"], grow))
                    + "</div>")
        if kind == "group":
            cols = p.get("columns") if _general_int(p.get("columns"), 1, 6) else min(len(p["parts"]), 4)
            look = ({"tight": " vgap-tight", "loose": " vgap-loose"}.get(p.get("gap"), "")
                    + {"sand": " vtone-sand", "mint": " vtone-mint"}.get(p.get("tone"), ""))
            css = f"--cols:{cols}" + (f"; {style}" if style else "")
            return (f'<div class="icard vgroup{look}{step}"{_general_at(attrs, css)}>' + cap
                    + "".join(self.draw(c) for c in p["parts"]) + "</div>")
        if kind == "stack":
            layers = []
            for c in p["parts"]:  # bottom first: the kit's .stack lays its children out bottom up
                at, cs = self.step(c)
                cstep = " step" if cs else ""
                if c["part"] == "node":
                    lc = ("layer" + (" used" if c.get("emphasis") is True else "")
                          + (" quiet" if c.get("tone") == "quiet" else "") + cstep)
                    trigger = self.trigger(c, _general_text(c, "label") or _general_text(c, "value"))
                    tag = "button" if trigger else "div"
                    if trigger:
                        at = " ".join(x for x in (at, 'type="button"', trigger) if x)
                        at += "" if "data-goto=" in trigger else ' aria-expanded="false"'
                    layers.append(f'<{tag} class="{lc}"{_general_at(at)}><span class="ln">{e(_general_text(c, "label"))}'
                                  f'</span><span class="lp">{vx(_general_text(c, "value"))}</span></{tag}>')
                else:
                    layers.append(f'<div class="vgroup{cstep}"{_general_at(at)}>{self.draw(c, own=False)}</div>')
            # Every child of the kit's .stack is a layer, so its label names the group (shown by GENERAL_CSS).
            named = f'role="group" aria-label="{e(label)}"' if label else ""
            at = " ".join(x for x in (named, attrs) if x)
            return f'<div class="stack{step}"{_general_at(at, style)}>' + "".join(layers) + "</div>"
        if kind == "grid":
            cells = [f'<div class="vtick">{e(a.strip())}</div>' for a in p["axis"]]
            for lane in p["lanes"]:
                at, ls = self.step(lane)
                placed = "".join(self.draw(c, style=f"--span:{c['span']}" if _general_int(c.get("span"), 1, 6) else "")
                                 for c in lane["parts"])
                cells.append(f'<div class="vtrack{" step" if ls else ""}"{_general_at(at)}>'
                             f'<div class="vlane">{e(_general_text(lane, "label"))}</div>{placed}</div>')
            css = f"--cols:{len(p['axis'])}" + (f"; {style}" if style else "")
            return f'<div class="vgrid{step}"{_general_at(attrs, css)}>' + cap + "".join(cells) + "</div>"
        raise ValueError(f"the renderer does not draw a {kind!r} part")

    def trigger(self, p, name):
        """A node's trigger attribute: data-inspect naming its detail panel (<tid>-<part id>, the panel added to the
        stage), else data-goto naming its topic; empty with neither. A node does one or the other (the story check)."""
        more, goto = _general_text(p, "detail"), _general_text(p, "goto")
        if more:
            panel = f"{self.tid}-{self.ids[id(p)]}"
            self.panels.append(detail(panel, name + " detail", e(more)))
            return f'data-inspect="{e(panel)}"'
        return f'data-goto="{e(goto)}"' if goto else ""

    def sides(self, p, attrs, step, style):
        """The kit's compare markup, its cards from GeneralDeck._side. A sides hero steps its cards (left, change,
        right, build ids <id>-left, <id>-change, <id>-right); anywhere else the part is one step or none, and its cards
        take no build. Panel ids are <tid>-<id>-left and <tid>-<id>-right, so two sides parts never share one."""
        pid, change = self.ids[id(p)], _general_text(p, "change")
        own = self.cards and p is self.hero
        builds = (0, 1, 2 if change else 1) if own else (None, None, None)
        lead = "step " if own else ""
        left, left_say, left_panel = GeneralDeck._side(self.tid, f"{pid}-left", p["left"], builds[0], f"{pid}-left",
                                                       lead + "compare-card")
        right, right_say, right_panel = GeneralDeck._side(self.tid, f"{pid}-right", p["right"], builds[2],
                                                          f"{pid}-right", lead + "compare-card future")
        if change and own:
            middle = (f'<article class="step change-card" {build_attrs(1, f"{pid}-change", change, change)}>\n'
                      f'            <span><span class="v">{vx(change)}</span></span>\n          </article>')
        elif change:
            middle = (f'<article class="change-card">\n            <span><span class="v">{vx(change)}</span></span>\n'
                      "          </article>")
        else:
            middle = ('<article class="change-card" hidden>\n            <span><span class="v"></span></span>\n'
                      "          </article>")
        if own:
            for b, say in ((0, left_say), (1, change), (builds[2], right_say)):
                if say:
                    self.builds.setdefault(b, []).append(_general_sentence(say))
        self.panels += [x for x in (left_panel, right_panel) if x]
        label = _general_text(p, "label")
        named = f'role="group" aria-label="{e(label)}"' if label else ""
        at = " ".join(x for x in (named, attrs) if x)
        return (f'<div class="compare{"" if change else " two"}{step}"{_general_at(at, style)}>\n          {left}\n'
                f"          {middle}\n          {right}\n        </div>")

    def states(self, p, attrs, step, style):
        """The shell's simulate markup: the before nodes, then the output (node outcome with data-sim-output, -default
        and -map, its v and s fields showing the default option) and the option buttons, kept for the stage. A states
        hero steps its before nodes, then its output (<id>-out); anywhere else the part is one step or none, its
        nodes and output inside div.vstates."""
        pid, label = self.ids[id(p)], _general_text(p, "label")
        before = "".join(self.draw(b) for b in _general_children(p))
        opts, d = self._option(p)
        key = _general_text(d, "key")
        sim = json.dumps({_general_text(o, "key"): {"v": _general_text(o, "value"), "s": _general_text(o, "sub")}
                          for o in opts})
        out_at, out_cls = "", "node outcome"
        if ("out", id(p)) in self.steps:
            b, say = self.steps[("out", id(p))], self._out_words(p) or f"{pid}-out"
            self.builds.setdefault(b, []).append(say)
            out_at, out_cls = build_attrs(b, f"{pid}-out", say, say), "step node outcome"
        sim_at = f'data-sim-output="{e(pid)}" data-sim-default="{e(key)}" data-sim-map="{e(sim)}"'
        out = (f'<div class="{out_cls}"{_general_at(" ".join(x for x in (out_at, sim_at) if x))}>'
               f'<span><span class="k">{e(label)}</span>'
               f'<span class="v" data-sim-field="v">{e(_general_text(d, "value"))}</span>'
               f'<span class="s" data-sim-field="s">{e(_general_text(d, "sub"))}</span></span></div>')
        buttons = "".join(
            f'\n          <button type="button" data-simulate="{e(pid)}" data-simulate-value="{e(_general_text(o, "key"))}"'
            f' aria-pressed="{"true" if o is d else "false"}">{e(_general_text(o, "label"))}</button>' for o in opts)
        self.controls = (f'        <div class="sim-controls" role="group" aria-label="{e("Choose " + label)}">\n'
                         f'          <span class="sim-label">{e(label)}</span>{buttons}\n        </div>')
        if p is self.hero and not step:
            return before + out
        return f'<div class="vstates{step}"{_general_at(attrs, style)}>' + before + out + "</div>"


def render_visual(t, tid):
    """(body, paragraphs, panels) for a content topic whose visual general_visual_ok reads: body is the div.hero.vis
    element holding the hero part, then a states part's div.sim-controls (a direct child of .stage, as the shell's
    stage padding rule needs), paragraphs one spoken paragraph per build in build order, panels the detail panels
    that follow it in the stage."""
    drawn = _GeneralVisual(t, tid)
    part = drawn.draw(drawn.hero)
    body = '        <div class="hero vis">\n          ' + part + "\n        </div>"
    if drawn.controls:
        body += "\n" + drawn.controls
    return body, [" ".join(drawn.builds[b]) for b in sorted(drawn.builds)], drawn.panels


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
            # A content topic whose visual the renderer reads draws its hero from the tree; every other topic (and an
            # unreadable tree) builds by its kind, as before.
            if kind in GENERAL_CONTENT_KINDS and general_visual_ok(t.get("visual")):
                out.append(self.visual_topic(t, self.ids[i], i))
                continue
            if kind not in GENERAL_KINDS:
                raise ValueError(f"topic {i + 1}: {kind!r} is not a general topic kind")
            render = getattr(self, kind, None)
            if render is None:
                raise ValueError(f"topic {i + 1}: the general topic kind {kind!r} has no renderer yet")
            out.append(render(t, self.ids[i], i))
        return out

    def _topic(self, t, tid, i, kind, label, caption, say, inner, cls, hz=None):
        """topic() for a general section: its own say and cue win, the first section is the active one, and the
        opening tag names the kind right after its id. *hz* is the hero's fit (none writes no style)."""
        first = i == 0
        section = topic(tid, label, caption, _general_text(t, "say") or say, inner, hz=hz,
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

    def _content(self, t, tid, i, kind, stage, paragraphs, hz=None):
        """A content section: the header, the stage, the links, the caption bar and the notes. Its default settled
        script is the headline as one sentence, then each item as its own paragraph (R-whole). The whole-slide
        script adds the topic's own say last. *hz* is the hero's fit, passed to _topic."""
        text = _general_text(t, "title")
        inner = (_general_hd(_general_text(t, "eyebrow"), general_headline(t)) + "\n" + stage + "\n"
                 + _general_links(t) + f"\n{CAPTIONBAR}\n      " + notes(tid, "Talk track", _general_text(t, "notes")))
        say = "\n\n".join([_general_sentence(text)] + paragraphs)
        own = _general_text(t, "say").strip()
        # At Medium and Off the whole-slide script replaces the settled one, so the topic's own say rides along as
        # its last paragraph, unless it already is the default text (T12d, B3).
        self.whole[tid] = say if not own or own == say else say + "\n\n" + own
        return self._topic(t, tid, i, kind, text, text, say, inner, "slide", hz=hz)

    def visual_topic(self, t, tid, i):
        """A content topic drawn from its visual tree (render_visual), in the same header, links, caption bar and
        notes as every content kind. After the stage come the chips row (div.vchips) and the callout (the shell's
        div.discovery.one), before the links. The opening tag carries the fit (style="--hz:<general_fit>") and names
        the diagram test's relation (data-visual, "none" when the walk finds none) right after the kind."""
        visual = t["visual"]
        body, paragraphs, panels = render_visual(t, tid)
        stage = _general_stage(body, panels)
        chips = _general_chips(visual)
        if chips:
            stage += ('\n      <div class="vchips">' + "".join(f'<span class="vchip">{e(c)}</span>' for c in chips)
                      + "</div>")
        callout = _general_callout(visual)
        if callout:
            ask, label, text = callout
            cls = "worth-confirming" if ask == "ask" else "good-to-know"
            stage += (f'\n      <div class="discovery one">\n        <div class="callout {cls}"><span class="lbl">'
                      f'{e(label)}</span><span class="q">{e(text)}</span></div>\n      </div>')
        kind = t.get("kind")
        hz = f"{general_fit(visual, _general_text(t, 'title')):.2f}"
        section = self._content(t, tid, i, kind, stage, paragraphs, hz=hz)
        mark = f' data-topic-kind="{kind}"'
        return section.replace(mark, mark + f' data-visual="{general_relation(t) or "none"}"', 1)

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

    @staticmethod
    def _side(tid, side, s, b, bid, cls):
        """One compare card: its label, its title (empty when unset) and one p per point; a side with a detail
        ends with its Details button. Its panel id is <tid>-<side>. With *b* None the card takes no build (a sides
        part inside a stepped part); the compare kind and a visual's sides part share this one source."""
        label, title, more = (_general_text(s, k) for k in ("label", "title", "detail"))
        pts = [p.strip() for p in _general_list(s, "points") if isinstance(p, str)]
        say = _general_side_say(s)
        parts = [f'<div class="label">{e(label)}</div>', f"<h2>{e(title)}</h2>"] + [f"<p>{e(p)}</p>" for p in pts]
        if more:
            parts.append(f'<button type="button" class="detail-open" data-inspect="{e(tid)}-{side}" '
                         'aria-expanded="false">Details</button>')
        at = "" if b is None else " " + build_attrs(b, bid, say, say)
        card = (f'<article class="{cls}"{at}>\n            '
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

    def map_id(self):
        """The id of the opening map when this deck gets one (R-map), else None. A general deck with five or more
        content topics and no agenda (no points item with goto) opens with the map, id map or the first free map-N."""
        content = [t for t in self.items if isinstance(t, dict) and t.get("kind") in GENERAL_CONTENT_KINDS]
        if len(content) < 5:
            return None
        for t in content:
            if t.get("kind") == "points" and any(isinstance(p, dict) and _general_text(p, "goto")
                                                 for p in _general_list(t, "points")):
                return None
        n, mid = 1, "map"
        while mid in self.ids:
            n += 1
            mid = f"map-{n}"
        return mid

    def map_topic(self, mid):
        """The renderer-owned opening map: a goal card, a path card with a jump to each part, and a decide card, in the
        shell's intro markup. It has no build step, so it shows whole at every level. Each path number is the target's
        deck position (the map sits right after the first topic, so later topics shift by one)."""
        items = [t for t in self.items if isinstance(t, dict)]
        content = [t for t in items if t.get("kind") in GENERAL_CONTENT_KINDS]
        title = next((t for t in items if t.get("kind") == "title"), {})
        goal = _general_text(title, "subtitle") or _general_text(self.s, "title")
        end_at = next((n for n, t in enumerate(self.items) if isinstance(t, dict) and t.get("kind") == "end"),
                      len(self.items))
        pos = {tid: (n + 1 if n == 0 else n + 2) for n, tid in enumerate(self.ids)}
        sections = [(self.ids[n], t) for n, t in enumerate(self.items[:end_at])
                    if isinstance(t, dict) and t.get("kind") == "section"]
        path = sections or [(self.ids[n], t) for n, t in enumerate(self.items)
                            if isinstance(t, dict) and t.get("kind") in GENERAL_CONTENT_KINDS][:6]
        closes = [t for t in content if t.get("kind") == "close"]
        if closes:
            rows = [x for x in (_general_point(p)[0] for p in _general_list(closes[-1], "points")) if x]
        else:
            rows = [_general_text(content[-1], "title")] if content else []
        buttons = "".join(
            f'\n                <button type="button" class="iact" data-goto="{e(tid)}"><span class="in">{pos[tid]}</span>'
            f'<span><span class="it">{e(_general_text(t, "title"))}</span><span class="is"></span></span>'
            '<span class="ig">&#9656;</span></button>' for tid, t in path)
        decide = "".join(f'\n                <div class="idec"><span class="ck">&#10003;</span>{e(x)}</div>'
                         for x in rows)
        inner = (_general_hd("", headline("The", "plan")) + f"""
      <div class="stage">
        <div class="hero">
          <div class="intro">
            <div class="icard goal">
              <span class="cap">The goal</span>
              <div class="iq"><span class="qt">{e(goal)}</span></div>
            </div>
            <div class="farrow" aria-hidden="true">&#8594;</div>
            <div class="icard path">
              <span class="cap">The path</span>{buttons}
            </div>
            <div class="farrow" aria-hidden="true">&#8594;</div>
            <div class="icard decide">
              <span class="cap">What we decide</span>{decide}
            </div>
          </div>
        </div>
      </div>
{CAPTIONBAR}
      """ + notes(mid, "Open with the plan", ""))
        parts = " ".join(_general_sentence(_general_text(t, "title")) for _, t in path)
        decision = _general_sentence(", ".join(x.rstrip(".") for x in rows))
        self.whole[mid] = f"Here is the plan: {_general_sentence(goal)} {parts} By the end: {decision}"
        section = topic(mid, "Map", "The goal, the path, and what we decide.",
                        "That is the plan. Which part would you like to start with?", inner, cls="slide")
        mark = f'data-slide-id="{mid}"'
        return section.replace(mark, mark + ' data-topic-kind="map" data-renderer-owned', 1)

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
    parts = general.topics()
    # The opening map (R-map) goes right after the first topic, the title.
    map_id = general.map_id()
    if map_id and parts:
        parts.insert(1, general.map_topic(map_id))
    topics = "\n\n    ".join(parts)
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

def general_kinds_and_agenda(on):
    """(kinds, agenda) read from the On deck *on*: kinds is {id: kind} from each section's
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


_preset_build = build


def build(story, notes_name):
    if not is_general(story):
        return _preset_build(story, notes_name)
    # Medium builds every diagram topic piece by piece (builds_level.py's general_levels; decision 10).
    diagrams = general_diagram_ids(story)
    return general_levels(story, _general_build(story, notes_name), diagrams)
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
