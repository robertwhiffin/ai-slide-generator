#!/usr/bin/env python3
"""Build a demo runbook (reading doc) from a demo_story.json. Stdlib only. See DEMO_PACKAGE.md.

Usage:
  python3 build_demo_runbook.py STORY.json OUT.html [--deck DECK.html]

Pass --deck as an absolute path for a runbook you will use yourself (it prints the full file:// link), as the
deck's file name when the deck sits beside the runbook, or as a path from the current folder (deck/pov_deck.html);
a path with folders is rewritten relative to the runbook's folder, so the link opens in the browser.

The runbook is fully data-driven, so a tool without an agent (for example Solution Builder at the end
of a build) can emit it. The deck is authored per demo from the template and the positioning patterns.
"""
import argparse
import html
import json
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent


def toolbar_markup():
    """The reading-doc template's toolbar (Theme, and Print with its PDF or PowerPoint menu), with the Lucide license
    comment before it, exactly as the template writes it."""
    t = (HERE / "template-reading-doc.html").read_text()
    start = t.rindex("\n", 0, t.index("<!-- Icons: Lucide")) + 1
    end = t.index("</div>", t.index('<div class="toolbar"', start)) + len("</div>")
    return t[start:end]
e = html.escape

CSS = """
  /* runbook: call arc, links grid, collapsible talk track */
  .arc { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }
  .arc .card .min { font-family: "DM Sans", system-ui, sans-serif; font-weight: 600; font-size: 10px; color: var(--accent-ink); letter-spacing: 0.08em; }
  .card h3 a { color: var(--ink); text-decoration: none; border-bottom: 1px dotted var(--line-strong); }
  .card h3 a:hover { color: var(--accent-ink); }
  .card .url { font-family: "DM Sans", system-ui, sans-serif; font-size: 10px; color: var(--muted); word-break: break-all; margin-top: 6px; }
  .card.hero { grid-column: 1 / -1; background: color-mix(in oklab, var(--db-mint) 40%, var(--paper)); border-color: color-mix(in oklab, var(--green) 22%, var(--line)); }
  details.tt { background: var(--paper); border: 1px solid var(--line); border-radius: 12px; padding: 12px 16px; margin-top: 14px; }
  details.tt summary { cursor: pointer; font-weight: 700; font-size: 14px; }
  .blk { margin-top: 14px; }
  .blk .bl { font-family: "DM Sans", system-ui, sans-serif; font-weight: 600; font-size: 10px; letter-spacing: 0.12em; text-transform: uppercase; color: var(--accent-ink); margin-bottom: 6px; }
  .act { border-top: 1px solid var(--line); padding: 10px 0; }
  .act:first-of-type { border-top: 0; }
  .act .an { font-weight: 700; font-size: 14px; }
  .act .an .min { font-family: "DM Sans", system-ui, sans-serif; font-weight: 600; font-size: 10px; color: var(--muted); margin-left: 6px; font-weight: 500; }
  .act .do, .act .say, .act .ask { font-size: 12px; color: var(--ink-2); margin-top: 4px; }
  .act .do b, .act .say b, .act .ask b { color: var(--ink); }
  .act .say { font-style: italic; }
  ul.tight { margin: 4px 0 0; padding-left: 18px; font-size: 12px; color: var(--ink-2); }
  ul.tight li { margin: 4px 0; }
  .chip { display: inline-block; font-family: "DM Sans", system-ui, sans-serif; font-weight: 600; font-size: 10px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--amber); background: var(--amber-bg); border: 1px solid var(--amber-line); border-radius: 999px; padding: 2px 8px; margin-right: 6px; }
  @media (max-width: 820px) { .arc { grid-template-columns: 1fr; } }
"""

# Guidance every demo runbook carries, from the positioning pack's guardrails. Demo-specific items
# can be added with a "keep_straight" list in demo_story.json.
KEEP_STRAIGHT = [
    "<b>Say &ldquo;the Databricks Data + AI Platform.&rdquo;</b> Older demo scripts say &ldquo;the "
    "Lakehouse&rdquo; or &ldquo;the Data Intelligence Platform.&rdquo; Use the current platform name.",
    "<b>Say &ldquo;Genie Agent,&rdquo; not &ldquo;Genie Space.&rdquo;</b> Genie Spaces were renamed. Bridge "
    "once if the room uses the old name.",
    "<b>Leave out unsourced timelines and accuracy figures.</b> If a source script gives implementation "
    "weeks or model accuracy with no source, turn them into questions about the buyer's environment.",
    "<b>Name components, not umbrellas.</b> Agent Bricks components differ in status. Name the specific "
    "component and check the <a href=\"https://docs.databricks.com/aws/en/generative-ai/agent-bricks/\" "
    "target=\"_blank\" rel=\"noopener\">Agent Bricks docs</a> before the call.",
    "<b>Keep value at stake off the screen.</b> The industry insert sizes it for an illustrative firm. "
    "Resize it with the buyer's revenue before you say it.",
]


