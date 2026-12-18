"""Build a demo-package present deck from a demo_story.json. Stdlib only. See DEMO_PACKAGE.md.

Usage: python3 build_demo_deck.py demo_story.json DEMO_DECK.html [--presenter DEMO_DECK_presenter.html]

The deck's shell (styles, toolbar, engine, presenter wiring, export block) is the worked example
examples/demo-package/DEMO_DECK.html, copied byte for byte. A demo or POV story (the preset) builds ten topics from
the story, and a general story (Tellr's patch, "mode": "general") builds one topic per entry. [tellr:general_docstring]
For a demo or POV story, the
required fields carry the facts, and the optional `deck` block carries the short on-screen copy an agent writes
for this demo. A missing `deck` field falls back to plain wording drawn from the story and the positioning pack.
Nothing here invents a number: every figure on screen comes from `key_numbers`, the acts, or the pack.

Never hand-edit a generated deck's styles or script, and never run find-and-replace over it. Change the story and
build again.
"""
import argparse
import html
import json
import math
import re
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
EXAMPLE = HERE / "examples" / "demo-package" / "DEMO_DECK.html"
PRESENTER = HERE / "template-present-notes.html"
POSITIONING = HERE / "positioning_data.json"

FIRST_TOPIC = '<section class="slide'
MODES = ("demo", "pov")
# A point-of-view (POV) deck frames one use case for an account with no live demo, so it has no live-demo topic.
POV_TOPICS = ["title", "big-picture", "intro", "story", "one-decision", "platform", "phases", "close", "end"]
CS = ["Context", "Control", "Cost", "Choice"]
# The four healthcare and life sciences verticals name their phases Augment, Automate, Re-imagine.
HLS = {"Health plan", "Health system (provider)", "Biopharma", "Medical technology (MedTech)"}
# Short product names per layer, for a layer the demo does not use.
LAYER_SHORT = {
    "Open infrastructure": "Delta Lake and Apache Iceberg",
    "Agentic data": "Lakeflow · Lakehouse · Lakebase",
    "Unified governance": "Unity Catalog",
    "Enterprise context": "Genie Ontology",
    "Agentic work": "Genie · AI/BI dashboards",
    "Agentic development": "Agent Bricks",
    "Agentic apps": "Databricks Apps",
}
# The docs page behind a quiet layer's short name, so a name a demo does not use is still cited (checked 2026-10-20).
LAYER_DOCS = {
    "Enterprise context": "https://docs.databricks.com/aws/en/genie/genie-ontology",
}
LAYER_GROUPS = [
    ("foundation", ["Open infrastructure", "Agentic data"],
     "The foundation: data in open formats, ingested and served in one place.",
     "At the base, the data sits in open formats you own, ingested and served in one place."),
    ("governance", ["Unified governance"],
     "Governance: one catalog for data, documents, and agents.",
     "Next comes governance: one catalog for the data, the documents, and the agents."),
    ("context-layer", ["Enterprise context"],
     "Context: business meaning that grounds every answer.",
     "Then context: a layer of business meaning that grounds every answer."),
    ("work", ["Agentic work", "Agentic development", "Agentic apps"],
     "Work and development: coworkers for every team, and custom agents.",
     "And at the top, the work itself: AI coworkers for every team, and custom agents built on the same data."),
]
# The one-decision claims, two per need. A demo's `deck.one_decision.claims` overrides them.
CLAIMS = {
    "Context": {"v": "Whole picture", "s": "Current enough to act",
                "say": "First, context. The answer draws on all the relevant data, current enough to act on.",
                "detail": [("All the context.", "The data and documents behind the decision sit together."),
                           ("Earlier action.", "Risk shows up while there is still time to act.")]},
    "Control": {"v": "Data protected", "s": "Every answer traceable",
                "say": "Second, control. Sensitive data stays protected by role, and every answer can be traced to its source.",
                "detail": [("Data protected.", "Role-based access secures sensitive data across teams."),
                           ("Every answer traceable.", "Lineage and audit logs show where each answer came from.")]},
    "Cost": {"v": "Fits the task", "s": "Value, not tokens",
             "say": "Third, cost. Routine questions go to efficient models, the hard ones get deeper reasoning, and spend is tracked by program.",
             "detail": [("Cost fits the task.", "Simple questions go to lower-cost models, and complex work gets the frontier models."),
                        ("Value, not tokens.", "Spend is tracked by program or workflow.")]},
    "Choice": {"v": "Right model", "s": "Change without rebuilding",
               "say": "And fourth, choice. You use the right model for each job, and switch as models improve, without moving your governed data.",
               "detail": [("Right model per job.", "Use the right model for each task."),
                          ("Change without rebuilding.", "Switch models without moving governed data.")]},
}
EVIDENCE_INTACT = {"Biopharma", "Medical technology (MedTech)"}
PHASES = [  # key, default label (HLS label), default use cases, measure
    ("augment", "10X productivity", "Augment", "AI coworkers and personal agents", "Moves: speed and time to market"),
    ("automate", "Automate", "Automate", "Departmental agents and document intelligence", "Moves: operating expense"),
    ("reimagine", "Re-imagine", "Re-imagine", "Models on your own data, new experiences", "Moves: revenue"),
]


# Standard expansions for acronyms a demo story often carries. A story adds its own domain terms in deck.glossary.
GLOSSARY = {
    "AI/BI": "artificial intelligence and business intelligence", "AI": "artificial intelligence", "BI": "business intelligence",
    "ML": "machine learning", "UC": "Unity Catalog",
    "SQL": "Structured Query Language", "KPI": "key performance indicator", "ROI": "return on investment",
    "SA": "solutions architect", "POV": "point of view", "LLM": "large language model",
    "ETL": "extract, transform, load", "MCP": "Model Context Protocol", "API": "application programming interface",
    "PDF": "Portable Document Format", "RN": "registered nurse",
}
ACRONYM = re.compile(r"\b([A-Z]{2,}\d*)s?\b")
ACRONYM_PAIR = re.compile(r"\b([A-Z]{2,}\d*/[A-Z]{2,}\d*)\b")
# A block the lint never reads (script, style, pre, code), or any single tag. Everything between is visible text.
NOT_TEXT = re.compile(r"<(script|style|pre|code)\b[^>]*>.*?</\1\s*>|<[^>]+>", re.IGNORECASE | re.DOTALL)


