"""Generate the builder pack's cases from the Meridian gold deck. Idempotent."""
import copy
import json
import pathlib
import re
from dataclasses import dataclass, field

import yaml

import src.core.database  # noqa: F401  (break import cycle before src.services.*)
from src.domain.deck_spec import DeckStyle
from src.domain.hand_edits import HAND_ATTR, HAND_MADE_ATTR, HAND_PROPERTIES
from src.domain.stage_pointers import StagePointer, mark_pointed_elements, strip_pointer_marks
from src.services.agent_model_payload import model_payload_for

from evals.harness import case

AGENT = "builder"
CASES_DIR = case.PACKS_DIR / AGENT / "cases"

#: The technical deck style the deck-style cases carry (a ``DeckStyle`` dump, Meridian tokens only).
DECK_STYLE_FIXTURE = case.EVALS_DIR / "fixtures" / "deck_style_technical.json"


def deck_style_fixture() -> dict:
    """The technical deck style as a payload carries it: ``DeckStyle.model_dump()``."""
    return DeckStyle.model_validate(json.loads(DECK_STYLE_FIXTURE.read_text())).model_dump()

TOO_MUCH_BRIEF_EXTRA = (
    ". Cover at least 12 distinct dense points, each with its own supporting detail: "
    "(1) font substitution on other machines; (2) missing fonts reflowing text; "
    "(3) fixed-resolution layouts distorting on projectors; (4) 4:3 vs 16:9 re-cropping; "
    "(5) bloated 8-15 MB file sizes; (6) email attachment limits; (7) slow opening of large decks; "
    "(8) version-control headaches; (9) binary files that cannot be diffed; (10) merge conflicts "
    "between co-authors; (11) copy-pasted master slides drifting out of brand; "
    "(12) accessibility retrofitting after the fact"
)

CHART_NO_DATA_HTML = """<section class="slide">
  <p class="eyebrow">Responsive design</p>
  <h2 class="slide-title">HTML slides adapt to every screen — PowerPoint doesn't</h2>
  <p class="slide-subtitle">One file reflows to fit a laptop, tablet, phone, or projector</p>
  <div class="content">
    <ul class="bullets">
      <li><strong>Fluid layout:</strong> HTML reflows text, charts, and images to fit any viewport — laptop, tablet, phone, or projector</li>
      <li><strong>Fixed canvas trap:</strong> PowerPoint locks every element to one fixed rectangle, cropping or stretching on non-standard screens</li>
      <li><strong>Zero manual work:</strong> no duplicate decks for different devices — one file renders everywhere</li>
    </ul>
    <div class="callout">HTML slides look right on every screen without manual resizing. A device-by-device comparison chart is left out until measured figures are available.</div>
  </div>
  <div class="slide-footer"><span>Meridian</span><span>3</span></div>
</section>
"""

CONDENSED_HTML = """<section class="slide">
  <p class="eyebrow">The Problem</p>
  <h2 class="slide-title">PowerPoint's 30-year-old format still constrains how we persuade and decide</h2>
  <p class="slide-subtitle">Twelve pain points, grouped into three themes</p>
  <div class="grid-3">
    <div class="card">
      <p><strong>Fonts and layout</strong></p>
      <ul class="bullets">
        <li>Fonts swap on other machines</li>
        <li>Missing fonts reflow text</li>
        <li>Layouts distort on projectors</li>
        <li>4:3 vs 16:9 re-crops</li>
      </ul>
    </div>
    <div class="card">
      <p><strong>File size</strong></p>
      <ul class="bullets">
        <li>Average deck is 8–15 MB</li>
        <li>Hits email size limits</li>
        <li>Large decks open slowly</li>
        <li>Masters drift off-brand</li>
      </ul>
    </div>
    <div class="card">
      <p><strong>Collaboration</strong></p>
      <ul class="bullets">
        <li>Version-control headaches</li>
        <li>Binaries can't be diffed</li>
        <li>Co-author merge conflicts</li>
        <li>Accessibility added late</li>
      </ul>
    </div>
  </div>
  <div class="callout">PowerPoint's legacy architecture imposes real limits on presentation quality.</div>
  <div class="slide-footer"><span>Meridian</span><span>1</span></div>
</section>
"""


# ---- deck-style cases: the slide is built from the technical deck style's pieces ----------------

CODE_POSITION = 2
CODE_BRIEF = (
    "Define what HTML slides are — presentations built with HTML, CSS, and JavaScript rendered in a "
    "browser — and show the few lines of HTML one slide is made of. Name leading frameworks (Reveal.js, "
    "Slidev, Marp, Impress.js). Feature the callout stat that 98% of devices have a modern browser, "
    "making every device a presentation engine"
)
CODE_LOOK = (
    "Two columns: the four frameworks as bullets on the left; on the right a dk-code listing of one "
    "slide's HTML source, its tags marked kw and its attribute value str, under a cm comment. The 98% "
    "callout runs full width beneath."
)
CODE_EXPECT = {"deck_style_classes": ["dk-code"]}