SEED_CHIP = '<span class="chip">Seed demo, not your deployment yet</span>'


def is_seed(resource):
    """True when a resource's address is the deployed seed demo the project came from, not the project's own build."""
    return (resource or {}).get("source") == "seed"


def act_link(act, resources):
    """The resource an act uses, as a new-tab link, or a note that the link appears after the build."""
    name, url = act.get("resource"), act.get("url")
    seed = False
    if not url and name:
        url = (resources.get(name) or {}).get("url")
        seed = bool(url) and is_seed(resources.get(name))
    if not url and not name:
        return ""
    if not url:
        return f'\n            <div class="do"><b>Open.</b> {e(name)}: link appears after the build.</div>'
    chip = f" {SEED_CHIP}" if seed else ""
    return (f'\n            <div class="do"><b>Open.</b> <a href="{e(url)}" target="_blank" rel="noopener">'
            f'{e(name or url)} &#8599;</a>{chip}</div>')


def resource_note(r):
    """The line under a resource card: open it, it is the seed's demo, or its link comes after the build."""
    if not r["url"]:
        return '<span class="chip">No link yet</span> The link appears after the build, or open it from the workspace if it is built.'
    if is_seed(r):
        return (f"{SEED_CHIP} This is the deployed seed demo the project was forked from. Open it before the call, "
                "and present it as the reference build, not the buyer's.")
    return "Open it before the call."


def deck_href(deck_path, out_path):
    """The runbook's link to its deck.

    An absolute path becomes a file:// link the SA can copy. A bare file name means the deck sits beside the
    runbook, so it stays as is. A relative path with folders (deck/pov_deck.html, given from a project root) is
    read from the current folder and rewritten relative to the runbook's own folder, where the browser reads it.
    """
    dp = pathlib.Path(deck_path)
    if dp.is_absolute():
        return dp.as_uri()
    if out_path is None or dp.parent == pathlib.Path("."):
        return dp.as_posix()
    if not dp.exists():
        # Given from another working folder, the path points nowhere. A deck by that name beside the runbook is the
        # one meant (an SB agent once ran this from inside the kit folder with a project-relative path).
        return dp.name
    return pathlib.Path(os.path.relpath(dp.resolve(), pathlib.Path(out_path).resolve().parent)).as_posix()


def deck_card_html(story, deck_path, out_path):
    """The hero card that links the runbook to its deck, or nothing without a deck."""
    if not deck_path:
        return ""
    uri = deck_href(deck_path, out_path)
    return f"""
      <div class="card hero">
        <div class="ck">The deck</div>
        <h3><a href="{e(uri)}" target="_blank" rel="noopener">{e(story['title'])} &#8599;</a></h3>
        <p>Press the present button for the synced presenter view on your own screen.</p>
        <div class="url">{e(uri)}</div>
      </div>"""


def resource_cards(story):
    return "".join(
        f"""
      <div class="card">
        <div class="ck">{e(r['kind'])}</div>
        <h3>{f'<a href="{e(r["url"])}" target="_blank" rel="noopener">{e(r["name"])} &#8599;</a>' if r['url'] else e(r['name'])}</h3>
        <p>{resource_note(r)}</p>
        {f'<div class="url">{e(r["url"])}</div>' if r['url'] else ''}
      </div>"""
        for r in story.get("resources", []))