def expand_acronyms(markup, glossary, seen=None):
    """Spell out each known acronym at its first use in the visible text, the house rule the prose lint checks.

    Only text between tags changes; tags, attributes, and script or style blocks are left alone. `seen` holds acronyms
    already used earlier in the document (expanded or not), so only first uses change. Returns the new markup and
    the updated `seen` set. An acronym with no glossary entry is left as it is, for the lint to report.

    Handles paired acronyms like AI/BI specially: treats them as one term and expands as a unit.
    """
    seen = set() if seen is None else seen

    def fix(text):
        def expand(m, ac):
            """The full term first, then the acronym in parentheses, the house rule ("Unity Catalog (UC)").
            Inside parentheses already, write the full term alone, so parentheses never nest, and leave the
            acronym unseen so its next use is spelled out."""
            depth = text[:m.start()].count("(") - text[:m.start()].count(")")
            if depth > 0:
                seen.discard(ac)
                return e(glossary[ac])
            return f"{e(glossary[ac])} ({m.group(0)})"

        def sub_pair(m):  # a paired acronym such as AI/BI is one term
            ac = m.group(1)
            if ac in seen:
                return m.group(0)
            seen.add(ac)
            before, after = text[m.start() - 1:m.start()], text[m.end():m.end() + 2]
            if before == "(" or after.startswith(" (") or ac not in glossary:
                return m.group(0)
            return expand(m, ac)
        text = ACRONYM_PAIR.sub(sub_pair, text)

        def sub(m):
            ac = m.group(1)
            after, before = text[m.end():m.end() + 2], text[m.start() - 1:m.start()]
            if before == "/" or after.startswith("/"):  # half of a paired acronym, handled above
                return m.group(0)
            if text[max(0, m.start() - 7):m.start()] == "Data + ":  # the platform's name, never spelled out
                return m.group(0)
            if ac in seen:
                return m.group(0)
            seen.add(ac)
            if after.startswith(" (") or before == "(" or ac not in glossary:
                return m.group(0)
            return expand(m, ac)
        text = ACRONYM.sub(sub, text)
        # Mixed-case glossary terms ("FinCEN", "PdM") are not all capitals, so ACRONYM never sees them.
        return MIXED.sub(sub, text) if MIXED else text

    mixed = sorted((k for k in glossary if "/" not in k and not re.fullmatch(r"[A-Z]{2,}\d*", k)
                    and re.fullmatch(r"[A-Za-z]{2,10}", k) and re.search(r"[A-Z].*[A-Z]", k)), key=len, reverse=True)
    MIXED = re.compile(r"\b(" + "|".join(map(re.escape, mixed)) + r")\b") if mixed else None

    out, pos = [], 0
    for m in NOT_TEXT.finditer(markup):
        out.append(fix(markup[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(fix(markup[pos:]))
    return "".join(out), seen



NOTES_ASIDE = re.compile(r'<aside class="notes".*?</aside>', re.DOTALL)
SPOKEN = re.compile(r'(\sdata-(?:settled-)?(?:say|caption)=")([^"]*)(")')
WHOLE = re.compile(r'(\sdata-whole-say=")([^"]*)(")')


def add_whole_say(markup, whole):
    """Put each authored whole-slide script (deck.whole_say, keyed by topic id) on its section as data-whole-say.

    With Builds off the presenter reads it in place of the build lines and the settled recap, and the .pptx notes
    use it. A topic left out reads its build lines in order, then the settled script, so nothing is lost."""
    for tid, text in (whole or {}).items():
        if not text:
            continue
        pat = re.compile(r'(<section\b[^>]*\sdata-slide-id="' + re.escape(tid) + r'"[^>]*?)(>)')
        markup, n = pat.subn(lambda m: m.group(1) + f' data-whole-say="{e(text)}"' + m.group(2), markup, count=1)
        if not n:
            print(f"warning: deck.whole_say names topic {tid!r}, which this deck does not have", file=sys.stderr)
    return markup


SECTION = re.compile(r'<section\b([^>]*)>(.*?)</section>', re.DOTALL)


def whole_say_gaps(deck_html):
    """The topic ids that have builds but no whole-slide script (data-whole-say), in deck order.

    With Builds off such a topic still reads every line (its build lines, then the settled script), but they were
    written to be heard one click at a time, so they repeat and refer back. A tool that writes stories can call this
    after build() and ask its model for the missing deck.whole_say entries."""
    gaps = []
    for m in SECTION.finditer(deck_html):
        attrs, body = m.groups()
        sid = re.search(r'\sdata-slide-id="([^"]+)"', attrs)
        if sid and 'data-b="' in body and "data-whole-say=" not in attrs:
            gaps.append(sid.group(1))
    return gaps


def expand_spoken(markup, glossary):
    """Spell out each known acronym at its first use in the spoken script and the captions, in topic order.

    expand_acronyms leaves attributes alone, and the read-aloud lines live in data-say and data-caption attributes,
    so they get their own pass with their own first uses: the presenter reads the full term the first time."""
    seen = set()
    def one(m):
        text, _ = expand_acronyms(m.group(2), glossary, seen)
        return m.group(1) + text + m.group(3)
    return SPOKEN.sub(one, markup)

def e(x):
    """Escape a value for HTML text or a double-quoted attribute."""
    return html.escape(str(x), quote=True)


def get(d, *path, default=None):
    for p in path:
        if not isinstance(d, dict) or p not in d or d[p] in (None, "", []):
            return default
        d = d[p]
    return d


def remove_long_dashes(text):
    """House style has no long dashes: a numeric range reads "to", any other em or en dash becomes a comma."""
    if not text:
        return text
    text = re.sub(r"(\d[%KkMB]?)\s*[\u2013\u2014]\s*(?=[$\u20ac\u00a3]?\d)", r"\1 to ", text)
    text = re.sub(r"\s*[\u2013\u2014]\s*", ", ", text)
    return text


def clean_story(x):
    """Every string in the story with its long dashes removed, so no builder can emit one (deck, presenter, runbook)."""
    if isinstance(x, str):
        return remove_long_dashes(x)
    if isinstance(x, list):
        return [clean_story(v) for v in x]
    if isinstance(x, dict):
        return {k: clean_story(v) for k, v in x.items()}
    return x


def safe_lowercase_first(text):
    """Lowercase the first character only if it's safe (not an acronym or product name).

    Safe to lowercase if:
    - The second character is lowercase (not an acronym like SAR or ML)
    - AND the word is not a known product/proper noun

    Known products to preserve: Genie, Unity Catalog, Lakebase, Lakeflow, etc.
    """
    if not text or len(text) < 1:
        return text

    # Don't lowercase if second character is uppercase (likely acronym like SAR, ML, AI)
    if len(text) > 1 and text[1].isupper():
        return text

    # Don't lowercase known products and proper nouns
    if text.split()[0] in ("Genie", "Unity", "Lakebase", "Lakeflow", "Databricks", "AI/BI", "UC", "SDP"):
        return text

    # Safe to lowercase the first character
    return text[0].lower() + text[1:] if text else text


def first_sentence(text, limit=110):
    """The first sentence of a spoken line, if it is short enough to sit on a card."""
    t = (text or "").strip()
    for end in (". ", "? ", "! "):
        i = t.find(end)
        if i != -1:
            t = t[:i + 1]
            break
    return t if 0 < len(t) <= limit else ""


def split_title(text):
    """A headline's lead and its accent (the last few words), unless the deck block gives both."""
    words = text.split()
    if len(words) <= 3:
        return "", text
    cut = max(1, len(words) - 3)
    return " ".join(words[:cut]), " ".join(words[cut:])


def headline(lead, accent):
    lead = (lead or "").strip()
    return (f"{e(lead)} " if lead else "") + f'<span class="g">{e(accent)}</span>'


def vx(x):
    """A card value, escaped. The last two words are joined by a no-break space, so a value never strands its last word
    on a line of its own. Each underscore, slash, and dot gets a line-break opportunity, so an identifier such as
    AUTO_SEASONAL_OVERSTOCK wraps at its underscores instead of running past its card (the template shrinks what still does not fit)."""
    words = str(x).split()
    if len(words) >= 2:
        words[-2:] = [words[-2] + "\u00a0" + words[-1]]
    return e(" ".join(words)).replace("_", "_<wbr>").replace("/", "/<wbr>").replace(".", ".<wbr>")

def node(k, v, s, extra="", cls="step node", tag="div", attrs="", s_html=None):
    """One card. `s_html` replaces the escaped `s` line when the line carries markup (a linked surface name)."""
    t = f'<{tag} class="{cls}"' + (' type="button"' if tag == "button" else "") + f" {attrs}"
    if tag == "button":
        t += ' aria-expanded="false"'
    sl = s_html if s_html is not None else e(s)
    return f'{t}>\n            <span><span class="k">{e(k)}</span><span class="v" style="text-wrap:balance">{vx(v)}</span><span class="s" style="text-wrap:balance">{sl}</span>{extra}</span>\n          </{tag}>'


def build_attrs(b, bid, caption, say, cue=None, inspect=None):
    a = f'data-b="{b}" data-build-id="{e(bid)}"'
    if inspect:
        a += f' data-inspect="{e(inspect)}"'
    a += f' data-caption="{e(caption)}" data-say="{e(say)}"'
    if cue:
        a += f' data-cue="{e(cue)}"'
    return a


def detail(panel, label, body_html):
    return (f'<div class="detail-panel" data-detail-panel="{e(panel)}" role="region" aria-label="{e(label)}" aria-hidden="true">\n'
            '          <button class="close" type="button" data-close-detail aria-label="Close detail">&times;</button>\n'
            f'          {body_html}\n        </div>')


def notes(topic, heading, text):
    return (f'<aside class="notes" data-notes-for="{e(topic)}" aria-label="Speaker notes">\n'
            f'        <h2>{e(heading)}</h2>\n        <p>{e(text)}</p>\n      </aside>')


def topic(tid, label, settled_caption, settled_say, inner, hz=None, cls="slide", settled_cue=None, active=False):
    hidden = "false" if active else "true"
    style = f' style="--hz:{hz}"' if hz else ""
    cue = f' data-settled-cue="{e(settled_cue)}"' if settled_cue else ""
    return (f'<section class="{cls}" data-slide-id="{tid}"{style} aria-label="{e(label)}" aria-hidden="{hidden}" '
            f'data-settled-caption="{e(settled_caption)}" data-settled-say="{e(settled_say)}"{cue}>\n'
            f'{inner}\n      <span class="pnum"></span>\n    </section>')


CAPTIONBAR = '      <div class="captionbar"><div class="caption" aria-live="polite"></div></div>'


def header(eyebrow, lead, accent):
    return (f'      <header class="hd">\n        <div class="eyebrow">{e(eyebrow)}</div>\n'
            f'        <h1>{headline(lead, accent)}</h1>\n      </header>')


class Deck:
    def __init__(self, story, pack):
        self.s = story
        self.d = story.get("deck") or {}
        self.mode = story.get("mode") or "demo"
        if self.mode not in MODES:
            raise SystemExit(f"mode {self.mode!r} is not one of: {', '.join(MODES)}")
        self.pov = self.mode == "pov"
        self.acts = story.get("acts") or []
        if not self.pov and not self.acts:
            raise SystemExit('a demo story needs acts, the live walkthrough; for a story with no live demo, set "mode": "pov"')
        # A POV story may leave out the vertical when no pack vertical fits the account, so no industry framing is borrowed.
        self.vertical = story.get("vertical") if self.pov else story["vertical"]
        verts = {v["vertical"]: v for v in pack["verticals"]}
        if self.vertical is not None and self.vertical not in verts:
            raise SystemExit(f"vertical {self.vertical!r} is not in positioning_data.json. "
                             f"Use one of: {', '.join(sorted(verts))}")
        self.pack_vertical = verts.get(self.vertical) or {}
        self.layers = [l["layer"] for l in pack["layers"]]
        for p in story["products"]:
            if p.get("layer") and p["layer"] not in self.layers:
                raise SystemExit(f"product {p['name']!r} has layer {p['layer']!r}; use one of: {', '.join(self.layers)}")
            if p.get("c") and p["c"] not in CS:
                raise SystemExit(f"product {p['name']!r} has c {p['c']!r}; use one of: {', '.join(CS)}")
        self.resources = {r["name"]: r for r in story.get("resources", [])}
        for item in self.acts + story["products"]:
            if item.get("resource") and item["resource"] not in self.resources:
                raise SystemExit(f"{item['name']!r} names resource {item['resource']!r}, which is not in resources: "
                                 f"{', '.join(self.resources) or 'none'}")
        self.illustrative = any(n.get("illustrative") for n in story.get("key_numbers", []))
        self.minutes = sum(a["minutes"] for a in self.acts)
        self.audience_short = story["audience"].split(":")[0].strip()
        if self.pov:
            self.eyebrow = get(self.d, "eyebrow", default=f"{self.vertical} · point of view" if self.vertical else "Point of view")
        else:
            self.eyebrow = get(self.d, "eyebrow", default=f"{self.vertical} · demo")

    def act_url(self, item):
        """The address an act or product links to: its own `url`, else its resource's, else None."""
        url = item.get("url")
        if not url and item.get("resource"):
            url = self.resources.get(item["resource"], {}).get("url")
        return url or None

    def link(self, item):
        """The act's link to the resource it uses: a new-tab link, or nothing on the deck (runbook handles "appears after build").

        The deck is client-facing, so "link appears after the build" is SA housekeeping and should not appear there.
        The runbook shows it as a placeholder for the SA to fill in later.
        """
        url = item.get("url")
        name = item.get("resource")
        if not url and name:
            url = self.resources[name].get("url")
        if not url:
            # No URL = nothing on the deck. The runbook will show the placeholder.
            return ""
        label = name or "Open"
        return f'<span class="s m"><a href="{e(url)}" target="_blank" rel="noopener">{e(label)} ↗</a></span>'

    def dd(self, *path, default=None):
        return get(self.d, *path, default=default)

    # 0. title
    def title(self):
        lead, accent = split_title(self.s["title"])
        lead = self.dd("title_lead", default=lead)
        accent = self.dd("title_accent", default=accent)
        byline = self.dd("byline", default=f"For {safe_lowercase_first(self.audience_short)}")
        if self.pov:
            sub = "A point of view, with illustrative figures" if self.illustrative else "A point of view"
            say = self.dd("title_say", default="Welcome, everyone. Thank you for the time today." + (
                " The figures you will see are illustrative." if self.illustrative else ""))
            title_note = ("Thank the room and introduce who is here. This is a point of view on how artificial intelligence (AI) "
                          "can help with one use case, built from their own published documents" + (", with illustrative figures, so say that once, here." if self.illustrative
                                                             else ".") + " Then move to the goal.")
            cap = "The point of view, who it is for" + (", and a note that the figures are illustrative." if self.illustrative else ".")
        else:
            sub = "A live demo on synthetic data" if self.illustrative else "A live demo"
            say = self.dd("title_say", default="Welcome, everyone. Thank you for the time today." + (
                " Everything you will see runs on synthetic data." if self.illustrative else ""))
            title_note = ("Thank the room and introduce who is here. The demo shows artificial intelligence (AI) at work"
                          + (" on synthetic data, so say that once, here." if self.illustrative else ".")
                          + " Then move to the goal.")
            cap = "The demo, who it is for" + (", and a note that the data is synthetic." if self.illustrative else ".")
        inner = (header(self.eyebrow, lead, accent).replace('<header class="hd">', '<header class="hd">', 1) + "\n"
                 f'      <div class="byline"><b>{e(byline)}</b><br>{e(sub)}</div>\n'
                 '      <svg class="lockup" role="img" aria-label="Databricks"><use href="#db-lockup"/></svg>\n'
                 '      <div class="brand-shapes" aria-hidden="true"><i class="tri"></i><i class="cir"></i><i class="sq"></i></div>\n'
                 f"{CAPTIONBAR}\n      " + notes("title", "Open the session", self.dd("notes", "title", default=title_note)))
        return topic("title", "Title", cap, say, inner, cls="slide title-topic active", active=True)

    # 1. the big picture: the buyer's world before any product (outside in)
    def big_picture(self):
        st, kn = self.s["story"], self.s.get("key_numbers", [])
        company = st["company"]
        name, _, rest = company.partition(",")
        defaults = {
            "system": {"k": "The system", "v": name.strip(), "s": rest.strip(), "say": f"Meet {company}."},
            "signal": {"k": "The signal", "v": kn[0]["value"] if kn else "", "s": kn[0]["label"] if kn else first_sentence(st["challenge"], 90),
                       "say": st["challenge"]},
            "stakes": {"k": "The stakes", "v": kn[1]["value"] if len(kn) > 1 else "", "s": kn[1]["label"] if len(kn) > 1 else "",
                       "say": first_sentence(st["impact"], 200) or st["impact"]},
        }
        cards = []
        for b, key in enumerate(["system", "signal", "stakes"]):
            c = {**defaults[key], **(self.dd("big_picture", key, default={}) or {})}
            # nowrap keeps the figure on one line; the template's fit pass shrinks it when it is wider than its card
            big = (' style="font-size:36px; line-height:1.1; white-space:nowrap"' if key != "system"
                   else ' style="text-wrap:balance"')
            chart = self.trend_chart(c["chart"]) if key == "signal" and isinstance(c.get("chart"), dict) else ""
            cls = "step node outcome" if key == "stakes" else ("step node source" if key == "system" else "step node")
            cards.append(f'<div class="{cls}" {build_attrs(b, "bp-" + key, c.get("caption", c["k"] + "."), c["say"])}>\n'
                         f'            <span><span class="k">{e(c["k"])}</span><span class="v"{big}>{vx(c["v"])}</span>'
                         f'<span class="s" style="text-wrap:balance">{e(c["s"])}</span>{chart}</span>\n          </div>')
        if self.pov:
            eyebrow = self.dd("big_picture", "eyebrow", default="The big picture" + (" \u00b7 illustrative figures" if self.illustrative else ""))
            bp_note = ("Open outside in: their world, the signal, and what is at stake, before any product. "
                       + ("Say once that the figures are illustrative." if self.illustrative
                          else "Every figure here is from their own documents, and the runbook lists each source."))
        else:
            eyebrow = self.dd("big_picture", "eyebrow", default="The big picture" + (" \u00b7 illustrative demo data" if self.illustrative else ""))
            bp_note = ("Open outside in: the system, the signal, and what is at stake, before any product. "
                       + ("Say once that the figures are demo data for a fictional organization, never the buyer's numbers." if self.illustrative else ""))
        lead = self.dd("big_picture", "title_lead", default="Where the story")
        accent = self.dd("big_picture", "title_accent", default="starts")
        inner = f"""{header(eyebrow, lead, accent)}
      <div class="stage">
        <div class="hero">
          {(chr(10) + "          ").join(cards)}
        </div>
      </div>
{CAPTIONBAR}
      {notes("big-picture", "Start with their world", self.dd("notes", "big-picture", default=bp_note))}"""
        return topic("big-picture", "The big picture",
                     self.dd("big_picture", "settled_caption", default="The system, the signal, and the stakes."),
                     self.dd("big_picture", "settled_say", default="That is the big picture: who they are, what changed, and what is at stake. Now the details."),
                     inner, hz=self.dd("big_picture", "hz", default="1.0"))

    def trend_chart(self, ch):
        """Two stated values and a flat band, never invented points between them."""
        frm, to, band = ch.get("from", ""), ch.get("to", ""), ch.get("band", "")
        band_svg = (f'<rect x="8" y="78" width="284" height="16" rx="4" fill="var(--line)"/>'
                    f'<text x="150" y="112" text-anchor="middle" font-size="12" fill="var(--muted)">{e(band)}</text>') if band else ""
        label = ch.get("label", "")
        return (f'<svg viewBox="0 0 300 120" width="100%" height="104" role="img" aria-label="{e(label or (frm + " to " + to))}" '
                'style="margin-top:12px; overflow:visible">'
                f'{band_svg}<line x1="24" y1="80" x2="276" y2="22" stroke="var(--accent)" stroke-width="4" stroke-linecap="round"/>'
                '<circle cx="24" cy="80" r="6" fill="var(--accent)"/><circle cx="276" cy="22" r="6" fill="var(--accent)"/>'
                f'<text x="24" y="66" text-anchor="middle" font-size="14" font-weight="700" fill="var(--ink)">{e(frm)}</text>'
                f'<text x="268" y="12" text-anchor="end" font-size="14" font-weight="700" fill="var(--ink)">{e(to)}</text>'
                '</svg>')

    # 2. intro
    def intro(self):
        goals = self.dd("intro", "goals", default=[
            {"t": "See the signal", "s": "Where it starts"},
            {"t": "Find the cause", "s": "Data and documents together"},
            {"t": "Act sooner", "s": "Before the next one"}])[:3]
        decide = self.dd("intro", "decide", default=["A first use case", "Who owns it", "A start date"])[:3]
        goal_say = self.dd("intro", "goal_say", default=self.s["decision"])
        iq = "".join(f'\n                <div class="iq"><span class="qt">{e(g["t"])}</span><span class="qs">{e(g.get("s", ""))}</span></div>' for g in goals)
        idec = "".join(f'\n                <div class="idec"><span class="ck">&#10003;</span>{e(x)}</div>' for x in decide)
        lead = self.dd("intro", "title_lead", default="Today's session,")
        accent = self.dd("intro", "title_accent", default="from signal to plan")
        products = ", ".join(p["name"] for p in self.s["products"])
        story_card = (f'<button type="button" class="iact" data-goto="story"><span class="in">4</span><span><span class="it">The story</span>'
                      f'<span class="is">{e(self.dd("intro", "demo_label", default="The details, step by step"))}</span></span><span class="ig">&#9656;</span></button>')
        if self.pov:
            path = ("We walk the story, show how it works, then pick where to start.",
                    "Here is how we will use the time. We walk through the story, show how it works and why you can trust it, then pick where to start together.")
            cards = (story_card + "\n                "
                     '<button type="button" class="iact" data-goto="one-decision"><span class="in">5&ndash;6</span><span><span class="it">How it works</span><span class="is">Four reasons to trust it</span></span><span class="ig">&#9656;</span></button>\n                '
                     '<button type="button" class="iact" data-goto="phases"><span class="in">7</span><span><span class="it">Where to start</span><span class="is">Pick a first phase</span></span><span class="ig">&#9656;</span></button>')
            intro_note = f"The use case draws on {products}. Keep names and quotes in these notes, never on a slide. The path cards jump straight to each part if the room wants to start somewhere else."
            settled = "The story, how it works, where to start, and a first step to take together."
        else:
            path = ("We walk the story, run the demo, then show how it works.",
                    "Here is how we will use the time. We walk through the story, run the demo, then show how it works and why you can trust it.")
            cards = (story_card + "\n                "
                     '<button type="button" class="iact" data-goto="live-demo"><span class="in">5</span><span><span class="it">The demo</span><span class="is">See it live</span></span><span class="ig">&#9656;</span></button>\n                '
                     '<button type="button" class="iact" data-goto="one-decision"><span class="in">6&ndash;8</span><span><span class="it">How it works</span><span class="is">Four reasons to trust it</span></span><span class="ig">&#9656;</span></button>')
            intro_note = f"The demo uses {products}. Keep names and quotes in these notes, never on a slide. The path cards jump straight to each part if the room wants to start somewhere else."
            settled = "The story, the demo, how it works, and a first step to take together."
        inner = f"""{header(self.eyebrow, lead, accent)}
      <div class="stage">
        <div class="hero">
          <div class="intro">
            <div class="step" {build_attrs(0, "goal", "The goal for today.", goal_say)}>
              <div class="icard goal">
                <span class="cap">The goal</span>{iq}
              </div>
            </div>
            <div class="step farrow" data-b="1" data-build-id="arrow-path" aria-hidden="true">&#8594;</div>
            <div class="step" {build_attrs(1, "agenda", path[0], path[1])}>
              <div class="icard path">
                <span class="cap">Today's path</span>
                {cards}
              </div>
            </div>
            <div class="step farrow" data-b="2" data-build-id="arrow-decide" aria-hidden="true">&#8594;</div>
            <div class="step" {build_attrs(2, "decide", "By the end, we would like to agree on a first step together.", self.dd("intro", "decide_say", default="By the end, we would like to agree on three things: " + ", ".join(safe_lowercase_first(x) for x in decide[:-1]) + ", and " + safe_lowercase_first(decide[-1]) + "."))}>
              <div class="icard decide">
                <span class="cap">What we decide today</span>{idec}
              </div>
            </div>
          </div>
        </div>
      </div>
{CAPTIONBAR}
      {notes("intro", "Welcome, and where today goes", self.dd("notes", "intro", default=intro_note))}"""
        return topic("intro", "Today's session", settled,
                     "That is the plan for today. Before we start, is there a part you would like to spend the most time on? We can jump straight to it.",
                     inner, hz="1.15")

    # 5. one decision, four reasons, each shown in this demo (the vertical's decision and the 4 C's in one topic)
    def one_decision(self):
        cards, panels = [], []
        for i, c in enumerate(CS):
            base = dict(CLAIMS[c])
            if c == "Choice" and self.vertical in EVIDENCE_INTACT:
                base = {**base, "s": "Evidence stays intact", "detail": [base["detail"][0], (
                    "Evidence stays intact.", "Adopt better models while governed data and validation evidence are preserved.")]}
            over = self.dd("one_decision", "claims", c, default={})
            demo = self.dd("four_cs", c, default={})
            prods = [p for p in self.s["products"] if p.get("c") == c]
            names = [p["name"] for p in prods]
            v = over.get("v") or demo.get("v") or base["v"]  # the story's own claim wins over the default
            s_ = demo.get("s") or (", ".join(names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "") if names else over.get("s", base["s"]))
            # When the story says where the demo showed this need, speak and show only that: the generic claims
            # (for Cost, "spend is tracked by program") would claim more than the demo did.
            ordinal = ["First", "Second", "Third", "And fourth"][i]
            evidenced = bool(demo.get("detail"))
            say = over.get("say") or demo.get("say") or (
                f"{ordinal}, {c.lower()}. {demo['detail']}" if evidenced else base["say"])
            det = over.get("detail") or ([] if evidenced else [list(x) for x in base["detail"][:3]])
            # Only add "In the demo" if there's actual demo mapping (four_cs detail or product shows)
            shows = demo.get("detail") or " ".join(p["shows"] for p in prods if p.get("shows"))
            where = "In this use case." if self.pov else "In the demo."
            body = " ".join(f"<b>{e(x)}</b> {e(y)}" for x, y in det) + (f" <b>{where}</b> {e(shows)}" if shows else "")
            cls = "step node outcome explore-target" if c == "Choice" else "step node explore-target"
            cards.append(node(c, v, s_, tag="button", cls=cls,
                              attrs=build_attrs(i + 1, c.lower(), f"{c}: {safe_lowercase_first(v)}.", say, inspect=c.lower())))
            panels.append(detail(c.lower(), f"{c} detail", body))
        q = (self.s.get("discovery") or ["Which of these decisions takes your teams the longest today?"])[0]
        pv = self.pack_vertical
        uc = any("Unity Catalog" in p["name"] for p in self.s["products"])
        lakebase = any("Lakebase" in p["name"] for p in self.s["products"])
        governed = ((" The use case's tables, models, and documents are governed in Unity Catalog."
                     + (" The app's working tables in Lakebase keep their own Postgres roles, so describe access in those two parts."
                        if lakebase else " Access is set in one place.")) if uc else "")
        pov_note = ((f"This is the one decision, four reasons for confidence slide for {self.vertical}, "
                     "with the 4 C's frame: Context, Control, Cost, Choice. A card names where this use case meets that need. "
                     f"The positioning pack frames the {self.vertical} decision as: {pv['one_decision']} "
                     if self.vertical else
                     "This is the one decision, four reasons for confidence slide, with the 4 C's "
                     "frame: Context, Control, Cost, Choice. A card names where this use case meets that need. ")
                    + "State each need as an industry need, never as a gap in their systems, and keep cost claims to what this "
                    "use case does. Do not add numbers here." + governed)
        default_note = pov_note if self.pov else (f"This is the one decision, four reasons for confidence slide for {self.vertical}, "
                        "with the 4 C's frame: Context, Control, Cost, Choice. A card names where the demo showed that need, when it did. "
                        f"The positioning pack frames the {self.vertical} decision as: {pv['one_decision']} State each need as an industry need, never as a gap "
                        "in their systems, and keep cost claims to what the demo showed. Do not add numbers here."
                        # Lakebase tables keep Postgres roles beside Unity Catalog, so "one place" is only true without them
                        # (https://docs.databricks.com/aws/en/oltp/projects/register-uc).
                        + ((" The demo's tables, model, and documents are governed in Unity Catalog."
                            + (" The app's working tables in Lakebase keep their own Postgres roles, so describe access in those two parts."
                               if lakebase else " Access is set in one place.")) if uc else ""))
        one_dec_lead = self.dd("one_decision", "title_lead", default="Four reasons")
        one_dec_accent = self.dd("one_decision", "title_accent", default="for confidence")
        one_dec_eyebrow = self.dd("one_decision", "eyebrow", default=(
            "How it works \u00b7 one decision" if self.vertical is None else f"How it works \u00b7 one {self.vertical} decision"))
        inner = f"""{header(one_dec_eyebrow, one_dec_lead, one_dec_accent)}
      <div class="stage">
        <div class="decision-wrap">
          <div class="step qbar" {build_attrs(0, "decision", "The decision this use case supports." if self.pov else "The decision this demo supports.", self.s["decision"])}>
            <span class="qk">The decision</span>
            <span class="qq">{e(self.s["decision"])}</span>
          </div>
          <div class="c4row">
            {(chr(10) + "            ").join(cards)}
          </div>
        </div>
        {(chr(10) + "        ").join(panels)}
      </div>
      <div class="discovery one">
        <div class="callout worth-confirming"><span class="lbl">Worth confirming</span><span class="q">{e(q)}</span></div>
      </div>
{CAPTIONBAR}
      {notes("one-decision", "Anchor on their decision, then the four needs", self.dd("notes", "one-decision", default=default_note))}"""
        shown = [c for c in CS if self.dd("four_cs", c, default={}) or any(p.get("c") == c for p in self.s["products"])]
        if self.pov:
            cap = "One decision, and four reasons to trust AI with it."
            say = "So that is the decision, and four reasons you can trust artificial intelligence (AI) to help with it. "
        elif len(shown) == len(CS):
            cap = "One decision, and four reasons to trust AI with it, each shown in the demo."
            say = "So that is the decision, and four reasons you can trust artificial intelligence (AI) to help with it, each one shown in the demo. "
        else:
            cap = f"One decision, and four reasons to trust AI with it; the demo shows {len(shown)} of them."
            say = (f"So that is the decision, and four reasons you can trust artificial intelligence (AI) to help with it. "
                   f"The demo shows {len(shown)} of them: {', '.join(shown[:-1]) + ' and ' + shown[-1] if len(shown) > 1 else (shown[0] if shown else 'none yet')}. ")
        return topic("one-decision", "One decision, four reasons for confidence", cap, say + q,
                     inner, hz="0.95", settled_cue=("Select any of the four cards to open its claims and where this use case meets it."
                                                    if self.pov else "Select any of the four cards to open its claims and where the demo showed it."))

    # 3. story: the demo's own headline, the arc in the story's words, and the key numbers as evidence cards
    def story(self):
        st, kn = self.s["story"], self.s.get("key_numbers", [])[:5]
        surfaces = []
        for a in self.acts:
            if a["surface"] not in surfaces:
                surfaces.append(a["surface"])
        if self.pov:  # no acts, so the journey card names the products the use case draws on
            surfaces = [p["name"] for p in self.s["products"]]
        first = kn[0] if kn else None
        sig = {"k": "The challenge", "v": first["value"] if first else "The signal",
               "s": first["label"] if first else first_sentence(st["challenge"], 60),
               "say": f"Meet {st['company']}. {st['challenge']}"}
        jour = {"k": "The journey", "v": f"{len(st['journey'])} steps" if len(st["journey"]) > 1 else ("In this use case" if self.pov else "In the demo"),
                "s": ", ".join(surfaces[:3]), "say": " ".join(st["journey"])}
        plan = {"k": "The resolution", "v": "The plan", "s": first_sentence(st["impact"], 60), "say": st["resolution"]}
        sig.update(self.dd("story", "signal", default={}))
        jour.update(self.dd("story", "journey", default={}))
        plan.update(self.dd("story", "plan", default={}))
        sig_html = node(sig["k"], sig["v"], sig["s"], cls="step node source",
                        attrs=build_attrs(0, "challenge", sig.get("caption", "The challenge."), sig["say"]))
        jour_html = node(jour["k"], jour["v"], jour["s"], cls="step node",
                         attrs=build_attrs(1, "journey", jour.get("caption", "The journey."), jour["say"]))
        plan_html = node(plan["k"], plan["v"], plan["s"], cls="step node outcome",
                         attrs=build_attrs(2, "resolution", plan.get("caption", "The resolution."), plan["say"]))
        evidence = ""
        if kn:
            tag = "Demo data" if self.illustrative else "From the demo"
            def tag_for(n):  # a POV figure names its own source, so it can be checked
                if not self.pov:
                    return tag
                return n.get("source") or ("Illustrative" if n.get("illustrative") else "From their documents")
            cards = "".join(
                f'\n              <div class="node" style="min-height:96px; padding:16px 14px"><span><span class="k" style="text-wrap:balance">{e(n["label"])}</span>'
                f'<span class="v" style="font-size:20px; text-wrap:balance">{vx(n["value"])}</span><span class="s m">{e(tag_for(n))}</span></span></div>' for n in kn)
            say = self.dd("story", "evidence_say", default="The numbers behind it: " + "; ".join(
                f"{safe_lowercase_first(n['label'])}, {n['value']}" for n in kn) + ".")
            evidence = (f'\n          <div class="step" {build_attrs(3, "evidence", "The numbers behind the story.", say)}>'
                        f'\n            <div class="c4row" style="grid-template-columns:repeat({len(kn)},minmax(0,1fr)); gap:14px">{cards}'
                        '\n            </div>\n          </div>')
        cards = self.dd("story", "cards", default=[])
        if cards:  # the details as the demo tells them, left to right: cause, people, plan, write-back, outcome
            cards = cards[:5]
            nodes = [node(c.get("k", ""), c.get("v", ""), c.get("s", ""), cls="step node outcome" if i == len(cards) - 1 else "step node",
                          attrs=build_attrs(i, f"detail-{i + 1}", c.get("caption", f"{c.get('k', '')}: {c.get('v', '')}."), c.get("say", c.get("s", ""))))
                     for i, c in enumerate(cards)]
            row = '<div class="hero flow">\n            ' + "\n            ".join(nodes) + "\n          </div>"
        headline_text = self.dd("headline")
        lead, accent = split_title(headline_text) if headline_text else ("One team,", "one decision")
        lead = self.dd("story", "title_lead", default=lead)
        accent = self.dd("story", "title_accent", default=accent)
        if self.pov:
            eyebrow = self.dd("story", "eyebrow", default="Their story" + (" \u00b7 illustrative figures" if self.illustrative else ""))
            story_note = (("Say once that the figures are illustrative. " if self.illustrative
                           else "Each figure is from their own documents, and the runbook lists its source. ")
                          + "Keep to what they have said publicly. Then move to the four reasons.")
            story_label, story_cap, story_say = ("Their story", "Their story: the challenge, the journey, and the resolution.",
                                                 f"That is the story. {st['impact']}")
            story_heading = "Tell their story in one breath"
        else:
            eyebrow = self.dd("story", "eyebrow", default="Illustrative demo data \u00b7 fictional company" if self.illustrative else "The demo story")
            story_note = (("Say once that the company is fictional and the data is synthetic, and that the evidence cards are demo data. " if self.illustrative else "")
                          + "Never present these as the buyer's numbers. Then switch to the workspace.")
            story_label, story_cap, story_say = ("The demo story", "The demo story: the challenge, the journey, and the resolution.",
                                                 f"That is the story we are about to see live. {st['impact']}")
            story_heading = "Set up the demo in one breath"
        body = row if cards else f"""<div class="hero" style="zoom:1; max-width:none">
            {sig_html}
            {jour_html}
            {plan_html}
          </div>{evidence}"""
        inner = f"""{header(eyebrow, lead, accent)}
      <div class="stage">
        <div class="decision-wrap">
          {body}
        </div>
      </div>
{CAPTIONBAR}
      {notes("story", story_heading, self.dd("notes", "story", default=story_note))}"""
        return topic("story", story_label,
                     self.dd("story", "settled_caption", default=story_cap),
                     self.dd("story", "settled_say", default=story_say),
                     inner, hz=self.dd("story", "hz", default="0.95"))

    # 4. live demo
    def live_demo(self):
        acts = self.acts
        over = self.dd("live_demo", "acts", default=[])
        n = len(acts)
        cols = n if n <= 5 else math.ceil(n / 2)
        cls = "grid5" if cols == 5 else "grid4"
        style = "" if cols in (4, 5) and n <= 5 else f' style="grid-template-columns:repeat({cols},minmax(0,1fr))"'
        node_style = ' style="min-height:150px; padding-top:30px"' if n > 5 else ""
        nodes = []
        for i, a in enumerate(acts):
            o = over[i] if i < len(over) and isinstance(over[i], dict) else {}
            v, s = o.get("v", a["name"]), o.get("s", a["surface"])
            shows = a.get("shows") or o.get("shows") or first_sentence(a.get("say"))
            num = a.get("number") or o.get("number")
            # More than five acts would crowd the cards (a projector reads about four short lines a card), so a dense
            # topic shows the act, its name, its surface, and one number. The surface itself is the link, and the
            # proof line moves into the spoken script.
            dense = n > 5
            extra = f'<span class="s m">{e(shows)}</span>' if shows and not dense else ""
            # the act's number once: skip the chip when the on-screen line already states it
            if isinstance(num, dict) and num.get("value") and (dense or str(num["value"]) not in (shows or "")):
                extra += f'<span class="s m"><b>{e(num["value"])}</b> {e(num.get("label", ""))}</span>'
            url = self.act_url(a)
            s_html = (f'<a href="{e(url)}" target="_blank" rel="noopener">{e(s)} &#8599;</a>' if url else None) if dense else None
            if not dense:
                extra += self.link(a)

            say_default = f"Act {i + 1}: {safe_lowercase_first(a['name'])}, in the {a['surface']}."
            if dense and shows:
                say_default += " " + shows.rstrip(".") + "."
            say = o.get("say", say_default)
            cue = o.get("cue", f"In the demo, open the {a['surface']}.")
            ncls = "step node outcome" if i == n - 1 else "step node"
            attrs = build_attrs(i, f"act-{i + 1}", f"Act {i + 1}: {a['name']}.", say, cue=cue) + node_style
            nodes.append(node(f"Act {i + 1}", v, s, extra=extra, cls=ncls, attrs=attrs, s_html=s_html))
        mins = f"{self.minutes:g}"
        live_demo_lead = self.dd("live_demo", "title_lead", default="What you")
        live_demo_accent = self.dd("live_demo", "title_accent", default="will see")
        eyebrow = self.dd("live_demo", "eyebrow", default="The live demo" + (" \u00b7 demo data" if self.illustrative else ""))
        inner = f"""{header(eyebrow, live_demo_lead, live_demo_accent)}
      <div class="stage">
        <div class="hero {cls} noarrow"{style}>
          {(chr(10) + "          ").join(nodes)}
        </div>
      </div>
{CAPTIONBAR}
      {notes("live-demo", "Preview the acts, then go live", self.dd("notes", "live-demo", default="Keep this short. The runbook carries each act's exact question and spoken line. If time is tight, drop the act that recaps and say it in one sentence."))}"""
        return topic("live-demo", "What you will see",
                     f"{n} short acts, all on the same governed data.",
                     f"Those are the {n} acts, about {mins} minutes, all on the same governed data. Let us switch to the workspace and see them live.",
                     inner, hz="0.9" if n > 5 else "0.95", settled_cue="Switch to the workspace. The runbook lists every link in order.")

    # 6. platform
    def platform(self):
        by_layer = {}
        for p in self.s["products"]:
            if p.get("layer"):
                r = self.resources.get(p.get("resource") or "", {})
                # Prefer optional docs link, then resource URL, then product URL
                url = p.get("docs") or p.get("url") or r.get("url")
                label = (f'<a href="{e(url)}" target="_blank" rel="noopener">{e(p["name"])}</a>' if url else e(p["name"]))
                by_layer.setdefault(p["layer"], []).append(label)
        groups = []
        for b, (bid, layers, cap, say) in enumerate(LAYER_GROUPS):
            rows = []
            for l in layers:
                used = l in by_layer
                if used:
                    lp = " &middot; ".join(by_layer[l])
                elif l in LAYER_DOCS:
                    lp = f'<a href="{e(LAYER_DOCS[l])}" target="_blank" rel="noopener">{e(LAYER_SHORT.get(l, ""))}</a>'
                else:
                    lp = e(LAYER_SHORT.get(l, ""))
                rows.append(f'<div class="layer {"used" if used else "quiet"}"><span class="ln">{e(l)}</span><span class="lp">{lp}</span></div>')
            groups.append(f'<div class="step lgroup" {build_attrs(b, bid, cap, say)}>\n            '
                          + "\n            ".join(rows) + "\n          </div>")
        plat_lead = self.dd("platform", "title_lead", default="One platform,")
        plat_accent = self.dd("platform", "title_accent", default="built up in layers")
        inner = f"""{header("How it works · bottom up", plat_lead, plat_accent)}
      <div class="stage">
        <div class="stack">
          {(chr(10) + "          ").join(groups)}
        </div>
      </div>
{CAPTIONBAR}
      {notes("platform", "Place the use case in the whole platform" if self.pov else "Place the demo in the whole platform", self.dd("notes", "platform", default="These are the positioning pack's layer names for the Databricks Data + AI Platform. Several products differ in release status, so describe what each does on screen and check its status in the docs before the call."))}"""
        used = "this use case uses" if self.pov else "this demo used"
        return topic("platform", "The platform underneath",
                     f"The layers {used} are lit. The rest are there when you need them.",
                     f"Here is the whole platform. The layers {used} are lit, and the rest are there when you need them.",
                     inner, hz="1.1")

    # 7. three phases, a simulate
    def phases(self):
        hls = self.vertical in HLS
        sim, buttons = {}, []
        for i, (key, label, hls_label, uses, measure) in enumerate(PHASES):
            o = self.dd("phases", key, default={})
            v = o.get("v", hls_label if hls else label)
            sim[key] = {"v": v, "s": o.get("s", uses), "m": o.get("m", measure)}
            buttons.append(f'<button type="button" data-simulate="phase" data-simulate-value="{key}" aria-pressed="{"true" if i == 0 else "false"}">{e(v.lower())}</button>')
        first = sim["augment"]
        names = [sim[k]["v"].lower() for k, *_ in PHASES]
        q = self.dd("phases", "question", default="Which phase would help your team most first: productivity, automation, or a new service?")
        pv = self.pack_vertical
        foundation_say = ("Whichever you pick, it runs on the same governed data." if self.pov
                          else "Whichever you pick, it runs on the same governed data you just saw.")
        if self.vertical:
            phases_note = f"The phases and the {self.vertical} framing come from the positioning pack. Keep any estimate of value off the slide, and size it only with their own published figures."
        else:
            phases_note = "The phases come from the positioning pack. Keep any estimate of value off the slide, and size it only with their own published figures."
        phases_lead = self.dd("phases", "title_lead", default="Pick a phase,")
        phases_accent = self.dd("phases", "title_accent", default="see where it leads")
        inner = f"""{header("Where to start · three phases", phases_lead, phases_accent)}
      <div class="stage">
        <div class="hero">
          {node("Your choice", "A starting phase", ", ".join(x[:1].upper() + x[1:] for x in names[:2]) + ", or " + names[2], attrs=build_attrs(0, "phase-input", "The input: the phase your team wants to start with.", "Start with one choice: which phase your team wants to begin with."))}
          {node("Same foundation", "Governed data", "One platform", attrs=build_attrs(1, "phase-foundation", "The same governed data serves every phase.", foundation_say))}
          <div class="step node outcome" {build_attrs(2, "phase-output", "Then change the phase and see its use cases and the measure it moves.", "And each phase comes with its own use cases, and the measure it moves.")} data-sim-output="phase" data-sim-default="augment" data-sim-map="{e(json.dumps(sim))}">
            <span><span class="k">Where it leads</span><span class="v" data-sim-field="v">{vx(first["v"])}</span><span class="s" data-sim-field="s">{e(first["s"])}</span><span class="s m" data-sim-field="m">{e(first["m"])}</span></span>
          </div>
        </div>
        <div class="sim-controls" role="group" aria-label="Choose a phase">
          <span class="sim-label">Phase</span>
          {(chr(10) + "          ").join(buttons)}
        </div>
      </div>
      <div class="discovery one">
        <div class="callout worth-confirming"><span class="lbl">Worth confirming</span><span class="q">{e(q)}</span></div>
      </div>
{CAPTIONBAR}
      {notes("phases", "Let them choose where to start", self.dd("notes", "phases", default=phases_note))}"""
        return topic("phases", "Where to start",
                     "Pick a phase to see where teams start. Kept illustrative.",
                     f"The journey runs in three phases: {names[0]}, {names[1]}, and then {names[2]}. {q}",
                     inner, hz="1.25", settled_cue="Choose a phase on the slide to change it.")

    # 8. close
    def close(self):
        nv = self.dd("close", "next_v", default="Next step")
        ns = self.dd("close", "next_s", default="Agreed together")
        close_lead = self.dd("close", "title_lead", default="Start with")
        close_accent = self.dd("close", "title_accent", default="one use case")
        # Ensure next_step script is a full sentence starting with capital letter
        next_step_script = self.s["next_step"]
        # Make sure it starts with capital letter
        if next_step_script and not next_step_script[0].isupper():
            # Only uppercase if second char is lowercase (not an acronym)
            if len(next_step_script) > 1 and next_step_script[1].islower():
                next_step_script = next_step_script[0].upper() + next_step_script[1:]
        inner = f"""{header("Close · next step", close_lead, close_accent)}
      <div class="stage">
        <div class="hero">
          {node("Decision", "One use case", "Chosen together", attrs=build_attrs(0, "decision-close", "The decision: which use case to start with.", "First, the decision: which use case to start with."))}
          {node("Owner", "Your lead", "With our team", attrs=build_attrs(1, "owner", "The owner: who carries it on your side.", "Next, who carries it forward on your side."))}
          {node("Next step", nv, ns, cls="step node outcome", attrs=build_attrs(2, "next-step", f"The next step: {nv[:1].lower() + nv[1:]}.", next_step_script))}
        </div>
      </div>
{CAPTIONBAR}
      {notes("close", "Close on a bounded step", self.dd("notes", "close", default="Recap what the room said in the discovery moments. Name the owner and a date before you leave. The next step is a discovery and assessment step, so do not imply a production commitment. " + ("People keep every decision the use case supports." if self.pov else "People keep every decision the agent supports.") + " Finish early."))}"""
        return topic("close", "Close on the next step",
                     "One use case, an owner, and a date for the next step.",
                     f"So here is what we propose: one use case, an owner on your side, and a date for the next step. {self.s['next_step']} Does that work for you?",
                     inner, hz="1.1")

    # 9. end
    def end(self):
        inner = ('      <svg class="lockup" role="img" aria-label="Databricks"><use href="#db-lockup"/></svg>\n'
                 '      <div class="legal">&copy;2026 Databricks, Inc. All rights reserved.</div>\n'
                 f"{CAPTIONBAR}\n      " + notes("end", "Thank the room", "Thank everyone for the time. Leave this on screen while questions finish."))
        return topic("end", "Databricks", "Thank you.", "Thank you, everyone.", inner, cls="slide end-topic")

    def topics(self):
        # The big picture first, then the details, then how it works (outside in)
        live = [] if self.pov else [self.live_demo()]
        return [self.title(), self.big_picture(), self.intro(), self.story(), *live,
                self.one_decision(), self.platform(), self.phases(), self.close(), self.end()]


# tellr:platform_docs
# Tellr's local patch (scripts/html_it_kit_patches/platform_docs.py): each name in a quiet platform row links to its
# own docs page. NAME_DOCS is cloud -> {name -> URL}, filled by Tellr from its docs registry; empty, as here, every
# AWS deck is html-it's own.
NAME_DOCS = {}
# Each quiet row's names and the text between them, in order. Joined, each is exactly LAYER_SHORT's string.
QUIET_NAMES = {
    "Open infrastructure": ("Delta Lake", " and ", "Apache Iceberg"),
    "Agentic data": ("Lakeflow", " · ", "Lakehouse", " · ", "Lakebase"),
    "Unified governance": ("Unity Catalog",),
    "Enterprise context": ("Genie Ontology",),
    "Agentic work": ("Genie", " · ", "AI/BI dashboards"),
    "Agentic development": ("Agent Bricks",),
    "Agentic apps": ("Databricks Apps",),
}
_html_it_platform = Deck.platform


def _quiet_row(layer, lp):
    return f'<div class="layer quiet"><span class="ln">{e(layer)}</span><span class="lp">{lp}</span></div>'


def _link(url, name):
    return f'<a href="{e(url)}" target="_blank" rel="noopener">{e(name)}</a>' if url else e(name)


def _platform_with_name_docs(self):
    out = _html_it_platform(self)
    cloud = (self.s.get("deck") or {}).get("docs_cloud") or "aws"
    docs = (NAME_DOCS.get(cloud) if isinstance(cloud, str) else None) or {}
    for layer, parts in QUIET_NAMES.items():
        short = LAYER_SHORT.get(layer, "")
        if "".join(parts) != short:
            continue  # html-it renamed this row: it keeps its own text
        if not any(docs.get(n) for n in parts[::2]) and cloud == "aws":
            continue  # html-it's own row, its LAYER_DOCS link included
        theirs = _link(LAYER_DOCS.get(layer), short)
        mine = "".join(e(p) if i % 2 else _link(docs.get(p), p) for i, p in enumerate(parts))
        out = out.replace(_quiet_row(layer, theirs), _quiet_row(layer, mine), 1)
    return out


Deck.platform = _platform_with_name_docs


def shell():
    """The worked example's text before the first topic and after the last one, unchanged."""
    s = EXAMPLE.read_text(encoding="utf-8")
    a = s.index(FIRST_TOPIC)
    z = s.index("</section>", s.index('data-slide-id="end"')) + len("</section>")
    return s[:a], s[z:]


def generate_rail(topics_html):
    """Generate rail buttons from the topics' aria-labels."""
    import re
    topic_pattern = r'<section[^>]*aria-label="([^"]*)"[^>]*>'
    labels = [html.unescape(x) for x in re.findall(topic_pattern, topics_html)]  # aria-labels arrive escaped once

    buttons = []
    for i, label in enumerate(labels):
        if i == 0:
            # First button (Title) has no number
            buttons.append(f'    <button type="button" data-topic="{i}" aria-current="true"><span class="rl">{e(label)}</span></button>')
        else:
            # Other buttons have a number
            buttons.append(f'    <button type="button" data-topic="{i}"><span class="rl"><span class="n">{i + 1}</span>{e(label)}</span></button>')

    return '  <nav class="rail" id="rail" aria-label="Topics">\n' + '\n'.join(buttons) + '\n  </nav>'


def glossary_for(story):
    return {**GLOSSARY, **((story.get("deck") or {}).get("glossary") or {})}


def build(story, notes_name):
    story = clean_story(story)
    pack = json.loads(POSITIONING.read_text(encoding="utf-8"))
    head, tail = shell()
    glossary = glossary_for(story)
    # The tab title has its own first use, so the first acronym the audience sees on a slide is spelled out too.
    kind = "point of view" if story.get("mode") == "pov" else "demo deck"
    title, _ = expand_acronyms(f"<title>{e(story['title'])} &middot; {kind}</title>", glossary)
    a, z = head.index("<title>"), head.index("</title>") + len("</title>")
    _, seen = expand_acronyms(head[z:], {})  # the shell's own text (toolbar, print menu) counts as earlier use
    head = head[:a] + title + head[z:]
    head = head.replace('data-notes-url="DEMO_DECK_presenter.html"', f'data-notes-url="{e(notes_name)}"', 1)
    # Style switches: a few named looks the story can turn off, so an edit never has to touch the HTML.
    style = (story.get("deck") or {}).get("style") or {}
    if style.get("shimmer") is False:   # the headline accent stays Lava, without the moving shine
        head = head.replace('<html lang="en" data-theme="warm">', '<html lang="en" data-theme="warm" class="no-shimmer">', 1)
    topics = "\n\n    ".join(Deck(story, pack).topics())
    topics = add_whole_say(topics, (story.get("deck") or {}).get("whole_say"))
    # Speaker notes are a separate reading (the Notes toggle, the presenter view, the .pptx notes), so they take their
    # own first uses. Otherwise a hidden note uses an acronym first and the audience sees it bare on a later slide.
    asides = NOTES_ASIDE.findall(topics)
    topics = NOTES_ASIDE.sub("\x00NOTES\x00", topics)
    topics, _ = expand_acronyms(topics, glossary, seen)
    notes_seen = set()
    for a in asides:
        topics = topics.replace("\x00NOTES\x00", expand_acronyms(a, glossary, notes_seen)[0], 1)
    topics = expand_spoken(topics, glossary)
    # the whole-slide script is its own reading (Builds off), so it spells out each acronym at its own first use
    whole_seen = set()
    topics = WHOLE.sub(lambda m: m.group(1) + expand_acronyms(m.group(2), glossary, whole_seen)[0] + m.group(3), topics)

    # Generate and replace the rail from the actual topics
    import re
    rail_pattern = r'  <nav class="rail"[^>]*id="rail"[^>]*aria-label="[^"]*">.*?</nav>'
    generated_rail = generate_rail(topics)
    head = re.sub(rail_pattern, generated_rail, head, count=1, flags=re.DOTALL)
    tail = re.sub(rail_pattern, generated_rail, tail, count=1, flags=re.DOTALL)  # the example keeps its rail after the topics

    return head + topics + tail


# tellr:builds_level
# Tellr's local patch (scripts/html_it_kit_patches/builds_level.py): builds Medium, On and Off, by the story's
# deck.builds = {"level": "medium" | "on" | "off", "topics": [...]}. html-it's own deck is the On deck.
BUILDS_LEVELS = ("medium", "on", "off")
BUILDS_NEVER = ("title", "intro", "phases", "close", "end")
BUILDS_FALLBACK = ("big-picture", "story")
BUILDS_MAX_TOPICS = 2
BUILDS_MAX_STEPS = 2
BUILDS_TURN_TOPICS = ("big-picture", "story", "live-demo")


def builds_choice(value, ids, built):
    """(level, topics, notes) for a story's deck.builds *value*, the deck's topic *ids* and the set *built* of ids
    that have builds in the On deck. Never raises. Notes (Medium only): ("level",), ("unknown", entry),
    ("never", id), ("no-builds", id), ("cap", kept, count), ("fallback", topics)."""
    good = isinstance(value, dict) and isinstance(value.get("level"), str) and value["level"] in BUILDS_LEVELS
    level = value["level"] if good else "medium"
    notes = []
    if value is not None and not good:
        notes.append(("level",))
    listed = value.get("topics") if isinstance(value, dict) else None
    listed = listed if isinstance(listed, list) else []
    valid = []
    for entry in listed:
        if not isinstance(entry, str) or entry not in ids:
            notes.append(("unknown", entry))
        elif entry in BUILDS_NEVER:
            notes.append(("never", entry))
        elif entry not in built:
            notes.append(("no-builds", entry))
        elif entry not in valid:
            valid.append(entry)
    topics = valid[:BUILDS_MAX_TOPICS]
    if len(valid) > BUILDS_MAX_TOPICS:
        notes.append(("cap", list(topics), len(valid)))
    if not topics:
        topics = [t for t in BUILDS_FALLBACK if t in built]
        if listed:
            notes.append(("fallback", list(topics)))
    return level, topics, (notes if level == "medium" else [])


# A general deck's Medium (decision 10): every topic that passes the diagram test and has builds in the On deck builds
# with every declared step; no topic cap and no step merge. Title, section, end and map topics never build.
GENERAL_BUILDS_NEVER_KINDS = ("title", "section", "end", "map")


def general_builds_choice(value, ids, built, kinds, *, diagrams):
    """builds_choice for a general deck: (level, topics, notes) for deck.builds *value*, the deck's topic *ids*, the
    set *built* of ids with builds in the On deck, *kinds* ({id: kind}) and the *diagrams* ids (the topics that pass
    the diagram test). Never raises. topics is every id in *ids* order that is in *diagrams* and *built* and is not a
    GENERAL_BUILDS_NEVER_KINDS kind, with no cap; deck.builds.topics never chooses. Notes (Medium only): ("level",)
    and ("unknown", entry) for an entry that is not a topic id."""
    good = isinstance(value, dict) and isinstance(value.get("level"), str) and value["level"] in BUILDS_LEVELS
    level = value["level"] if good else "medium"
    notes = []
    if value is not None and not good:
        notes.append(("level",))
    kinds = kinds if isinstance(kinds, dict) else {}
    diagrams = set(diagrams or ())
    listed = value.get("topics") if isinstance(value, dict) else None
    listed = listed if isinstance(listed, list) else []
    for entry in listed:
        if not isinstance(entry, str) or entry not in ids:
            notes.append(("unknown", entry))
    topics = [t for t in dict.fromkeys(ids)
              if t in diagrams and t in built and kinds.get(t) not in GENERAL_BUILDS_NEVER_KINDS]
    return level, topics, (notes if level == "medium" else [])


_BUILDS_SECTION = re.compile(r"<section\b([^>]*)>(.*?)</section>", re.S)
_BUILDS_STEP_TAG = re.compile(r"<[a-zA-Z][^>]*>")
_BUILDS_B = re.compile(r'\sdata-b="(\d+)"')
_BUILDS_SAID = ("data-say", "data-caption", "data-cue")


def _builds_attr(tag, name):
    m = re.search(r'\s' + re.escape(name) + r'="([^"]*)"', tag)
    return m.group(1) if m else None


def _builds_set(tag, name, value):
    return re.sub(r'(\s' + re.escape(name) + r'=)"[^"]*"', lambda m: m.group(1) + '"' + value + '"', tag, count=1)


def _builds_drop(tag, name):
    return re.sub(r'\s' + re.escape(name) + r'="[^"]*"', "", tag, count=1)


def _builds_whole(section):
    """The section with every data-b removed and its settled script set to its whole-slide script, when it has one."""
    opening = section[:section.index(">") + 1]
    whole = _builds_attr(opening, "data-whole-say")
    if whole is not None and _builds_attr(opening, "data-settled-say") is not None:
        section = _builds_set(opening, "data-settled-say", whole) + section[len(opening):]
    return _BUILDS_B.sub("", section)


def _builds_merged(sid, section):
    """The section with its builds merged to exactly two, when it has more than BUILDS_MAX_STEPS."""
    tags = [(m, _BUILDS_B.search(m.group(0))) for m in _BUILDS_STEP_TAG.finditer(section)]
    tags = [(m, int(b.group(1))) for m, b in tags if b]
    count = max((b for _, b in tags), default=-1) + 1
    if count <= BUILDS_MAX_STEPS:
        return section
    split = count - 1
    if sid not in BUILDS_TURN_TOPICS:
        split = 1
    else:
        for m, b in tags:
            if "outcome" in (_builds_attr(m.group(0), "class") or "").split():
                if 1 <= b <= count - 1:
                    split = b
                break
    new_b = [0 if b < split else 1 for _, b in tags]
    out, last = [], 0
    for i, (m, b) in enumerate(tags):
        tag = _builds_set(m.group(0), "data-b", str(new_b[i]))
        group = [j for j in range(len(tags)) if new_b[j] == new_b[i]]
        if len({tags[j][1] for j in group}) > 1:
            ordered = sorted(group, key=lambda j: (tags[j][1], j))
            for name in _BUILDS_SAID:
                carriers = [j for j in group if _builds_attr(tags[j][0].group(0), name) is not None]
                if i in carriers:
                    if i == carriers[0]:
                        values = dict.fromkeys(_builds_attr(tags[j][0].group(0), name) for j in ordered
                                               if _builds_attr(tags[j][0].group(0), name) is not None)
                        tag = _builds_set(tag, name, " ".join(values))
                    else:
                        tag = _builds_drop(tag, name)
        out.append(section[last:m.start()] + tag)
        last = m.end()
    return "".join(out) + section[last:]


_html_it_build = build


def build(story, notes_name):
    on = _html_it_build(story, notes_name)
    sections = []
    for m in _BUILDS_SECTION.finditer(on):
        sid = re.search(r'\sdata-slide-id="([^"]*)"', m.group(1))
        if sid:
            sections.append((m, sid.group(1)))
    ids = [sid for _, sid in sections]
    built = {sid for m, sid in sections if _BUILDS_B.search(m.group(2))}
    value = (story.get("deck") or {}).get("builds") if isinstance(story.get("deck"), dict) else None
    level, topics, _ = builds_choice(value, ids, built)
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


def general_levels(story, on, diagrams):
    """A general story's On deck *on* at its deck.builds level, with general_builds_choice over the *diagrams* ids and
    the kinds of the general patch's general_kinds_and_agenda (called by name at run time). At Medium a chosen topic
    keeps every build; every other built topic is whole (_builds_whole). Then <body> names the level."""
    sections = []
    for m in _BUILDS_SECTION.finditer(on):
        sid = re.search(r'\sdata-slide-id="([^"]*)"', m.group(1))
        if sid:
            sections.append((m, sid.group(1)))
    ids = [sid for _, sid in sections]
    built = {sid for m, sid in sections if _BUILDS_B.search(m.group(2))}
    kinds, _ = general_kinds_and_agenda(on)
    value = (story.get("deck") or {}).get("builds") if isinstance(story.get("deck"), dict) else None
    level, topics, _ = general_builds_choice(value, ids, built, kinds, diagrams=diagrams)
    out, last = [], 0
    for m, sid in sections:
        if sid in built and level != "on" and not (level == "medium" and sid in topics):
            out.append(on[last:m.start()] + _builds_whole(m.group(0)))
            last = m.end()
    on = "".join(out) + on[last:]
    at = on.index("<body") + len("<body")
    return on[:at] + ' data-builds-level="' + level + '"' + on[at:]


def main():
    ap = argparse.ArgumentParser(description="Build a demo-package present deck from a demo_story.json.")
    ap.add_argument("story", type=pathlib.Path)
    ap.add_argument("out", type=pathlib.Path)
    ap.add_argument("--presenter", type=pathlib.Path,
                    help="where to write the presenter view (default: <out stem>_presenter.html beside the deck)")
    a = ap.parse_args()
    story = json.loads(a.story.read_text(encoding="utf-8"))
    presenter = a.presenter or a.out.with_name(a.out.stem + "_presenter.html")
    if presenter.parent.resolve() != a.out.parent.resolve():
        sys.exit("write the presenter view in the same folder as the deck, so the deck can open it by name")
    deck = build(story, presenter.name)
    a.out.write_text(deck, encoding="utf-8")
    presenter.write_text(PRESENTER.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"wrote {a.out} and {presenter}")
    for w in story_warnings(story):
        print(f"warning: {w}", file=sys.stderr)
    gaps = whole_say_gaps(deck)
    if gaps:
        print("warning: these topics have builds but no whole-slide script: " + ", ".join(gaps)
              + ". With Builds off the presenter reads their build lines one after another. Add deck.whole_say for"
              " each: every build's point in two to four short beats, ending on the settled question",
              file=sys.stderr)


def story_warnings(story):
    """Signs a story borrowed from the worked example instead of its own demo. Printed, never fatal."""
    out = []
    ex = json.loads((HERE / "examples" / "demo-package" / "demo_story.json").read_text(encoding="utf-8"))
    name = lambda s: s["story"]["company"].split(",")[0].split(" (")[0].split()[0].lower()
    if story is not ex and name(story) == name(ex) and story.get("vertical") != ex.get("vertical"):
        out.append(f"the company name matches html-it's worked example ({ex['story']['company'].split(',')[0]}); "
                   "use the demo's own name, or describe the company plainly if its README names none")
    topics = ("intro", "story", "one_decision", "platform", "phases", "close") if story.get("mode") == "pov" else (
        "intro", "story", "live_demo", "one_decision", "platform", "phases", "close")
    defaults = [k for k in topics
                if not ((story.get("deck") or {}).get(k) or {}).get("title_lead")]
    if defaults:
        out.append("these topics use the default headline: " + ", ".join(defaults)
                   + ". Set title_lead and title_accent for each, as a conclusion about this demo")
    return out


# tellr:topic_kinds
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


if __name__ == "__main__":
    main()