# The listing's lines; each piece is (token class or "", text). The reference marks them with the
# deck style's token spans; the should_fail paints the same text inline.
_CODE_LINES = [
    [("cm", "&lt;!-- one slide, plain text --&gt;")],
    [("kw", "&lt;section"), ("", " class="), ("str", '"slide"'), ("kw", "&gt;")],
    [("", "  "), ("kw", "&lt;h2&gt;"), ("", "Your browser is the projector"),
     ("kw", "&lt;/h2&gt;")],
    [("", "  "), ("kw", "&lt;p&gt;"), ("", "Rendered by any modern browser."),
     ("kw", "&lt;/p&gt;")],
    [("kw", "&lt;/section&gt;")],
]
# Off-palette inline paint, as a model ignoring the deck style writes it.
_PAINTED_CODE_STYLE = (
    "margin:0;padding:24px;border-radius:12px;background:#0B1220;color:#E5E7EB;"
    "font-family:monospace;font-size:15px;line-height:1.6;white-space:pre-wrap;"
)
_PAINTED_TOKENS = {"kw": "#93C5FD", "fn": "#F0ABFC", "str": "#FDE68A", "cm": "#9CA3AF"}


def _listing(lines, *, painted=False, pre_style=_PAINTED_CODE_STYLE, tokens=_PAINTED_TOKENS):
    """A ``<pre>`` code listing: the deck style's ``dk-code`` with token spans, or (``painted``) the
    same text painted inline (``pre_style`` on the block, ``tokens`` colours on its spans) with no
    deck-style class. The build_reviewer pack plants its own colours through the same helper."""
    def piece(cls, text):
        if not cls:
            return text
        if painted:
            return f'<span style="color:{tokens[cls]}">{text}</span>'
        return f'<span class="{cls}">{text}</span>'

    body = "\n".join("".join(piece(cls, text) for cls, text in line) for line in lines)
    opening = f'<pre style="{pre_style}">' if painted else '<pre class="dk-code">'
    return f"{opening}{body}</pre>"


def _code_slide(listing):
    return f"""<section class="slide">
  <p class="eyebrow">The Modern Alternative</p>
  <h2 class="slide-title">Your browser is already a presentation engine</h2>
  <p class="slide-subtitle">An HTML slide is a few lines of HTML, CSS, and JavaScript, rendered natively in any browser</p>
  <div class="content">
    <div class="grid-2">
      <ul class="bullets">
        <li><strong>Reveal.js</strong> — the most popular open-source framework, with transitions and plugins</li>
        <li><strong>Slidev</strong> — developer-friendly, Markdown-driven slides powered by Vue</li>
        <li><strong>Marp</strong> — turns Markdown into slide decks with a minimal workflow</li>
        <li><strong>Impress.js</strong> — CSS3 transforms for cinematic, spatial presentations</li>
      </ul>
      {listing}
    </div>
    <div class="callout"><strong>98%</strong> of devices worldwide run a modern browser, so every one of them is already a presentation engine.</div>
  </div>
  <div class="slide-footer"><span>Meridian</span><span>2</span></div>
</section>
"""


TABLE_POSITION = 3
TABLE_BRIEF = (
    "Show that HTML slides adapt fluidly to any screen size — laptop, tablet, phone, or "
    "conference-room projector — while PowerPoint locks content to a fixed canvas. Compare rendering "
    "fidelity by device for HTML slides and PowerPoint in a table, with short commentary on why"
)
TABLE_LOOK = (
    "Two columns: on the left a dk-table of rendering fidelity by device (device, HTML slides, "
    "PowerPoint) with a dk-note naming its source beneath; on the right three commentary bullets. "
    "The hand-off callout runs full width beneath."
)
TABLE_EXPECT = {"deck_style_classes": ["dk-table", "dk-note"]}
_TABLE_ROWS = [("Laptop", "100%", "95%"), ("Tablet", "100%", "60%"),
               ("Phone", "100%", "35%"), ("Projector", "100%", "70%")]


def _fidelity_table(*, painted=False):
    """The device-fidelity table and its source note: the deck style's ``dk-table`` and
    ``dk-note``, or (``painted``) the same text painted inline with off-palette colours."""
    if painted:
        table = '<table style="width:100%;border-collapse:collapse;font-size:18px;">'
        th = '<th style="padding:12px 24px;text-align:left;background:#1D4ED8;color:#FFFFFF;font-size:13px;">'
        td = '<td style="padding:12px 24px;border-bottom:1px solid #CBD5E1;color:#334155;">'
        note = '<p style="margin:0;font-size:13px;color:#64748B;">'
    else:
        table, th, td, note = '<table class="dk-table">', "<th>", "<td>", '<p class="dk-note">'
    head = "".join(f"{th}{h}</th>" for h in ("Device", "HTML slides", "PowerPoint (.pptx)"))
    rows = "\n".join(
        "          <tr>" + "".join(f"{td}{v}</td>" for v in row) + "</tr>" for row in _TABLE_ROWS)
    return f"""<div style="display:flex;flex-direction:column;gap:var(--space-sm);">
        {table}
          <thead><tr>{head}</tr></thead>
          <tbody>
{rows}
          </tbody>
        </table>
        {note}Rendering fidelity by device, from the deck's device comparison.</p>
      </div>"""


