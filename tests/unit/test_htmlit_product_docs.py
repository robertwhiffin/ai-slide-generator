# ruff: noqa: F811 — the story writer's fixtures are imported, then requested by name.
"""Every product in a written or revised html-it story carries a ``docs`` link.

html-it's builder links a product's name on the platform topic only when the
product has ``docs``. Tellr owns the list of docs pages
(:data:`htmlit_deck.PRODUCT_DOCS` and :data:`htmlit_deck.LAYER_DOC_PAGES`), tells
the story writer to choose from it, and normalises the model's answer in code
with :func:`htmlit_deck.with_product_docs`, so a missing or invented link never
reaches the saved story. A pasted story is saved as is (not covered here).
"""

from __future__ import annotations

import copy
import json
import pathlib

import pytest

from src.services import htmlit_deck
from tests.unit.test_htmlit_story_writer import (  # noqa: F401 — fixtures
    _no_turn_state_leaks,
    graph_env,
    writer_env,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())
DOCS_ROOT = "https://docs.databricks.com/aws/en/"
LAYERS = [
    layer["layer"]
    for layer in json.loads((htmlit_deck.KIT / "positioning_data.json").read_text())["layers"]
]


def _story(*products):
    return {"title": "T", "story": {}, "products": [dict(p) for p in products]}


def _docs(story):
    return [p.get("docs") for p in story["products"]]


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------


def test_every_table_url_is_an_aws_docs_page():
    urls = list(htmlit_deck.PRODUCT_DOCS.values()) + list(htmlit_deck.LAYER_DOC_PAGES.values())
    assert urls
    for url in urls:
        assert url.startswith(DOCS_ROOT), url


def test_every_positioning_layer_has_a_page():
    assert sorted(htmlit_deck.LAYER_DOC_PAGES) == sorted(LAYERS)


@pytest.mark.parametrize(
    "name",
    [
        "Unity Catalog",
        "Row filters and column masks",
        "Audit logs",
        "System tables",
        "Compute policies",
        "Private Link",
        "Customer-managed keys",
        "Genie",
        "Genie Agents",
        "AI/BI dashboards",
        "Genie Ontology",
        "Agent Bricks",
        "Databricks Apps",
        "Lakebase",
        "Lakeflow pipelines",
        "Lakeflow Jobs",
        "Lakeflow Connect",
        "Delta Lake",
        "Apache Iceberg",
        "Databricks SQL",
        "Model Serving",
        "Vector Search",
        "MLflow",
        "OpenSharing",
        "Delta Sharing",
        "Metric views",
        "Serverless compute",
    ],
)
def test_the_table_covers_the_named_products(name):
    assert htmlit_deck.product_docs_url(name, None) in htmlit_deck.PRODUCT_DOCS.values()


# ---------------------------------------------------------------------------
# The normaliser
# ---------------------------------------------------------------------------


def test_a_missing_docs_link_is_set_from_the_table_by_name():
    out = htmlit_deck.with_product_docs(
        _story({"name": "Unity Catalog", "layer": "Unified governance"})
    )
    assert _docs(out) == [htmlit_deck.PRODUCT_DOCS["Unity Catalog"]]


def test_an_invented_docs_link_is_replaced():
    out = htmlit_deck.with_product_docs(
        _story(
            {
                "name": "Unity Catalog",
                "layer": "Unified governance",
                "docs": "https://docs.databricks.com/aws/en/made-up-page",
            }
        )
    )
    assert _docs(out) == [htmlit_deck.PRODUCT_DOCS["Unity Catalog"]]


def test_a_docs_link_from_the_list_is_kept_even_for_another_product():
    chosen = htmlit_deck.PRODUCT_DOCS["Row filters and column masks"]
    out = htmlit_deck.with_product_docs(
        _story({"name": "Unity Catalog", "layer": "Unified governance", "docs": chosen})
    )
    assert _docs(out) == [chosen]


def test_a_layer_page_is_a_listed_link_and_is_kept():
    chosen = htmlit_deck.LAYER_DOC_PAGES["Agentic work"]
    out = htmlit_deck.with_product_docs(
        _story({"name": "Something new", "layer": "Agentic work", "docs": chosen})
    )
    assert _docs(out) == [chosen]


