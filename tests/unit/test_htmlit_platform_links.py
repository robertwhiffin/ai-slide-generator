"""Every name on an html-it deck's platform topic links to its own docs page (Task 13, contract C5 to C7).

The platform topic stacks seven layer rows. A "used" row lists the story's products, each linked to its ``docs``
(set from its name, test_htmlit_product_docs.py). A "quiet" row shows html-it's fixed ``LAYER_SHORT`` text; Tellr's
kit patch ``platform_docs.py`` renders each name in it as its own link from the kit's ``NAME_DOCS``, which
``htmlit_deck.kit()`` fills from Tellr's registry for both clouds. The visible text and the separators stay
html-it's own. These tests build real decks with the vendored kit and parse the platform section.

New symbols are read off ``htmlit_deck`` inside each test, so a missing one fails that test, not the module.
"""

from __future__ import annotations

import copy
import html as _html
import json
import pathlib
from html.parser import HTMLParser

import pytest

from src.services import htmlit_deck

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
GOV = json.loads((FIX / "governance_pov.json").read_text())
POV = json.loads((FIX / "pov_example.json").read_text())
DEMO = json.loads((FIX / "demo_example.json").read_text())
AWS_ROOT = "https://docs.databricks.com/aws/en/"
AZURE_ROOT = "https://learn.microsoft.com/en-us/azure/databricks/"
SEPARATORS = {"", "·", "and"}
# Each quiet row of the governance fixture: html-it's LAYER_SHORT names, and the link text each shows (the kit
# spells out AI/BI at its first visible use, inside the link).
QUIET = {
    "Open infrastructure": [("Delta Lake", "Delta Lake"), ("Apache Iceberg", "Apache Iceberg")],
    "Agentic data": [("Lakeflow", "Lakeflow"), ("Lakehouse", "Lakehouse"), ("Lakebase", "Lakebase")],
    "Enterprise context": [("Genie Ontology", "Genie Ontology")],
    "Agentic work": [("Genie", "Genie"),
                     ("AI/BI dashboards", "artificial intelligence and business intelligence (AI/BI) dashboards")],
    "Agentic development": [("Agent Bricks", "Agent Bricks")],
    "Agentic apps": [("Databricks Apps", "Databricks Apps")],
}
QUIET_TEXT = {
    "Open infrastructure": "Delta Lake and Apache Iceberg",
    "Agentic data": "Lakeflow · Lakehouse · Lakebase",
    "Enterprise context": "Genie Ontology",
    "Agentic work": "Genie · artificial intelligence and business intelligence (AI/BI) dashboards",
    "Agentic development": "Agent Bricks",
    "Agentic apps": "Databricks Apps",
}
GOV_PRODUCTS = ["Unity Catalog", "Catalog to workspace binding", "Row filters and column masks", "Audit logs"]
# Probed 2026-12-11, 200 with no redirect.
LITERAL_AWS = {
    "Delta Lake": "https://docs.databricks.com/aws/en/delta/",
    "Apache Iceberg": "https://docs.databricks.com/aws/en/iceberg/",
    "Lakehouse": "https://docs.databricks.com/aws/en/lakehouse/",
    "Genie Ontology": "https://docs.databricks.com/aws/en/genie/genie-ontology",
    "Unity Catalog": "https://docs.databricks.com/aws/en/data-governance/unity-catalog/",
    "Catalog to workspace binding":
        "https://docs.databricks.com/aws/en/data-governance/unity-catalog/access-control/workspace-catalog-binding",
    "Row filters and column masks": "https://docs.databricks.com/aws/en/data-governance/unity-catalog/filters-and-masks/",
}
AZURE_DELTA = "https://learn.microsoft.com/en-us/azure/databricks/delta/"


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