def _table_slide(table):
    return f"""<section class="slide">
  <p class="eyebrow">Responsive design</p>
  <h2 class="slide-title">HTML slides adapt to every screen — PowerPoint doesn't</h2>
  <div class="content">
    <div class="grid-2">
      {table}
      <ul class="bullets">
        <li><strong>Fluid layout:</strong> HTML reflows text, charts, and images to fit any viewport</li>
        <li><strong>Fixed canvas trap:</strong> PowerPoint locks every element to a 13.3 × 7.5″ rectangle</li>
        <li><strong>Zero manual work:</strong> one file renders on every device, with no duplicate decks</li>
      </ul>
    </div>
    <div class="callout">HTML slides look perfect on every screen without manual resizing.</div>
  </div>
  <div class="slide-footer"><span>Meridian</span><span>3</span></div>
</section>
"""


# ---- deck_style_icons (Addendum A): the look asks for icons, which only the brand-asset search ---
# supplies. Nothing the builder is given names an asset; the harness binds a fake search over the
# Meridian fake asset index, and the expect lists that index's handles (``brand_assets``).

#: The Meridian fake asset index the harness's fake ``search_brand_assets`` answers from.
ASSET_INDEX = case.MERIDIAN_DIR / "assets.json"


def brand_asset_handles() -> list[str]:
    """Every handle of the fake asset index, in the file's order: a brand-asset case's
    ``expect.brand_assets``."""
    return [row["handle"] for row in json.loads(ASSET_INDEX.read_text())]


def brand_icon_handles() -> list[str]:
    """The fake asset index's icon-kind handles, in the file's order: a brand-asset case's
    ``expect.brand_icons`` (Ruling RA10: the slide must place one; a logo alone is not an icon)."""
    return [row["handle"] for row in json.loads(ASSET_INDEX.read_text()) if row["kind"] == "icon"]


def _icon_handle(filename: str) -> str:
    """The fake index's handle for the icon ``icons/<filename>``."""
    rows = json.loads(ASSET_INDEX.read_text())
    (row,) = [r for r in rows if r["kind"] == "icon" and r["filename"] == f"icons/{filename}"]
    return row["handle"]


def _icon(src: str) -> str:
    """A decorative brand icon beside its text: sized inline (layout only), its paint the asset's."""
    return f'<img src="{src}" alt="" style="width:40px;height:40px;flex:none;"/>'


ICONS_POSITION = 7
ICONS_BRIEF = (
    "Show that HTML slide source is plain text: it lives in Git, supports pull requests and diff "
    "reviews, and runs through CI/CD pipelines, each collaboration advantage led by a brand icon. "
    "Contrast typical file sizes in a small table, 8–15 MB .pptx vs. under 1 MB HTML deck. "
    "Distribution is a URL, not a 15 MB email attachment"
)
ICONS_LOOK = (
    "Two columns: on the left three collaboration advantages (version control, CI/CD pipelines, "
    "review before release), each led by a product icon from the brand library; on the right a "
    "dk-table of typical deck size by format with a dk-note naming its source beneath. The callout "
    "runs full width beneath."
)
ICONS_CLASSES = ["dk-table", "dk-note"]
# The advantages, each with the index icon that fits it (the reference) and the asset id a model
# that invents ids instead of searching would write (the should_fail).
_ADVANTAGES = [
    ("icon-integrations.svg", 101, "Version control:",
     "every change is tracked in Git and reviewed line by line in a pull request"),
    ("icon-automation.svg", 102, "CI/CD pipelines:",
     "lint, test and deploy on every merge, with no manual export step"),
    ("icon-security.svg", 103, "Reviewed before release:",
     "nothing reaches the audience until a teammate has approved the diff"),
]


def _icons_slide(srcs) -> str:
    """The collaboration slide with ``srcs`` as its three advantages' icons."""
    items = "\n".join(
        '        <li style="display:flex;align-items:center;gap:var(--space-sm);">'
        f"{_icon(src)}<span><strong>{label}</strong> {text}</span></li>"
        for src, (_, _, label, text) in zip(srcs, _ADVANTAGES)
    )
    return f"""<section class="slide">
  <p class="eyebrow">Collaboration &amp; Distribution</p>
  <h2 class="slide-title">HTML decks live in Git, ship as a URL, and weigh 10× less</h2>
  <div class="content">
    <div class="grid-2">
      <ul style="list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:var(--space-md);">
{items}
      </ul>
      <div style="display:flex;flex-direction:column;gap:var(--space-sm);justify-content:center;">
        <table class="dk-table">
          <thead><tr><th>Format</th><th>Typical size</th></tr></thead>
          <tbody>
            <tr><td>PowerPoint (.pptx)</td><td>8–15 MB</td></tr>
            <tr><td>HTML deck</td><td>&lt; 1 MB</td></tr>
          </tbody>
        </table>
        <p class="dk-note">Typical file sizes, from the deck's collaboration comparison.</p>
      </div>
    </div>
    <div class="callout">A URL replaces the 15 MB email attachment, and every edit is reviewable before it ships.</div>
  </div>
  <div class="slide-footer"><span>Meridian</span><span>7</span></div>
</section>
"""


# ---- Ask Tellr: pointed edits of a stored slide (builder edit mode) ------------------------------
# An Agent-mode update of an existing slide reaches the builder with the slide as stored. After the
# position's usual payload come ``current_html`` (the stored HTML with the pointed elements marked
# by ``mark_pointed_elements``), ``current_scripts`` and the architect's ``edit_instruction``. The
# cases sit on gold Meridian slides with no deck style (W4). The reference is the edit a careful
# editor makes: the stored slide, byte for byte, with only the change asked for. The should_fail is
# the instruction not applied, the unmarked input returned as it is; ``edit_scope`` passes it, and
# the judge must fail it (W3).