@pytest.mark.parametrize(
    "alias, canonical",
    [
        ("unity catalog", "Unity Catalog"),
        ("Genie Agent", "Genie Agents"),
        ("Genie space", "Genie Agents"),
        ("AI/BI dashboard", "AI/BI dashboards"),
        ("Lakeflow pipeline", "Lakeflow pipelines"),
        ("Delta Live Tables", "Lakeflow pipelines"),
        ("PrivateLink", "Private Link"),
        ("Delta Sharing", "OpenSharing"),
        ("  VECTOR   search ", "Vector Search"),
    ],
)
def test_a_name_matches_by_alias_and_case(alias, canonical):
    out = htmlit_deck.with_product_docs(_story({"name": alias, "layer": "Agentic work"}))
    assert _docs(out) == [htmlit_deck.PRODUCT_DOCS[canonical]]


def test_an_unknown_name_falls_back_to_its_layer_page():
    out = htmlit_deck.with_product_docs(
        _story({"name": "Supervisor agent", "layer": "Agentic development", "docs": "https://example.com"})
    )
    assert _docs(out) == [htmlit_deck.LAYER_DOC_PAGES["Agentic development"]]


def test_an_unknown_name_and_layer_loses_an_invented_link_and_never_raises():
    out = htmlit_deck.with_product_docs(
        _story(
            {"name": "Mystery", "layer": "No such layer", "docs": "https://example.com"},
            {"name": 3},
        )
    )
    assert "docs" not in out["products"][0]
    assert "docs" not in out["products"][1]


@pytest.mark.parametrize(
    "story",
    [None, "text", {"title": "T"}, {"products": "x"}, {"products": [None, "x", 1]}],
)
def test_odd_shapes_pass_through_unchanged(story):
    before = copy.deepcopy(story)
    assert htmlit_deck.with_product_docs(story) == before


def test_the_input_story_is_not_mutated():
    story = copy.deepcopy(POV)
    htmlit_deck.with_product_docs(story)
    assert story == POV


def test_the_normalised_example_still_passes_its_checks():
    out = htmlit_deck.with_product_docs(POV)
    assert all(_docs(out))
    assert htmlit_deck.check_story(out).errors == []


# ---------------------------------------------------------------------------
# The prompt
# ---------------------------------------------------------------------------


def test_the_prompt_carries_the_list_and_the_rule():
    prompt = htmlit_deck.build_prompt({"request": "x"})
    flat = " ".join(prompt.split())
    assert 'Every product carries "docs"' in flat
    listed = prompt[prompt.index("PRODUCT DOCS"):]
    for name, url in htmlit_deck.PRODUCT_DOCS.items():
        assert f"- {name}: {url}" in listed
    for layer, url in htmlit_deck.LAYER_DOC_PAGES.items():
        assert f"- {layer}: {url}" in listed


# ---------------------------------------------------------------------------
# The node
# ---------------------------------------------------------------------------


def test_a_written_story_is_saved_with_docs_on_every_product(writer_env):
    bare = copy.deepcopy(POV)
    for p in bare["products"]:
        p.pop("docs", None)
    bare["products"][0]["docs"] = "https://docs.databricks.com/aws/en/invented"
    run = writer_env.run(answers=[{"story": bare}], intent="build")
    assert run.model_calls == 1
    saved = htmlit_deck.load(run.session_id)["story"]
    allowed = set(htmlit_deck.PRODUCT_DOCS.values()) | set(htmlit_deck.LAYER_DOC_PAGES.values())
    assert saved["products"] and all(p.get("docs") in allowed for p in saved["products"])
    assert saved == htmlit_deck.with_product_docs(bare)


def test_a_revised_story_is_saved_with_docs_on_every_product(writer_env):
    writer_env.store(POV)
    revised = dict(copy.deepcopy(POV), title="New")
    run = writer_env.run(answers=[{"story": revised}], intent="edit")
    saved = htmlit_deck.load(run.session_id)["story"]
    assert saved["title"] == "New"
    assert all(p.get("docs") for p in saved["products"])