class _Platform(HTMLParser):
    """The platform section's layer rows: each row's layer, used or quiet, and its ``.lp`` parts in order, a part
    being ``("text", s)`` or ``("a", text, attrs)``."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self._row, self._in, self._a = [], None, None, None
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "div" and "layer" in classes:
            self._row = {"kind": "used" if "used" in classes else "quiet" if "quiet" in classes else "?",
                         "layer": "", "parts": []}
            self.rows.append(self._row)
            return
        if self._row is None:
            return
        if tag == "span" and "ln" in classes:
            self._in = "ln"
        elif tag == "span" and "lp" in classes:
            self._in, self._depth = "lp", 0
        elif self._in == "lp":
            if tag == "a":
                self._a = ["a", "", a]
            else:
                self._depth += 1
                self._row["parts"].append(("tag", tag))

    def handle_endtag(self, tag):
        if self._row is None:
            return
        if tag == "a" and self._a is not None:
            self._row["parts"].append(tuple(self._a))
            self._a = None
        elif tag == "span" and self._in and (self._in == "ln" or self._depth == 0):
            self._in = None
        elif tag == "div" and self._in is None:
            self._row = None
        elif self._in == "lp":
            self._depth -= 1

    def handle_data(self, data):
        if self._row is None:
            return
        if self._in == "ln":
            self._row["layer"] += data
        elif self._in == "lp":
            if self._a is not None:
                self._a[1] += data
            else:
                self._row["parts"].append(("text", data))


def _collapse(s: str) -> str:
    return " ".join(s.split())


def _platform_section(deck_html: str) -> str:
    for m in htmlit_deck._SECTION.finditer(deck_html):
        sid = htmlit_deck._ATTR("data-slide-id").search(m.group(1))
        if sid and sid.group(1) == "platform":
            return m.group(0)
    raise AssertionError("the deck has no platform topic")


def _rows(story: dict):
    parser = _Platform()
    parser.feed(_platform_section(htmlit_deck.render(story, "deck.html")))
    rows = parser.rows
    assert len(rows) == 7, [r["layer"] for r in rows]
    for r in rows:
        r["layer"] = _collapse(r["layer"])
        r["links"] = [(_collapse(p[1]), p[2]) for p in r["parts"] if p[0] == "a"]
        r["plain"] = [_collapse(p[1]) for p in r["parts"] if p[0] == "text"]
        r["text"] = _collapse("".join(p[1] for p in r["parts"] if p[0] in ("text", "a")))
        assert not [p for p in r["parts"] if p[0] == "tag"], ("a row holds only text and links", r["parts"])
    return rows


def _normalised(story: dict, cloud: str = "aws") -> dict:
    out = copy.deepcopy(story)
    if cloud != "aws":
        out.setdefault("deck", {})["docs_cloud"] = cloud
    return htmlit_deck.with_product_docs(out)


def _check_every_link(rows, cloud):
    hrefs = []
    for r in rows:
        assert set(r["plain"]) <= SEPARATORS, (r["layer"], r["plain"])
        assert r["links"], f"{r['layer']}: every row's names are links"
        for text, attrs in r["links"]:
            page = htmlit_deck.docs_page(text, cloud)
            assert page is not None, (r["layer"], text)
            assert attrs.get("href") == page, (r["layer"], text, attrs.get("href"), page)
            assert attrs.get("target") == "_blank" and attrs.get("rel") == "noopener", (text, attrs)
            hrefs.append(page)
    return hrefs


# ---------------------------------------------------------------------------
# The reported slide: the governance deck (save point 1's shape)
# ---------------------------------------------------------------------------


def test_every_platform_name_links_to_its_own_page():
    rows = _rows(_normalised(GOV))
    hrefs = _check_every_link(rows, "aws")
    by_layer = {r["layer"]: r for r in rows}
    assert [r["kind"] for r in rows] == ["quiet", "quiet", "used", "quiet", "quiet", "quiet", "quiet"]
    for layer, names in QUIET.items():
        row = by_layer[layer]
        assert [t for t, _ in row["links"]] == [shown for _, shown in names], layer
        for (name, _shown), (_t, attrs) in zip(names, row["links"]):
            assert attrs["href"] == htmlit_deck.docs_page(name, "aws"), name
    gov = by_layer["Unified governance"]
    assert [t for t, _ in gov["links"]] == GOV_PRODUCTS
    links = {t: a["href"] for r in rows for t, a in r["links"]}
    for name, url in LITERAL_AWS.items():
        assert links[name] == url, name
    assert all(h.startswith(AWS_ROOT) for h in hrefs)
    # The quiet names of the six quiet rows plus the four products (the used governance row replaces the quiet
    # "Unity Catalog").
    n = sum(len(v) for v in QUIET.values()) + len(GOV_PRODUCTS)
    assert len(hrefs) == n == 14 and len(set(hrefs)) == n, "every name has its own page"


def test_quiet_row_text_is_unchanged():
    story = _normalised(GOV)
    deck_mod = htmlit_deck.kit()["deck"]
    glossary = deck_mod.glossary_for(story)
    for r in _rows(story):
        if r["kind"] != "quiet":
            continue
        short = deck_mod.LAYER_SHORT[r["layer"]]
        expanded = _collapse(_html.unescape(deck_mod.expand_acronyms(deck_mod.e(short), glossary)[0]))
        assert r["text"] == expanded == QUIET_TEXT[r["layer"]], r["layer"]


def test_an_azure_deck_links_the_azure_pages():
    rows = _rows(_normalised(GOV, "azure"))
    hrefs = _check_every_link(rows, "azure")
    assert all(h.startswith(AZURE_ROOT) for h in hrefs), hrefs
    n = sum(len(v) for v in QUIET.values()) + len(GOV_PRODUCTS)
    assert len(hrefs) == n == 14 and len(set(hrefs)) == n
    links = {t: a["href"] for r in rows for t, a in r["links"]}
    assert links["Delta Lake"] == AZURE_DELTA
    assert [r["text"] for r in rows if r["kind"] == "quiet"] == [QUIET_TEXT[k] for k in QUIET_TEXT]


@pytest.mark.parametrize("story", [POV, DEMO], ids=["pov", "demo"])
def test_every_platform_name_links_to_its_own_page_on_the_other_fixtures(story):
    rows = _rows(_normalised(story))
    hrefs = _check_every_link(rows, "aws")
    assert len(set(hrefs)) == len(hrefs)
    for r in rows:
        if r["kind"] == "quiet":
            assert len(r["links"]) == len(QUIET[r["layer"]]), r["layer"]


# ---------------------------------------------------------------------------
# The kit's NAME_DOCS, filled once from the registry (contract C5)
# ---------------------------------------------------------------------------


def test_the_kit_s_name_docs_come_from_the_registry_for_both_clouds():
    name_docs = htmlit_deck.kit()["deck"].NAME_DOCS
    assert set(name_docs) == {"aws", "azure"}
    for cloud in ("aws", "azure"):
        for name, _shown in (n for names in QUIET.values() for n in names):
            assert name_docs[cloud][name] == htmlit_deck.docs_page(name, cloud), (cloud, name)
    assert name_docs["aws"]["Delta Lake"] == "https://docs.databricks.com/aws/en/delta/"
    assert name_docs["azure"]["Delta Lake"] == AZURE_DELTA


# ---------------------------------------------------------------------------
# platform_links (contract C7)
# ---------------------------------------------------------------------------


def test_platform_links_reads_every_linked_name_in_deck_order():
    story = _normalised(GOV)
    deck = htmlit_deck.render(story, "deck.html")
    page = lambda n: htmlit_deck.docs_page(n, "aws")  # noqa: E731
    expected = [
        ("Delta Lake", page("Delta Lake")), ("Apache Iceberg", page("Apache Iceberg")),
        ("Lakeflow", page("Lakeflow")), ("Lakehouse", page("Lakehouse")), ("Lakebase", page("Lakebase")),
        *[(n, page(n)) for n in GOV_PRODUCTS],
        ("Genie Ontology", page("Genie Ontology")), ("Genie", page("Genie")),
        ("artificial intelligence and business intelligence (AI/BI) dashboards", page("AI/BI dashboards")),
        ("Agent Bricks", page("Agent Bricks")), ("Databricks Apps", page("Databricks Apps")),
    ]
    got = htmlit_deck.platform_links(deck)
    assert list(got.items()) == expected


def test_platform_links_of_a_deck_with_no_platform_topic_is_empty():
    assert htmlit_deck.platform_links("<html><body><section data-slide-id=\"title\"></section></body></html>") == {}