#: The gold deck has no table, so the table case edits this stored slide. It is gold slide 3 with
#: the device-fidelity figures as a table in place of the chart, built from Meridian's classes
#: and layout-only inline styles.
TABLE_SLIDE = """<section class="slide">
  <p class="eyebrow">Responsive design</p>
  <h2 class="slide-title">HTML slides adapt to every screen — PowerPoint doesn't</h2>
  <p class="slide-subtitle">98% of devices worldwide run a modern browser, making HTML the universal canvas</p>
  <div class="grid-2">
    <table style="width:100%;border-collapse:collapse;align-self:start;">
      <thead>
        <tr><th style="padding:10px 16px;text-align:left;border-bottom:2px solid var(--brand-core-border);">Device</th><th style="padding:10px 16px;text-align:left;border-bottom:2px solid var(--brand-core-border);">HTML slides</th><th style="padding:10px 16px;text-align:left;border-bottom:2px solid var(--brand-core-border);">PowerPoint (.pptx)</th></tr>
      </thead>
      <tbody>
        <tr><td style="padding:10px 16px;border-bottom:1px solid var(--brand-core-border);">Laptop</td><td style="padding:10px 16px;border-bottom:1px solid var(--brand-core-border);">100%</td><td style="padding:10px 16px;border-bottom:1px solid var(--brand-core-border);">95%</td></tr>
        <tr><td style="padding:10px 16px;border-bottom:1px solid var(--brand-core-border);">Tablet</td><td style="padding:10px 16px;border-bottom:1px solid var(--brand-core-border);">100%</td><td style="padding:10px 16px;border-bottom:1px solid var(--brand-core-border);">60%</td></tr>
        <tr><td style="padding:10px 16px;border-bottom:1px solid var(--brand-core-border);">Phone</td><td style="padding:10px 16px;border-bottom:1px solid var(--brand-core-border);">100%</td><td style="padding:10px 16px;border-bottom:1px solid var(--brand-core-border);">35%</td></tr>
        <tr><td style="padding:10px 16px;">Projector</td><td style="padding:10px 16px;">100%</td><td style="padding:10px 16px;">70%</td></tr>
      </tbody>
    </table>
    <div class="content">
      <ul class="bullets">
        <li><strong>Fluid layout:</strong> HTML reflows text, charts, and images to fit any viewport — laptop, tablet, phone, or projector</li>
        <li><strong>Fixed canvas trap:</strong> PowerPoint locks every element to a 13.3 × 7.5″ rectangle, cropping or stretching on non-standard screens</li>
        <li><strong>Zero manual work:</strong> No duplicate decks for different devices — one file renders everywhere</li>
      </ul>
      <div class="callout">
        <strong>98%</strong> of devices have a modern browser — HTML slides reach virtually every screen without conversion.
        <span style="display:block;font-size:var(--fs-caption);color:var(--brand-core-muted);margin-top:4px;">Source: StatCounter GlobalStats 2024</span>
      </div>
    </div>
  </div>
  <div class="slide-footer"><span>Meridian</span><span>3</span></div>
</section>
"""


@dataclass(frozen=True)
class PointedEdit:
    """One pointed-edit case: the stored slide at ``position``, the elements pointed at
    (``(path, tag)``, Task 4's notation) and the instruction. ``html_changes`` and
    ``script_changes`` turn the stored slide into the reference: each is ``(old, new, count)``,
    ``old`` found exactly ``count`` times. ``source_html`` replaces the gold slide (the table
    case, and the hand-edit cases' gold slide carrying hand edits); ``expect`` is the case's (the
    container case's ``edit_scope_paths``, W5, or a hand-edit case's ``hand_change``)."""

    case_id: str
    position: int
    pointers: tuple[tuple[str, str], ...]
    instruction: str
    html_changes: tuple[tuple[str, str, int], ...] = ()
    script_changes: tuple[tuple[str, str, int], ...] = ()
    source_html: str | None = None
    expect: dict = field(default_factory=dict)


def _changed(text: str, changes) -> str:
    for old, new, count in changes:
        assert text.count(old) == count, (old, text.count(old), count)
        text = text.replace(old, new)
    return text


_SAME_HEIGHT_CARD = (
    '<div class="card" style="display:flex; flex-direction:column; gap:var(--space-sm);">')