def build(story, deck_path, out_path=None):
    if story.get("mode") == "pov":
        return build_pov(story, deck_path, out_path)
    resources = {r["name"]: r for r in story.get("resources", [])}
    acts = "".join(
        f"""
          <div class="act">
            <div class="an">Act {i + 1}: {e(a['name'])}<span class="min">{a['minutes']:g} min &middot; {e(a['surface'])}</span></div>{act_link(a, resources)}
            <div class="do"><b>Do.</b> {e(a['do'])}</div>
            <div class="say"><b>Say.</b> &ldquo;{e(a['say'])}&rdquo;</div>
            {f'<div class="ask"><b>Ask.</b> {e(a["question"])}</div>' if a.get('question') else ''}
          </div>"""
        for i, a in enumerate(story["acts"]))
    res = resource_cards(story)
    deck_card = deck_card_html(story, deck_path, out_path)
    disc = "".join(f"<li>{e(q)}</li>" for q in story.get("discovery", []))
    keep = "".join(f"<li>{k}</li>" for k in KEEP_STRAIGHT + story.get("keep_straight", []))
    minutes = sum(a["minutes"] for a in story["acts"])
    illustrative = any(n.get("illustrative") for n in story.get("key_numbers", []))
    nxt = story["next_step"]
    sources = " &middot; ".join(e(s) for s in story.get("sources", []))
    first = story["acts"][0]["surface"] if story.get("acts") else ""
    bi_note = f" Start with the {e(first)}." if first else ""
    return f"""
<div class="page">

  <div class="hdr">
    <div class="eyebrow">Internal runbook &middot; {e(story['audience'].split(':')[0])}</div>
    <h1>{e(story['title'])} <span class="accent">&middot; call runbook</span></h1>
    <div class="sub">Your second screen for the demo. The deck carries the story on the shared screen. This page carries the clicks, the spoken lines, the links, and the questions.</div>
{toolbar_markup()}
  </div>

  <div class="banner" style="margin: 0 0 20px;">
    <span class="lbl">The outcome to land</span>
    <b>The room agrees on one first use case, an owner, and a date for the next step.</b> The demo answers one recurring decision on one governed data and artificial intelligence (AI) platform.
  </div>

  <nav class="agenda" aria-label="On this page">
    <a href="#s1"><span class="n">1</span>The call arc</a>
    <a href="#s2"><span class="n">2</span>Links and talk track</a>
    <a href="#s3"><span class="n">3</span>Close the call</a>
  </nav>

  <section class="sec" id="s1">
    <div class="sec-head">
      <div class="kicker"><span class="n">1</span> The call arc</div>
      <h2>Frame, demo, explain, close</h2>
      <p class="lede">Start with their decision, not the platform. The demo runs in the middle, and the platform story follows once they have seen it work.</p>
    </div>
    <div class="arc">
      <div class="card"><div class="min">About 5 min &middot; deck pages 1 to 4</div><h3>Frame the decision</h3><p>The title, the big picture, today's path, and the story in detail. Ask the first question and let them answer.</p></div>
      <div class="card"><div class="min">About {minutes:g} min &middot; workspace</div><h3>Run the demo</h3><p>{len(story['acts'])} acts on the same governed data. Preview them on deck page 5, then switch to the workspace.</p></div>
      <div class="card"><div class="min">About 6 min &middot; deck pages 6 to 8</div><h3>Explain how</h3><p>The four reasons for confidence, the platform layers the demo used, and where they would start.</p></div>
      <div class="card"><div class="min">About 5 min &middot; deck page 9</div><h3>Close</h3><p>One use case, an owner, and a date. Finish early.</p></div>
    </div>
    <div class="callout good-to-know">
      <span class="lbl">You leave with</span>
      <b>Their answer to each discovery question, a named owner, and a date.</b> Capture them before the call ends.
    </div>
  </section>

  <section class="sec" id="s2">
    <div class="sec-head">
      <div class="kicker"><span class="n">2</span> Links and talk track</div>
      <h2>Get these open first</h2>
      <p class="lede">Open the deck, the presenter view, and each workspace resource in order. The talk track follows the same order.{bi_note}</p>
    </div>
    <div class="card-grid">{deck_card}{res}
    </div>

    <details class="tt" open>
      <summary>Talk track</summary>

      <div class="blk">
        <div class="bl">A. The frame</div>
        <ul class="tight">
          {'<li>Say once that the company is fictional and every number is synthetic demo data.</li>' if illustrative else ''}
          <li>Open on their recurring decision: {e(story['decision'])}</li>
          <li>Keep product names off the opening. The platform comes after they have seen the demo.</li>
        </ul>
      </div>

      <div class="blk">
        <div class="bl">B. The demo, act by act</div>{acts}
      </div>

      <div class="blk">
        <div class="bl">C. Discovery questions to capture</div>
        <ul class="tight">{disc}</ul>
      </div>

      <div class="blk">
        <div class="bl">D. A few things to keep straight</div>
        <ul class="tight">{keep}</ul>
      </div>
    </details>
  </section>

  <section class="sec" id="s3">
    <div class="sec-head">
      <div class="kicker"><span class="n">3</span> Close the call</div>
      <h2>Lock one use case, one owner, one date</h2>
      <p class="lede">The ask is small on purpose: {e(nxt[0].lower() + nxt[1:])}</p>
    </div>
    <div class="card-grid">
      <div class="card"><div class="ck">What good looks like</div><h3>Three things agreed</h3><p>A first use case they named, an owner on their side, and a date on the calendar.</p></div>
      <div class="card"><div class="ck">If they want more</div><h3>Keep the step bounded</h3><p>The next step maps use cases and checks readiness. It is not a production commitment, so do not imply one.</p></div>
    </div>
  </section>

  <div class="foot">
    <span>Internal runbook &middot; built with html-it from demo_story.json</span>
    <span>Sources: {sources}</span>
  </div>

</div>
"""


