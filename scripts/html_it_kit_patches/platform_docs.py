"""Tellr's local patch to the vendored html-it 0.5.3 deck builder: every name in a quiet platform row is its own link.

Why: the platform topic stacks seven layer rows. A row whose layer the story uses lists the story's products, each
linked to its ``docs``. A "quiet" row shows html-it's fixed ``LAYER_SHORT`` text, such as "Lakeflow · Lakehouse ·
Lakebase", and html-it links it only through ``LAYER_DOCS``, which holds Enterprise context alone. So on Morgan's
governance deck (2026-12-11) five of the seven rows had no docs link, and no story field could reach them.

This patch adds, after html-it's ``Deck`` class, a module-level ``NAME_DOCS = {}`` (cloud -> {name -> URL}) and
``QUIET_NAMES``, each quiet row's names with the text between them, which join to exactly ``LAYER_SHORT``'s string. It
wraps ``Deck.platform``: each quiet row's names become ``<a href="..." target="_blank" rel="noopener">name</a>``
from ``NAME_DOCS`` for the deck's cloud (``deck.docs_cloud``, default ``"aws"``), and the separators stay plain text.
A name ``NAME_DOCS`` lacks shows plain. A row with no name in ``NAME_DOCS`` keeps html-it's own markup on the AWS docs
(its ``LAYER_DOCS`` link included) and shows plain on another cloud, because html-it's ``LAYER_DOCS`` pages are AWS
pages. With ``NAME_DOCS`` empty (html-it on its own) every AWS deck is byte for byte html-it's own. Tellr's
``htmlit_deck.kit()`` fills ``NAME_DOCS`` once, from its docs registry, so there is one list of pages.

The wrapper rewrites only a quiet row it finds exactly as html-it writes it, and only when ``QUIET_NAMES`` still joins
to that row's ``LAYER_SHORT`` text; otherwise the row stays html-it's own, and Tellr's ``platform:`` check reports
the unlinked names. The patch itself refuses (exit 1, no change) when html-it's quiet-row markup or its
``LAYER_SHORT`` names have changed, and when html-it's builder already has its own ``NAME_DOCS``.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release links each quiet name
itself (the same change upstream in the html-it repository).

Usage: python3 -I platform_docs.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import re
import sys

TARGET = "build_demo_deck.py"
MARKER = "# tellr:platform_docs"

# The end of html-it's Deck class and the next definition: the block goes between them, at module level.
_ANCHOR = ("                self.one_decision(), self.platform(), self.phases(), self.close(), self.end()]\n"
           "\n"
           "\n")
_NEXT = "def shell():\n"
OLD = _ANCHOR + _NEXT

# What the wrapper reads, exactly as html-it 0.5.3 writes it. Either one changing stops the sync.
_LAYER_SHORT = '''LAYER_SHORT = {
    "Open infrastructure": "Delta Lake and Apache Iceberg",
    "Agentic data": "Lakeflow · Lakehouse · Lakebase",
    "Unified governance": "Unity Catalog",
    "Enterprise context": "Genie Ontology",
    "Agentic work": "Genie · AI/BI dashboards",
    "Agentic development": "Agent Bricks",
    "Agentic apps": "Databricks Apps",
}
'''
_QUIET_ROW = '''                elif l in LAYER_DOCS:
                    lp = f'<a href="{e(LAYER_DOCS[l])}" target="_blank" rel="noopener">{e(LAYER_SHORT.get(l, ""))}</a>'
                else:
                    lp = e(LAYER_SHORT.get(l, ""))
                rows.append(f'<div class="layer {"used" if used else "quiet"}"><span class="ln">{e(l)}</span><span class="lp">{lp}</span></div>')
'''

_BLOCK = MARKER + '''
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


'''
NEW = _ANCHOR + _BLOCK + _NEXT


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER not in text and re.search(r"^NAME_DOCS\b", text, re.M):
        raise ValueError(f"platform_docs: {path}: html-it's builder already has its own NAME_DOCS, so html-it now "
                         "links each quiet platform name itself. Delete this patch and its entry in "
                         "scripts/sync_html_it_kit.sh.")
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"platform_docs: {path}: the end of html-it's Deck class changed, so this patch no longer "
                         "matches it. If the synced release links each quiet platform name itself, delete this "
                         "patch; if not, update platform_docs.py.")
    if text.count(_LAYER_SHORT) != 1 or text.count(_QUIET_ROW) != 1:
        raise ValueError(f"platform_docs: {path}: html-it's quiet platform rows (LAYER_SHORT or the row markup in "
                         "Deck.platform) changed, so the names this patch links no longer match them. Update "
                         "QUIET_NAMES and the row markup in platform_docs.py, or delete the patch if html-it links "
                         "the names itself.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"platform_docs: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"platform_docs: {n} patched, {len(results) - n} already patched")