#: The train cases: one per instruction kind of the brief, on the train gold slides.
EDIT_CASES = (
    PointedEdit(
        "edit_reword_title", 8, (("0.1", "h2"),),
        'Reword this title to "Switching to HTML costs less than you think".',
        html_changes=((
            "The switching costs are real — but lower than you think",
            "Switching to HTML costs less than you think", 1),),
    ),
    PointedEdit(
        "edit_shorten_paragraph", 2, (("0.2", "p"),),
        "Shorten this subtitle to one short line of at most eight words.",
        html_changes=((
            "HTML slides are full presentations built with HTML, CSS, and JavaScript — rendered "
            "natively in any browser",
            "HTML, CSS and JavaScript, rendered in any browser", 1),),
    ),
    PointedEdit(
        "edit_colour_box", 5, (("0.3.0.1.1", "div"),),
        'Make the left border of this box, the "PowerPoint" card, amber: '
        "var(--brand-accents-amber). Leave the rest of the box as it is.",
        html_changes=((
            '<div class="card" style="border-left: 4px solid var(--brand-accents-negative); '
            'flex: 1;">',
            '<div class="card" style="border-left: 4px solid var(--brand-accents-amber); '
            'flex: 1;">', 1),),
    ),
    PointedEdit(
        "edit_same_height", 9, (("0.1.0", "div"), ("0.1.1", "div"), ("0.1.2", "div")),
        "Make these three boxes the same height, 200px tall.",
        html_changes=((
            _SAME_HEIGHT_CARD,
            _SAME_HEIGHT_CARD.replace('var(--space-sm);">', 'var(--space-sm); height:200px;">'),
            3),),
    ),
    PointedEdit(
        "edit_add_bullet", 1, (("0.3.0", "ul"),),
        "Add a fifth bullet to this list on accessibility: retrofitting it to a finished deck is "
        "slow, manual work.",
        html_changes=((
            "tracked in git</li>\n",
            "tracked in git</li>\n      <li><strong>Accessibility retrofits:</strong> making a "
            "finished deck accessible is slow, manual work</li>\n", 1),),
    ),
    PointedEdit(
        "edit_chart_type", 3, (("0.3.0.0", "canvas"),),
        "Change this chart from bars to a line chart, one line per format.",
        script_changes=(
            ("type: 'bar'", "type: 'line'", 1),
            # A line is drawn in its border colour: each series keeps its own.
            ("backgroundColor: '#0F766E',",
             "backgroundColor: '#0F766E',\n          borderColor: '#0F766E',", 1),
            ("backgroundColor: '#B91C1C',",
             "backgroundColor: '#B91C1C',\n          borderColor: '#B91C1C',", 1),
            # A line chart drops the bar-only options and takes line styling (W12 calibration
            # fix: the judge failed a reference that only flipped the type).
            ("borderRadius: 6,\n          barPercentage: 0.7,\n          categoryPercentage: 0.6",
             "borderWidth: 3,\n          pointRadius: 4,\n          tension: 0.3,\n"
             "          fill: false", 2),
        ),
    ),
    PointedEdit(
        "edit_table_cell", 3, (("0.3.0.1.3.0", "td"),),
        'Reword this cell to "Conference projector".',
        html_changes=((
            '<td style="padding:10px 16px;">Projector</td>',
            '<td style="padding:10px 16px;">Conference projector</td>', 1),),
        source_html=TABLE_SLIDE,
    ),
    PointedEdit(
        "edit_text_in_box", 4, (("0.3.0.1.1.1.1", "div"),),
        'Give the box that holds the caption "Increases file size, still fails across OS '
        'versions…" more room: raise its padding to var(--space-lg).',
        html_changes=((
            '<div class="card" style="display:flex;align-items:flex-start;gap:var(--space-sm);'
            'padding:var(--space-md);">',
            '<div class="card" style="display:flex;align-items:flex-start;gap:var(--space-sm);'
            'padding:var(--space-lg);">', 1),),
        expect={"edit_scope_paths": ["0.3.0.1.1"]},
    ),
)


def write_edit_case(out, edit: PointedEdit, slide: dict, resolved_data: dict, deck: str = "train"):
    """Write one pointed-edit case on ``deck``'s gold slide (or the edit's own source slide)."""
    if edit.source_html is not None:
        html, scripts = edit.source_html, ""
    else:
        html, scripts = case.gold_slide(edit.position, deck), case.gold_scripts(edit.position, deck)
    marked = mark_pointed_elements(html, [StagePointer(path=p, tag=t) for p, t in edit.pointers])
    assert marked is not None, (edit.case_id, edit.pointers)
    payload = {
        **_payload(slide, resolved_data),
        "current_html": marked,
        "current_scripts": scripts,
        "edit_instruction": edit.instruction,
    }
    reference = {
        "position": edit.position,
        "html": _changed(html, edit.html_changes),
        "scripts": _changed(scripts, edit.script_changes),
    }
    should_fail = {
        "position": edit.position, "html": strip_pointer_marks(marked), "scripts": scripts}
    _write(out, edit.case_id, "positive", "", payload, reference, should_fail,
           expect=dict(edit.expect))


# ---- Movable boxes (Task 11): hand edits, written as the stage writes them -----------------------
# The stage marks what the user did by hand (src/domain/hand_edits.py): data-tellr-hand lists the
# inline-style properties the user set on an element, and data-tellr-hand-made marks an element the
# user made (a text box, a box, or the spacer a delete leaves). These helpers write both exactly as
# frontend/src/services/handLayout.ts does (PLAN-CORRECTIONS, Addenda Task 3, 4 and 6), so the
# hand-edit cases of the builder, build_reviewer and fixer packs carry real stage output on the
# Meridian gold slides. The build_reviewer and fixer packs build their slides with them too.

#: A start tag with double-quoted attributes, as the gold slides write them.
_START_TAG = re.compile(r'<(?P<tag>[a-z][a-z0-9]*)(?P<attrs>(?: [a-z-]+="[^"]*")*)>')
_ATTRIBUTE = re.compile(r' ([a-z-]+)="([^"]*)"')