# A point of view has no demo script, so its first reminder names older decks instead.
KEEP_STRAIGHT_POV = [KEEP_STRAIGHT[0].replace("Older demo scripts say", "Older decks say")] + KEEP_STRAIGHT[1:]
# Only true when every figure is the account's own; an illustrative figure is labeled as such instead.
OWN_FIGURES = ("<b>Use only their published figures.</b> Every number on the deck comes from their own documents. If "
               "someone asks where a figure comes from, give the source listed in the talk track.")


def build_pov(story, deck_path, out_path=None):
    """The talk-track runbook for a point of view (POV): the same three sections as a demo runbook, with the story
    told topic by topic and each figure's source in place of the acts."""
    st = story["story"]
    illustrative = any(n.get("illustrative") for n in story.get("key_numbers", []))
    journey = "".join(f"<li>{e(j)}</li>" for j in st["journey"])
    figures = "".join(
        f"<li><b>{e(n['label'])}:</b> {e(n['value'])}. Source: {e(n.get('source') or 'their own documents')}."
        + (" Illustrative." if n.get("illustrative") else "") + "</li>"
        for n in story.get("key_numbers", []))
    figures_blk = f"""

      <div class="blk">
        <div class="bl">C. The figures and their sources</div>
        <ul class="tight">{figures}</ul>
      </div>""" if figures else ""
    disc = "".join(f"<li>{e(q)}</li>" for q in story.get("discovery", []))
    own = [] if illustrative else [OWN_FIGURES]
    keep = "".join(f"<li>{k}</li>" for k in KEEP_STRAIGHT_POV + own + story.get("keep_straight", []))
    nxt = story["next_step"]
    sources = " &middot; ".join(e(s) for s in story.get("sources", []))
    frame_numbers = ("<li>Say once that the figures are illustrative.</li>" if illustrative else
                     "<li>Every figure on screen comes from their own documents. The sources are listed below.</li>")
    q = "D" if figures else "C"
    k = "E" if figures else "D"
    return f"""
<div class="page">

  <div class="hdr">
    <div class="eyebrow">Internal talk track &middot; {e(story['audience'].split(':')[0])}</div>
    <h1>{e(story['title'])} <span class="accent">&middot; talk track</span></h1>
    <div class="sub">Your second screen for the conversation. The deck carries the story on the shared screen. This page carries the spoken lines, the sources, and the questions.</div>
{toolbar_markup()}
  </div>

  <div class="banner" style="margin: 0 0 20px;">
    <span class="lbl">The outcome to land</span>
    <b>The room agrees on one first use case, an owner, and a date for the next step.</b> The point of view connects their own stated priorities to one use case on one governed data and artificial intelligence (AI) platform.
  </div>

  <nav class="agenda" aria-label="On this page">
    <a href="#s1"><span class="n">1</span>The call arc</a>
    <a href="#s2"><span class="n">2</span>Links and talk track</a>
    <a href="#s3"><span class="n">3</span>Close the call</a>
  </nav>

  <section class="sec" id="s1">
    <div class="sec-head">
      <div class="kicker"><span class="n">1</span> The call arc</div>
      <h2>Frame, walk, choose, close</h2>
      <p class="lede">Start with their decision and their own words. The platform story follows once the use case is clear.</p>
    </div>
    <div class="arc">
      <div class="card"><div class="min">About 5 min &middot; deck pages 1 to 4</div><h3>Frame the decision</h3><p>The title, the big picture, today's path, and their story. Ask the first question and let them answer.</p></div>
      <div class="card"><div class="min">About 8 min &middot; deck pages 5 and 6</div><h3>Walk the use case</h3><p>The four reasons for confidence, and the platform layers this use case uses.</p></div>
      <div class="card"><div class="min">About 5 min &middot; deck page 7</div><h3>Where to start</h3><p>The three phases. Let them pick where to begin.</p></div>
      <div class="card"><div class="min">About 5 min &middot; deck page 8</div><h3>Close</h3><p>One use case, an owner, and a date. Finish early.</p></div>
    </div>
    <div class="callout good-to-know">
      <span class="lbl">You leave with</span>
      <b>Their answer to each discovery question, a named owner, and a date.</b> Capture them before the call ends.
    </div>
  </section>

  <section class="sec" id="s2">
    <div class="sec-head">
      <div class="kicker"><span class="n">2</span> Links and talk track</div>
      <h2>Get these open first</h2>
      <p class="lede">Open the deck and its presenter view before the call. The talk track follows the deck's order.</p>
    </div>
    <div class="card-grid">{deck_card_html(story, deck_path, out_path)}{resource_cards(story)}
    </div>

    <details class="tt" open>
      <summary>Talk track</summary>

      <div class="blk">
        <div class="bl">A. The frame</div>
        <ul class="tight">
          {frame_numbers}
          <li>Open on their recurring decision: {e(story['decision'])}</li>
          <li>Keep product names off the opening. The platform comes after the story.</li>
        </ul>
      </div>

      <div class="blk">
        <div class="bl">B. Their story, topic by topic</div>
          <div class="act">
            <div class="an">The challenge<span class="min">deck pages 2 and 4</span></div>
            <div class="say"><b>Say.</b> &ldquo;{e(st['company'])}. {e(st['challenge'])}&rdquo;</div>
          </div>
          <div class="act">
            <div class="an">The journey<span class="min">deck page 4</span></div>
            <ul class="tight">{journey}</ul>
          </div>
          <div class="act">
            <div class="an">The resolution<span class="min">deck page 4</span></div>
            <div class="say"><b>Say.</b> &ldquo;{e(st['resolution'])} {e(st['impact'])}&rdquo;</div>
          </div>
      </div>{figures_blk}

      <div class="blk">
        <div class="bl">{q}. Discovery questions to capture</div>
        <ul class="tight">{disc}</ul>
      </div>

      <div class="blk">
        <div class="bl">{k}. A few things to keep straight</div>
        <ul class="tight">{keep}</ul>
      </div>
    </details>
  </section>

  <section class="sec" id="s3">
    <div class="sec-head">
      <div class="kicker"><span class="n">3</span> Close the call</div>
      <h2>Lock one use case, one owner, one date</h2>
      <p class="lede">The ask is small on purpose: {e(nxt[0].lower() + nxt[1:])}</p>
    </div>
    <div class="card-grid">
      <div class="card"><div class="ck">What good looks like</div><h3>Three things agreed</h3><p>A first use case they named, an owner on their side, and a date on the calendar.</p></div>
      <div class="card"><div class="ck">If they want more</div><h3>Keep the step bounded</h3><p>The next step maps use cases and checks readiness. It is not a production commitment, so do not imply one.</p></div>
    </div>
  </section>

  <div class="foot">
    <span>Internal talk track &middot; built with html-it from demo_story.json</span>
    <span>Sources: {sources}</span>
  </div>

</div>
"""