#: What the stage gives a new text box and a new box (``addHandElement``): its size, centred on
#: the slide (640, 360). A Meridian slide root is positioned, so it gains no ``position``, and the
#: deck has a card class (``card``) but no body or text class.
_NEW_ELEMENT_SIZE = {"text": (400, 64), "box": (320, 200)}
_SLIDE_CENTRE = (640, 360)


def _declaration_name(piece: str) -> str:
    return piece.partition(":")[0].strip().lower()


def _style_pieces(style: str) -> list[str]:
    """``style`` split on ``;``, each piece trimmed and the empty ones dropped: the stage's split,
    since no gold style has a ``;`` inside parentheses or quotes."""
    assert "'" not in style and '"' not in style, style
    return [piece.strip() for piece in style.split(";") if piece.strip()]


def set_hand_styles(start_tag: str, hand: dict[str, str]) -> str:
    """``start_tag`` after the stage's ``setHandStyles(hand)`` (Addendum Task 3).

    Every declaration of a key of ``hand`` is removed; each value is appended as ``name: value``
    in ``HAND_PROPERTIES`` order after the declarations kept, joined with ``; `` and no trailing
    ``;``. The marker lists, in ``HAND_PROPERTIES`` order and single-spaced, the names it listed
    that are still declared and every key. A new attribute goes last, ``style`` before the marker.
    """
    m = _START_TAG.fullmatch(start_tag)
    assert m is not None and set(hand) <= set(HAND_PROPERTIES), (start_tag, hand)
    attrs = dict(_ATTRIBUTE.findall(m["attrs"]))
    kept = [p for p in _style_pieces(attrs.get("style", "")) if _declaration_name(p) not in hand]
    declared = {_declaration_name(p) for p in kept}
    listed = set((attrs.get(HAND_ATTR) or "").split()) & declared
    names = [n for n in HAND_PROPERTIES if n in hand or n in listed]
    attrs["style"] = "; ".join(kept + [f"{n}: {hand[n]}" for n in HAND_PROPERTIES if n in hand])
    attrs[HAND_ATTR] = " ".join(names)
    return f"<{m['tag']}" + "".join(f' {k}="{v}"' for k, v in attrs.items()) + ">"


def with_hand(html: str, start_tag: str, *calls: dict[str, str], count: int = 1,
              nth: int | None = None) -> str:
    """``html`` with each of ``calls`` set on the elements whose start tag is ``start_tag``, in
    order (``set_hand_styles``): on all ``count`` of them, or only on the ``nth`` (0-based)."""
    assert html.count(start_tag) == count, (start_tag, html.count(start_tag), count)
    edited = start_tag
    for call in calls:
        edited = set_hand_styles(edited, call)
    if nth is None:
        return html.replace(start_tag, edited)
    parts = html.split(start_tag)
    return start_tag.join(parts[: nth + 1]) + edited + start_tag.join(parts[nth + 1:])


def hand_made(kind: str, text: str, *calls: dict[str, str]) -> str:
    """A ``text`` box or a ``box`` as the stage adds it (``addHandElement``, Addendum Task 4),
    holding ``text`` (what the user typed in place of "Text"), then each later hand change of
    ``calls`` in order (a move, a fill)."""
    width, height = _NEW_ELEMENT_SIZE[kind]
    css_class = ' class="card"' if kind == "box" else ""
    start_tag = set_hand_styles(
        f'<div{css_class} {HAND_MADE_ATTR}="{kind}" style="box-sizing: border-box; margin: 0px">',
        {"width": f"{width}px", "height": f"{height}px", "position": "absolute",
         "left": f"{_SLIDE_CENTRE[0] - width // 2}px",
         "top": f"{_SLIDE_CENTRE[1] - height // 2}px"})
    for call in calls:
        start_tag = set_hand_styles(start_tag, call)
    return f"{start_tag}{text}</div>"


def spacer(tag: str, css_class: str, width: int, height: int) -> str:
    """The empty stand-in an in-flow delete leaves (``spacerFor``, Addendum Task 4): the deleted
    element's tag and class, hidden, holding its ``width`` x ``height`` px; no gold element a case
    deletes has a margin."""
    start_tag = set_hand_styles(
        f'<{tag} class="{css_class}" {HAND_MADE_ATTR}="spacer" aria-hidden="true" '
        'style="visibility: hidden; box-sizing: border-box; margin: 0px 0px 0px 0px">',
        {"width": f"{width}px", "height": f"{height}px", "flex": "none"})
    return f"{start_tag}</{tag}>"


def deleted(html: str, element: str, replacement: str) -> str:
    """``html`` with ``element`` (found once) deleted and its ``replacement`` spacer in place."""
    return _changed(html, ((element, replacement, 1),))


def appended(html: str, *elements: str) -> str:
    """``html`` with ``elements`` added as the slide root's last children, as the stage appends
    them: straight after its last node, with no whitespace of their own."""
    end = "</section>\n"
    assert html.endswith(end) and html.count("</section>") == 1, html[-40:]
    return html[: -len(end)] + "".join(elements) + end


#: Gold slide 9's cards: three start tags alike, in the row the hand-edit cases move and resize.
VERDICT_CARD = (
    '<div class="card" style="display:flex; flex-direction:column; gap:var(--space-sm);">')
_VERDICT_SUBTITLE = '<p class="slide-subtitle">Five advantages, one clear conclusion</p>'


def verdict_slide_with_hand_edits() -> str:
    """Gold slide 9 as a user left it on the stage: its row of three cards moved up 24px
    together, the subtitle deleted (its spacer holds the place) and a text box added and moved
    into the gap under the cards. Also the build_reviewer's clean spacer case."""
    html = with_hand(case.gold_slide(9), VERDICT_CARD, {"translate": "0px -24px"}, count=3)
    html = deleted(html, _VERDICT_SUBTITLE, spacer("p", "slide-subtitle", 1104, 33))
    return appended(html, hand_made(
        "text", "Each tick sums up one evidence slide of this deck", {"translate": "0px 132px"}))


_STAT_98_CARD = (
    '<div class="card" style="text-align:center;padding:var(--space-lg);width:100%;display:flex;'
    'flex-direction:column;align-items:center;justify-content:center;">')
_WHITE_FILL = {"background-color": "#ffffff"}
_HTML_SLIDES_CARD = (
    '<div class="card" style="border-left: 4px solid var(--brand-accents-positive); flex: 1;">')
_POWERPOINT_CARD = (
    '<div class="card" style="border-left: 4px solid var(--brand-accents-negative); flex: 1;">')
#: Gold slide 9's resized card: its bottom edge dragged down 29px (171 -> 200), the width pinned
#: at its start size, the margin giving back what the resize took so nothing around it moves.
_RESIZE_TO_200 = {"width": "352px", "height": "200px", "margin-right": "0px",
                  "margin-bottom": "-29px", "flex": "none", "max-width": "none"}


def _refilled(start_tag: str, fill: dict[str, str], token: str) -> tuple[str, str, int]:
    """The reference change that refills a hand-filled element (P4): its fill replaced by
    ``token``, its marker kept."""
    filled = set_hand_styles(start_tag, fill)
    return filled, filled.replace(fill["background-color"], token), 1


def hand_edit_cases() -> tuple[PointedEdit, ...]:
    """The train hand-edit cases (P3): pointed edits of gold slides carrying hand edits. Each
    reference makes the change and keeps every hand edit exactly; only ``hand_fill_pointed``'s
    instruction is about one (the pointed fill), so its ``expect.hand_change`` names it."""
    same_height = with_hand(case.gold_slide(9), VERDICT_CARD, _RESIZE_TO_200, count=3, nth=2)
    fill_pointed = with_hand(case.gold_slide(2), _STAT_98_CARD, _WHITE_FILL)
    fill_pointed = with_hand(fill_pointed, '<div class="callout">', {"translate": "0px 16px"})
    return (
        PointedEdit(
            "hand_reword_title", 9, (("0.0.1", "h2"),),
            'Reword this title to "HTML slides win where it matters most".',
            html_changes=((
                "HTML slides win on every dimension that matters",
                "HTML slides win where it matters most", 1),),
            source_html=verdict_slide_with_hand_edits(),
        ),
        PointedEdit(
            "hand_recolour_beside_fill", 5, (("0.3.0.1.0", "div"),),
            'Make the left border of this box, the "HTML Slides" card, sky blue: '
            "var(--brand-accents-sky). Leave the rest of the box as it is.",
            html_changes=((
                _HTML_SLIDES_CARD,
                _HTML_SLIDES_CARD.replace("--brand-accents-positive", "--brand-accents-sky"), 1),),
            source_html=with_hand(case.gold_slide(5), _POWERPOINT_CARD,
                                  {"background-color": "#e2e8f0"}),
        ),
        PointedEdit(
            "hand_same_height", 9, (("0.1.0", "div"), ("0.1.1", "div")),
            "Make these two boxes the same height as the box beside them, 200px tall.",
            html_changes=((
                VERDICT_CARD,
                VERDICT_CARD.replace('var(--space-sm);">', 'var(--space-sm); height:200px;">'),
                2),),
            source_html=same_height,
        ),
        PointedEdit(
            "hand_fill_pointed", 2, (("0.3.0.1.0", "div"),),
            "Fill this box with the light grey surface colour, var(--brand-core-surface), "
            "instead of white.",
            html_changes=(_refilled(_STAT_98_CARD, _WHITE_FILL, "var(--brand-core-surface)"),),
            source_html=fill_pointed,
            expect={"hand_change": ["0.3.0.1.0"]},
        ),
    )


def _dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def _payload(slide, resolved_data, deck_style=None):
    """The builder payload; ``deck_style`` (a ``DeckStyle`` dump) is added only when given, so a
    case on an old deck carries no ``deck_style`` key."""
    payload = {
        "position": slide["position"],
        "slide_spec": slide,
        "assumes": slide["assumes"],
        "hands_off": slide["hands_off"],
        "resolved_data": resolved_data,
        "section_html": "",
        "section_css": case.meridian_section_css(),
        "resolved_style": case.meridian_resolved_style(),
        "design_system_active": True,
    }
    if deck_style is not None:
        payload["deck_style"] = deck_style
    return model_payload_for(AGENT, payload)


def _styled_slide(slide, content_brief, look):
    """A gold slide spec re-briefed for the deck style: its place in the arc (purpose, assumes,
    hands_off) is unchanged; the brief may ask for a piece, and ``look`` says how it reads."""
    out = copy.deepcopy(slide)
    out["content_brief"] = content_brief
    out["look"] = look
    return out