def render(story, deck_path, out_path=None):
    """The whole runbook document for a story, as a string: the reading-doc template with the runbook page in it.

    Takes the story as loaded from JSON; long dashes are removed here, so every caller gets the same document."""
    from build_demo_deck import clean_story, expand_acronyms, glossary_for
    story = clean_story(story)
    t = (HERE / "template-reading-doc.html").read_text(encoding="utf-8")
    # The template is a full document (doctype, html, head, body); keep its wrapper and swap the page.
    t = t.replace("</style>", CSS + "</style>", 1)
    kind = "Talk track" if story.get("mode") == "pov" else "Runbook"
    t = t.replace("<title>Reading Doc Template</title>", f"<title>{kind}: {e(story['title'])}</title>", 1)
    start, end = t.index('<div class="page">'), t.index('<!-- html-it reader: start')
    # Spell out each known acronym at its first visible use, the same pass the deck builder runs.
    glossary = glossary_for(story)
    a, z = t.index("<title>"), t.index("</title>") + len("</title>")
    title, seen = expand_acronyms(t[a:z], glossary)
    _, seen = expand_acronyms(t[z:start], {}, seen)  # the template's own text counts as earlier use
    t = t[:a] + title + t[z:]
    start, end = t.index('<div class="page">'), t.index('<!-- html-it reader: start')
    page, _ = expand_acronyms(build(story, deck_path, out_path).strip(), glossary, seen)
    t = t[:start] + page + "\n\n" + t[end:]
    return t.rstrip() + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("story", type=pathlib.Path)
    ap.add_argument("out", type=pathlib.Path)
    ap.add_argument("--deck", type=pathlib.Path)
    args = ap.parse_args()
    story = json.loads(args.story.read_text(encoding="utf-8"))
    args.out.write_text(render(story, args.deck, args.out), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