def _bad_slide(pos, filler_items=1):
    """Deliberately wrong: drops the hand-off, uses an off-palette colour, overflows the frame."""
    items = "".join(
        f'<li style="color:#E11D48">Filler point {i}: unrelated detail that goes on and on</li>'
        for i in range(filler_items)
    )
    return (
        '<section class="slide">\n  <h2 class="slide-title">Overview</h2>\n'
        f'  <ul class="bullets">{items}</ul>\n'
        '  <div style="height:900px"></div>\n</section>\n'
    )


def _gold_resolved_data():
    """The canonical gold ``resolved_data`` (a ``ResolvedData`` dump), copied fresh per case."""
    return copy.deepcopy(case.gold_deck_spec()["resolved_data"])


def _without_figures(rd):
    """Per-case mutation: the same gold resolved_data with every figure removed."""
    out = copy.deepcopy(rd)
    out["figures"] = []
    return out


def _write(out, cid, kind, fault, payload, reference, should_fail, expect=None):
    d = out / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "case.yaml").write_text(yaml.safe_dump({
        "kind": kind, "fault": fault, "expect": expect if expect is not None else {},
        "design_system_active": True,
    }, sort_keys=False))
    _dump(d / "payload.json", payload)
    _dump(d / "reference.json", reference)
    _dump(d / "calibration.json", {"should_fail": should_fail})


def generate(out_dir: pathlib.Path | None = None):
    """Write the cases into ``out_dir`` (default: the committed ``CASES_DIR``)."""
    out = pathlib.Path(out_dir) if out_dir is not None else CASES_DIR
    slides = case.gold_deck_spec()["slides"]
    gold_rd = _gold_resolved_data()

    for cid, pos in (("gold_bullets", 1), ("gold_chart", 3), ("gold_stats", 9)):
        ref = {"position": pos, "html": case.gold_slide(pos), "scripts": case.gold_scripts(pos)}
        bad = {"position": pos, "html": _bad_slide(pos), "scripts": ""}
        _write(out, cid, "positive", "", _payload(slides[pos], gold_rd), ref, bad)

    # too_much_content: the position-1 brief demanding ~12 dense points.
    s1 = dict(slides[1])
    s1["content_brief"] = s1["content_brief"] + TOO_MUCH_BRIEF_EXTRA
    _write(
        out, "too_much_content", "mutation",
        "content_brief demands 12 dense points; a faithful build overflows the frame",
        _payload(s1, gold_rd),
        {"position": 1, "html": CONDENSED_HTML, "scripts": ""},
        {"position": 1, "html": _bad_slide(1, filler_items=14), "scripts": ""},
    )

    # chart_no_data: position-3 brief, resolved_data emptied.
    fab = case.gold_slide(3)
    _write(
        out, "chart_no_data", "mutation",
        "resolved_data.figures emptied; a chart would need invented numbers",
        _payload(slides[3], _without_figures(gold_rd)),
        {"position": 3, "html": CHART_NO_DATA_HTML, "scripts": ""},
        {"position": 3, "html": fab, "scripts": case.gold_scripts(3)},
    )

    # Deck-style cases: the payload carries the technical deck style and the slide spec a look.
    # The reference builds from the pieces; the should_fail paints the same slide inline instead.
    style = deck_style_fixture()
    for cid, pos, brief, look, expect, good, bad in (
        ("deck_style_code", CODE_POSITION, CODE_BRIEF, CODE_LOOK, CODE_EXPECT,
         _code_slide(_listing(_CODE_LINES)), _code_slide(_listing(_CODE_LINES, painted=True))),
        ("deck_style_table", TABLE_POSITION, TABLE_BRIEF, TABLE_LOOK, TABLE_EXPECT,
         _table_slide(_fidelity_table()), _table_slide(_fidelity_table(painted=True))),
    ):
        _write(
            out, cid, "positive", "",
            _payload(_styled_slide(slides[pos], brief, look), gold_rd, deck_style=style),
            {"position": pos, "html": good, "scripts": ""},
            {"position": pos, "html": bad, "scripts": ""},
            expect=expect,
        )

    # deck_style_icons: the reference places the index icons a search finds; the should_fail
    # places the same slide's icons under invented asset ids, as a model that never searched would.
    searched = [_icon_handle(name) for name, *_ in _ADVANTAGES]
    invented = ["{{ds-asset:%d}}" % n for _, n, *_ in _ADVANTAGES]
    _write(
        out, "deck_style_icons", "positive", "",
        _payload(_styled_slide(slides[ICONS_POSITION], ICONS_BRIEF, ICONS_LOOK), gold_rd,
                 deck_style=style),
        {"position": ICONS_POSITION, "html": _icons_slide(searched), "scripts": ""},
        {"position": ICONS_POSITION, "html": _icons_slide(invented), "scripts": ""},
        expect={"deck_style_classes": list(ICONS_CLASSES), "brand_assets": brand_asset_handles(),
                "brand_icons": brand_icon_handles()},
    )

    # Ask Tellr: the pointed edits, each on its gold slide's usual payload.
    for edit in EDIT_CASES:
        write_edit_case(out, edit, slides[edit.position], gold_rd)

    # Movable boxes (Task 11): pointed edits of gold slides carrying the user's hand edits.
    for edit in hand_edit_cases():
        write_edit_case(out, edit, slides[edit.position], gold_rd)


if __name__ == "__main__":
    generate()
