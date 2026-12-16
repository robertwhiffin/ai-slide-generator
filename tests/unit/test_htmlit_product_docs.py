# ruff: noqa: F811 — the story writer's fixtures are imported, then requested by name.
"""Every Databricks product in an html-it story links to its own docs page, set from its name (Task 13).

html-it's builder links a product's name on the platform topic only when the product has ``docs``. Tellr owns
the one list of docs pages (``htmlit_deck._PRODUCT_DOC_ENTRIES``: name, AWS page, Azure page, aliases) and sets
every product's link from its name in code with :func:`htmlit_deck.with_product_docs`, whatever the model wrote
(Task 13 contract C3 and C4). There are no layer pages any more. A name the list does not hold shows without a
link and is listed in the reply (:func:`htmlit_deck.docs_gaps`), never a check error. The one hard error is a
listed name whose ``docs`` is not its own page (``products/<i>/docs``), and, after the build, a registry name on
the platform topic with no link to its page (``platform:``, contract C6).

New symbols are read off ``htmlit_deck`` inside each test, so a missing one fails that test, not the module.
"""

from __future__ import annotations

import copy
import html as _html
import json
import pathlib
import re
import socket
import urllib.error
import urllib.request

import pytest

from src.services import htmlit_deck
from tests.unit.test_htmlit_story_writer import (  # noqa: F401 — fixtures
    _no_turn_state_leaks,
    graph_env,
    writer_env,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())


# Task 17a (contract C1): every story a turn or a Story view save stores carries its effective deck.builds. A story
# with no field builds as Medium, on big-picture and story.
MEDIUM = {"level": "medium", "topics": ["big-picture", "story"]}


def _medium(story: dict) -> dict:
    """*story* as it is stored after a turn or a Story view save: with exactly the Medium default deck.builds."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {})["builds"] = copy.deepcopy(MEDIUM)
    return out


GOV = json.loads((FIX / "governance_pov.json").read_text())
AWS_ROOT = "https://docs.databricks.com/aws/en/"
AZURE_ROOT = "https://learn.microsoft.com/en-us/azure/databricks/"
LAYERS = [
    layer["layer"]
    for layer in json.loads((htmlit_deck.KIT / "positioning_data.json").read_text())["layers"]
]
KIT_EXAMPLES = (
    htmlit_deck.KIT / "examples" / "demo-package" / "demo_story.json",
    htmlit_deck.KIT / "examples" / "pov-package" / "pov_story.json",
)
# The quiet-row names html-it's LAYER_SHORT shows, each its own registry entry (contract C5).
QUIET_NAMES = ("Delta Lake", "Apache Iceberg", "Lakeflow", "Lakehouse", "Lakebase", "Unity Catalog",
               "Genie Ontology", "Genie", "AI/BI dashboards", "Agent Bricks", "Databricks Apps")
# Pages probed 2026-12-11 (200, no redirect): literal, so a registry that maps everything to one page fails.
AWS_PAGES = {
    "Delta Lake": "https://docs.databricks.com/aws/en/delta/",
    "Apache Iceberg": "https://docs.databricks.com/aws/en/iceberg/",
    "Lakehouse": "https://docs.databricks.com/aws/en/lakehouse/",
    "Unity Catalog": "https://docs.databricks.com/aws/en/data-governance/unity-catalog/",
    "Genie Ontology": "https://docs.databricks.com/aws/en/genie/genie-ontology",
    "Row filters and column masks": "https://docs.databricks.com/aws/en/data-governance/unity-catalog/filters-and-masks/",
    "Groups": "https://docs.databricks.com/aws/en/admin/users-groups/groups",
    "Privileges": "https://docs.databricks.com/aws/en/data-governance/unity-catalog/manage-privileges/",
    "Workspace-catalog binding":
        "https://docs.databricks.com/aws/en/data-governance/unity-catalog/access-control/workspace-catalog-binding",
    "Governed tags": "https://docs.databricks.com/aws/en/admin/governed-tags/",
    "ABAC policies": "https://docs.databricks.com/aws/en/data-governance/unity-catalog/abac/",
}
AZURE_DELTA = "https://learn.microsoft.com/en-us/azure/databricks/delta/"
OLD_GOVERNANCE_LAYER_PAGE = "https://docs.databricks.com/aws/en/data-governance/"


def _story(*products, cloud=None):
    out = {"title": "T", "story": {}, "products": [dict(p) for p in products]}
    if cloud is not None:
        out["deck"] = {"docs_cloud": cloud}
    return out


def _docs(story):
    return [p.get("docs") for p in story["products"]]


def _entries():
    """The registry, each entry as (name, aws page, azure page, aliases) (contract C3)."""
    out = []
    for entry in htmlit_deck._PRODUCT_DOC_ENTRIES:
        assert len(entry) == 4, f"each entry is (name, AWS page, Azure page, aliases): {entry!r}"
        out.append(entry)
    return out


@pytest.fixture
def fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# ---------------------------------------------------------------------------
# The registry
# ---------------------------------------------------------------------------


def test_the_two_docs_roots_are_exact():
    assert htmlit_deck.AWS_DOCS == AWS_ROOT
    assert htmlit_deck.AZURE_DOCS == AZURE_ROOT


def test_every_table_url_is_an_aws_docs_page():
    urls = list(htmlit_deck.PRODUCT_DOCS.values())
    assert urls
    for url in urls:
        assert url.startswith(AWS_ROOT), url
    assert htmlit_deck.PRODUCT_DOCS == {name: aws for name, aws, _azure, _aliases in _entries()}


def test_every_azure_page_is_a_microsoft_learn_azure_databricks_page():
    for name, _aws, azure, _aliases in _entries():
        assert azure is None or azure.startswith(AZURE_ROOT), (name, azure)


def test_there_are_no_layer_pages():
    assert not hasattr(htmlit_deck, "LAYER_DOC_PAGES")
    pages = {aws for _, aws, _, _ in _entries()}
    assert OLD_GOVERNANCE_LAYER_PAGE not in pages, "the generic governance overview was only ever a layer fallback"


def test_no_two_entries_share_a_page_on_either_cloud():
    aws = [a for _, a, _, _ in _entries()]
    azure = [z for _, _, z, _ in _entries() if z is not None]
    assert len(aws) == len(set(aws)), sorted(u for u in aws if aws.count(u) > 1)
    assert len(azure) == len(set(azure)), sorted(u for u in azure if azure.count(u) > 1)


def test_no_name_or_alias_belongs_to_two_entries():
    seen = {}
    for name, _, _, aliases in _entries():
        for n in (name, *aliases):
            key = " ".join(n.replace("-", " ").split()).casefold()
            assert key not in seen or seen[key] == name, f"{n!r} names both {seen.get(key)!r} and {name!r}"
            seen[key] = name


@pytest.mark.parametrize("name, url", list(AWS_PAGES.items()))
def test_the_registry_holds_each_checked_page(name, url):
    assert htmlit_deck.PRODUCT_DOCS[name] == url
    assert htmlit_deck.docs_page(name) == url
    assert htmlit_deck.docs_page(name, "aws") == url


def test_supervisor_agent_has_its_own_aws_page():
    page = htmlit_deck.PRODUCT_DOCS["Supervisor agent"]
    assert page.startswith(AWS_ROOT)
    assert page != htmlit_deck.PRODUCT_DOCS["Agent Bricks"]


def test_delta_lake_s_azure_page_is_the_probed_learn_page():
    assert htmlit_deck.docs_page("Delta Lake", "azure") == AZURE_DELTA


@pytest.mark.parametrize("name", QUIET_NAMES)
def test_every_quiet_row_name_has_a_page_on_both_clouds(name):
    aws, azure = htmlit_deck.docs_page(name, "aws"), htmlit_deck.docs_page(name, "azure")
    assert aws and aws.startswith(AWS_ROOT), aws
    assert azure and azure.startswith(AZURE_ROOT), azure


def test_the_quiet_row_names_each_have_a_different_page():
    for cloud in ("aws", "azure"):
        pages = [htmlit_deck.docs_page(n, cloud) for n in QUIET_NAMES]
        assert len(set(pages)) == len(QUIET_NAMES), (cloud, pages)


@pytest.mark.parametrize(
    "name, canonical",
    [
        ("Unity Catalog", "Unity Catalog"),
        ("Row filters and column masks", "Row filters and column masks"),
        ("Audit logs", "Audit logs"),
        ("System tables", "System tables"),
        ("Compute policies", "Compute policies"),
        ("Private Link", "Private Link"),
        ("Customer-managed keys", "Customer-managed keys"),
        ("Genie", "Genie"),
        ("Genie Agents", "Genie Agents"),
        ("AI/BI dashboards", "AI/BI dashboards"),
        ("Genie Ontology", "Genie Ontology"),
        ("Agent Bricks", "Agent Bricks"),
        ("Supervisor agent", "Supervisor agent"),
        ("Databricks Apps", "Databricks Apps"),
        ("Lakebase", "Lakebase"),
        ("Lakehouse", "Lakehouse"),
        ("Lakeflow", "Lakeflow"),
        ("Lakeflow pipelines", "Lakeflow pipelines"),
        ("Lakeflow Jobs", "Lakeflow Jobs"),
        ("Lakeflow Connect", "Lakeflow Connect"),
        ("Delta Lake", "Delta Lake"),
        ("Apache Iceberg", "Apache Iceberg"),
        ("Databricks SQL", "Databricks SQL"),
        ("Model Serving", "Model Serving"),
        ("Vector Search", "Vector Search"),
        ("MLflow", "MLflow"),
        ("OpenSharing", "OpenSharing"),
        ("Delta Sharing", "OpenSharing"),
        ("Metric views", "Metric views"),
        ("Serverless compute", "Serverless compute"),
        ("Groups", "Groups"),
        ("Privileges", "Privileges"),
        ("Workspace-catalog binding", "Workspace-catalog binding"),
        ("Governed tags", "Governed tags"),
        ("ABAC policies", "ABAC policies"),
    ],
)
def test_the_table_covers_the_named_products(name, canonical):
    assert htmlit_deck.docs_page(name) == htmlit_deck.PRODUCT_DOCS[canonical]


# ---------------------------------------------------------------------------
# The name rule (contract C3)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, canonical",
    [
        # exact key: case, spaces and hyphens do not matter
        ("unity catalog", "Unity Catalog"),
        ("  VECTOR   search ", "Vector Search"),
        ("Catalog-to-workspace binding", "Workspace-catalog binding"),
        ("Catalog to workspace binding", "Workspace-catalog binding"),
        ("Workspace catalog binding", "Workspace-catalog binding"),
        ("Workspace binding", "Workspace-catalog binding"),
        ("Customer managed keys", "Customer-managed keys"),
        # aliases
        ("Account groups", "Groups"),
        ("Grants and privileges", "Privileges"),
        ("Grants", "Privileges"),
        ("Unity Catalog privileges", "Privileges"),
        ("ABAC", "ABAC policies"),
        ("Attribute-based access control", "ABAC policies"),
        ("Genie Agent", "Genie Agents"),
        ("Genie space", "Genie Agents"),
        ("AI/BI dashboard", "AI/BI dashboards"),
        ("Lakeflow pipeline", "Lakeflow pipelines"),
        ("Delta Live Tables", "Lakeflow pipelines"),
        ("PrivateLink", "Private Link"),
        # the longest whole-phrase match wins, and a match inside it is dropped
        ("Delta tables in open formats", "Delta Lake"),
        ("Lakeflow pipelines", "Lakeflow pipelines"),
        ("Lakeflow pipelines for meter data", "Lakeflow pipelines"),
        ("Genie Ontology", "Genie Ontology"),
        ("The Genie Ontology layer", "Genie Ontology"),
        ("Unity Catalog privileges for analysts", "Privileges"),
        # every match belongs to one entry
        ("Row filters and column masks on loan data", "Row filters and column masks"),
    ],
)
def test_a_name_matches_by_key_alias_and_whole_phrase(name, canonical):
    assert htmlit_deck.docs_page(name) == htmlit_deck.PRODUCT_DOCS[canonical]


@pytest.mark.parametrize(
    "name",
    [
        "Unity Catalog and Delta Lake",  # two entries
        "Genie and Unity Catalog",       # two entries
        "Lakebase or Lakehouse",         # two entries
        "Okta",                          # not Databricks
        "Partner identity provider",
        "Deltas",                        # no whole-phrase match: "Delta" is not a word in it
        "Ungenie",
        "",
    ],
)
def test_two_registry_names_or_none_give_no_page(name):
    assert htmlit_deck.docs_page(name) is None
    assert htmlit_deck.docs_page(name, "azure") is None


@pytest.mark.parametrize("path", sorted(FIX.glob("*.json")) + list(KIT_EXAMPLES), ids=lambda p: p.name)
def test_every_product_in_every_fixture_and_kit_example_resolves(path):
    story = json.loads(path.read_text())
    assert story["products"]
    for p in story["products"]:
        page = htmlit_deck.docs_page(p["name"])
        assert page and page.startswith(AWS_ROOT), p["name"]


def test_the_governance_fixture_names_exactly_its_four_governance_products():
    assert GOV["mode"] == "pov"
    assert [(p["name"], p["layer"]) for p in GOV["products"]] == [
        ("Unity Catalog", "Unified governance"),
        ("Catalog to workspace binding", "Unified governance"),
        ("Row filters and column masks", "Unified governance"),
        ("Audit logs", "Unified governance"),
    ]


# ---------------------------------------------------------------------------
# The deck's docs cloud (contract C2)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "story, cloud",
    [
        ({"title": "T"}, "aws"),
        ({"title": "T", "deck": {}}, "aws"),
        ({"title": "T", "deck": {"docs_cloud": "aws"}}, "aws"),
        ({"title": "T", "deck": {"docs_cloud": "azure"}}, "azure"),
    ],
)
def test_docs_cloud_defaults_to_aws(story, cloud):
    assert htmlit_deck.docs_cloud(story) == cloud


@pytest.mark.parametrize("value", ["gcp", "AWS", 3])
def test_any_other_docs_cloud_is_a_check_error(value):
    story = htmlit_deck.with_product_docs(copy.deepcopy(POV))
    story["deck"]["docs_cloud"] = value
    assert 'deck/docs_cloud: must be "aws" or "azure"' in htmlit_deck.check_story(story, links=True).errors


# ---------------------------------------------------------------------------
# The normaliser (contract C4)
# ---------------------------------------------------------------------------


def test_a_missing_docs_link_is_set_from_the_table_by_name():
    out = htmlit_deck.with_product_docs(
        _story({"name": "Unity Catalog", "layer": "Unified governance"})
    )
    assert _docs(out) == [AWS_PAGES["Unity Catalog"]]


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
    assert _docs(out) == [AWS_PAGES["Unity Catalog"]]


def test_another_product_s_page_is_replaced_by_the_name_s_own():
    """Reversed (Task 13): a listed page that belongs to another product no longer stays."""
    chosen = htmlit_deck.PRODUCT_DOCS["Row filters and column masks"]
    out = htmlit_deck.with_product_docs(
        _story({"name": "Unity Catalog", "layer": "Unified governance", "docs": chosen})
    )
    assert _docs(out) == [AWS_PAGES["Unity Catalog"]]


def test_abac_policies_with_the_filters_and_masks_page_get_the_abac_page():
    """Save point 2's shape: the model linked ABAC policies to another product's page."""
    out = htmlit_deck.with_product_docs(
        _story({"name": "ABAC policies", "layer": "Unified governance",
                "docs": AWS_PAGES["Row filters and column masks"]})
    )
    assert _docs(out) == [AWS_PAGES["ABAC policies"]]


def test_an_old_layer_page_on_an_unlisted_name_is_dropped():
    """Reversed (Task 13): there are no layer pages, so a model's layer page on a name the list lacks goes."""
    out = htmlit_deck.with_product_docs(
        _story({"name": "Something new", "layer": "Agentic work", "docs": "https://docs.databricks.com/aws/en/genie/"})
    )
    assert "docs" not in out["products"][0]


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
        ("Catalog-to-workspace binding", "Workspace-catalog binding"),
        ("Delta tables in open formats", "Delta Lake"),
    ],
)
def test_a_name_matches_by_alias_and_case(alias, canonical):
    out = htmlit_deck.with_product_docs(_story({"name": alias, "layer": "Agentic work"}))
    assert _docs(out) == [htmlit_deck.PRODUCT_DOCS[canonical]]


def test_an_unknown_name_has_no_docs_and_is_never_a_check_error():
    """Reversed (Task 13, contract C4): no layer fallback, and an unlisted name is never an error."""
    story = copy.deepcopy(GOV)
    story["products"].append({"name": "Partner identity provider", "layer": "Unified governance", "c": "Control",
                              "shows": "People sign in once.", "docs": "https://example.com/idp"})
    out = htmlit_deck.with_product_docs(story)
    assert "docs" not in out["products"][-1]
    check = htmlit_deck.check_story(out, links=True)
    assert check.errors == [] and check.gaps == []
    assert htmlit_deck.docs_gaps(out) == ["Partner identity provider"]


def test_an_unknown_name_and_layer_loses_an_invented_link_and_never_raises():
    out = htmlit_deck.with_product_docs(
        _story(
            {"name": "Mystery", "layer": "No such layer", "docs": "https://example.com"},
            {"name": 3},
        )
    )
    assert "docs" not in out["products"][0]
    assert "docs" not in out["products"][1]


def test_two_registry_names_in_one_product_have_no_docs():
    out = htmlit_deck.with_product_docs(
        _story({"name": "Unity Catalog and Delta Lake", "layer": "Unified governance",
                "docs": AWS_PAGES["Unity Catalog"]})
    )
    assert "docs" not in out["products"][0]
    assert htmlit_deck.docs_gaps(out) == ["Unity Catalog and Delta Lake"]


def test_a_person_s_own_link_on_an_unlisted_name_is_kept_from_keep_from():
    own = "https://example.com/our-idp-runbook"
    current = _story({"name": "Partner identity provider", "layer": "Unified governance", "docs": own})
    answer = _story({"name": "partner  identity-provider", "layer": "Unified governance", "docs": own})
    out = htmlit_deck.with_product_docs(answer, keep_from=current)
    assert _docs(out) == [own]


def test_a_model_cannot_add_or_change_a_link_on_an_unlisted_name():
    own = "https://example.com/our-idp-runbook"
    current = _story({"name": "Partner identity provider", "layer": "Unified governance", "docs": own},
                     {"name": "Our data hub", "layer": "Unified governance"})
    answer = _story({"name": "Partner identity provider", "layer": "Unified governance",
                     "docs": "https://example.com/changed"},
                    {"name": "Our data hub", "layer": "Unified governance", "docs": "https://example.com/added"})
    out = htmlit_deck.with_product_docs(answer, keep_from=current)
    assert _docs(out) == [None, None]


def test_keep_from_never_keeps_a_wrong_page_on_a_listed_name():
    wrong = AWS_PAGES["Row filters and column masks"]
    current = _story({"name": "Unity Catalog", "layer": "Unified governance", "docs": wrong})
    out = htmlit_deck.with_product_docs(copy.deepcopy(current), keep_from=current)
    assert _docs(out) == [AWS_PAGES["Unity Catalog"]]


def test_an_azure_deck_gets_the_azure_pages():
    out = htmlit_deck.with_product_docs(
        _story({"name": "Delta Lake", "layer": "Open infrastructure", "docs": AWS_PAGES["Delta Lake"]},
               {"name": "Unity Catalog", "layer": "Unified governance"}, cloud="azure")
    )
    assert _docs(out) == [AZURE_DELTA, htmlit_deck.docs_page("Unity Catalog", "azure")]
    assert out["products"][1]["docs"].startswith(AZURE_ROOT)
    assert out["deck"] == {"docs_cloud": "azure"}


@pytest.mark.parametrize(
    "story",
    [None, "text", {"title": "T"}, {"products": "x"}, {"products": [None, "x", 1]}],
)
def test_odd_shapes_pass_through_unchanged(story):
    before = copy.deepcopy(story)
    assert htmlit_deck.with_product_docs(story) == before
    assert htmlit_deck.with_product_docs(story, keep_from={"products": "x"}) == before
    assert htmlit_deck.with_product_docs(story, keep_from="not a story") == before


def test_an_odd_keep_from_never_raises():
    for keep_from in (None, "x", {"products": "x"}, {"products": [None, 1, {"name": 3}]}):
        out = htmlit_deck.with_product_docs(_story({"name": "Mystery", "docs": "https://example.com"}),
                                            keep_from=keep_from)
        assert "docs" not in out["products"][0]


def test_the_input_story_is_not_mutated():
    story, keep = copy.deepcopy(POV), copy.deepcopy(GOV)
    htmlit_deck.with_product_docs(story, keep_from=keep)
    assert story == POV and keep == GOV


def test_the_normalised_example_still_passes_its_checks():
    out = htmlit_deck.with_product_docs(POV)
    assert all(_docs(out))
    assert htmlit_deck.check_story(out).errors == []


# ---------------------------------------------------------------------------
# docs_gaps (contract C4)
# ---------------------------------------------------------------------------


def test_docs_gaps_lists_unlisted_names_in_product_order_once_per_key():
    story = _story(
        {"name": "Okta", "layer": "Unified governance"},
        {"name": "Unity Catalog", "layer": "Unified governance"},
        {"name": "Partner identity provider", "layer": "Unified governance"},
        {"name": "okta", "layer": "Unified governance"},
        {"name": "Unity Catalog and Delta Lake", "layer": "Unified governance"},
    )
    assert htmlit_deck.docs_gaps(htmlit_deck.with_product_docs(story)) == [
        "Okta", "Partner identity provider", "Unity Catalog and Delta Lake"]


def test_docs_gaps_leaves_out_an_unlisted_name_whose_own_link_was_kept():
    """Ruling 5: a gap is an unlisted name that ends with no docs; a person's kept link is not a gap."""
    own = "https://example.com/our-idp-runbook"
    current = _story({"name": "Partner identity provider", "layer": "Unified governance", "docs": own},
                     {"name": "Our data hub", "layer": "Unified governance"})
    answer = copy.deepcopy(current)
    answer["products"][1]["docs"] = "https://example.com/the-model-s-link"
    out = htmlit_deck.with_product_docs(answer, keep_from=current)
    assert _docs(out) == [own, None]
    assert htmlit_deck.docs_gaps(out) == ["Our data hub"]


@pytest.mark.parametrize("story", [POV, GOV])
def test_a_story_of_listed_names_has_no_docs_gaps(story):
    assert htmlit_deck.docs_gaps(htmlit_deck.with_product_docs(story)) == []


# ---------------------------------------------------------------------------
# The hard checks (contract C4 and C6)
# ---------------------------------------------------------------------------


def test_a_listed_name_with_another_page_is_a_check_error(fresh_cache):
    story = htmlit_deck.with_product_docs(copy.deepcopy(GOV))
    story["products"][1]["docs"] = AWS_PAGES["Unity Catalog"]
    page = AWS_PAGES["Workspace-catalog binding"]
    expected = f'products/1/docs: "Catalog to workspace binding" must link to its page in Tellr\'s list, {page}'
    assert expected in htmlit_deck.check_story(story, links=True).errors


def test_an_aws_page_in_an_azure_deck_is_a_check_error(fresh_cache):
    story = copy.deepcopy(GOV)
    story["deck"]["docs_cloud"] = "azure"
    story = htmlit_deck.with_product_docs(story)
    assert htmlit_deck.check_story(story, links=True).errors == []
    story["products"][0]["docs"] = AWS_PAGES["Unity Catalog"]
    page = htmlit_deck.docs_page("Unity Catalog", "azure")
    assert f'products/0/docs: "Unity Catalog" must link to its page in Tellr\'s list, {page}' in (
        htmlit_deck.check_story(story, links=True).errors)


def test_a_person_s_own_link_on_an_unlisted_name_is_no_check_error(fresh_cache):
    story = htmlit_deck.with_product_docs(copy.deepcopy(GOV))
    story["products"].append({"name": "Partner identity provider", "layer": "Unified governance", "c": "Control",
                              "shows": "People sign in once.", "docs": "https://example.com/idp"})
    check = htmlit_deck.check_story(story, links=True)
    assert check.errors == [] and check.gaps == []


@pytest.mark.parametrize("story", [GOV, POV], ids=["governance", "pov"])
def test_a_normalised_story_passes_the_rendered_platform_check(story, fresh_cache):
    assert htmlit_deck.check_story(htmlit_deck.with_product_docs(story), links=True).errors == []


def test_a_deck_built_without_the_kit_patch_gives_platform_errors(monkeypatch, fresh_cache):
    """NAME_DOCS emptied is what a re-vendored kit without platform_docs.py builds: html-it's own quiet rows."""
    deck_mod = htmlit_deck.kit()["deck"]
    assert getattr(deck_mod, "NAME_DOCS", None), "htmlit_deck.kit() fills the kit's NAME_DOCS from the registry"
    monkeypatch.setattr(deck_mod, "NAME_DOCS", {})
    htmlit_deck.clear_build_cache()
    errors = htmlit_deck.check_story(htmlit_deck.with_product_docs(GOV), links=True).errors
    platform = [e for e in errors if e.startswith("platform: ")]
    for name in ("Delta Lake", "Apache Iceberg", "Lakeflow", "Lakehouse", "Lakebase", "Genie", "Agent Bricks",
                 "Databricks Apps"):
        assert f'platform: "{name}" has no docs link' in platform, (name, platform)
    # The Agentic work row's second name, whatever spelling the check reports (the kit expands AI/BI there).
    assert len(platform) == 9 and sum("dashboards" in e for e in platform) == 1, platform
    # Genie Ontology keeps html-it's own LAYER_DOCS link, the governance row its products' links.
    assert not any('"Genie Ontology"' in e or '"Unity Catalog"' in e for e in platform), platform


def test_without_links_check_story_behaves_as_before(monkeypatch, fresh_cache):
    """Ruling 1: the docs checks run only with ``links=True``, on the paths that normalise first. Every other caller
    (a person's line, text, layout or look save) keeps the default, so a stored deck with no docs or old-rule pages
    is never refused for them."""
    raw = copy.deepcopy(GOV)  # no docs at all, as every fixture and many stored decks
    assert htmlit_deck.check_story(raw).errors == []
    assert htmlit_deck.check_story(raw, links=False).errors == []
    assert any(e.startswith('products/0/docs: "Unity Catalog" must link') for e in
               htmlit_deck.check_story(raw, links=True).errors)
    wrong = htmlit_deck.with_product_docs(copy.deepcopy(GOV))
    wrong["products"][1]["docs"] = AWS_PAGES["Unity Catalog"]  # the old rule's page
    wrong["deck"]["docs_cloud"] = "gcp"
    assert htmlit_deck.check_story(wrong).errors == []
    on = htmlit_deck.check_story(wrong, links=True).errors
    assert 'deck/docs_cloud: must be "aws" or "azure"' in on
    deck_mod = htmlit_deck.kit()["deck"]
    assert getattr(deck_mod, "NAME_DOCS", None), "htmlit_deck.kit() fills the kit's NAME_DOCS from the registry"
    monkeypatch.setattr(deck_mod, "NAME_DOCS", {})
    htmlit_deck.clear_build_cache()
    normalised = htmlit_deck.with_product_docs(copy.deepcopy(GOV))
    assert htmlit_deck.check_story(normalised).errors == []
    assert any(e.startswith("platform: ") for e in htmlit_deck.check_story(normalised, links=True).errors)


# ---------------------------------------------------------------------------
# The prompt (contract C2 and C4)
# ---------------------------------------------------------------------------

NEW_DOCS_RULE = ('Name each product by a PRODUCT DOCS name where one fits. Tellr sets every docs link from the '
                 'name, so never write "docs". A product with no listed name shows without a link.')
CLOUD_RULE = ('Set "deck.docs_cloud": "azure" only when the REQUEST asks for Azure Databricks docs. Otherwise '
              'leave it out: the links go to the AWS docs.')


def test_the_prompt_carries_the_list_and_the_rule():
    prompt = htmlit_deck.build_prompt({"request": "x"})
    flat = " ".join(prompt.split())
    assert NEW_DOCS_RULE in flat
    assert CLOUD_RULE in flat
    assert 'Every product carries "docs"' not in flat
    assert "layer's page" not in flat
    assert "Layer pages" not in prompt
    listed = prompt[prompt.index("\n\nPRODUCT DOCS"):prompt.index("HTML-IT STORY GUIDE")]
    for name, _aws, _azure, aliases in _entries():
        assert name in listed, name
        for alias in aliases:
            assert alias in listed, (name, alias)
    for layer in LAYERS:
        assert not re.search(rf"^- {re.escape(layer)}:", listed, re.M), f"no layer line for {layer}"
    assert not re.search(re.escape(OLD_GOVERNANCE_LAYER_PAGE) + r"(?![\w-])", prompt), "no governance layer page"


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
    assert saved["products"] and [p.get("docs") for p in saved["products"]] == [
        htmlit_deck.docs_page(p["name"]) for p in saved["products"]]
    assert all(p["docs"].startswith(AWS_ROOT) for p in saved["products"])
    assert saved == _medium(htmlit_deck.with_product_docs(bare))


def test_a_revised_story_is_saved_with_docs_on_every_product(writer_env):
    writer_env.store(POV)
    revised = dict(copy.deepcopy(POV), title="New")
    run = writer_env.run(answers=[{"story": revised}], intent="edit")
    saved = htmlit_deck.load(run.session_id)["story"]
    assert saved["title"] == "New"
    assert all(p.get("docs") for p in saved["products"])


def test_a_docs_cloud_error_gets_the_retry_and_then_fails_the_turn(writer_env):
    bad = htmlit_deck.with_product_docs(copy.deepcopy(POV))
    bad["deck"]["docs_cloud"] = "gcp"
    error = 'deck/docs_cloud: must be "aws" or "azure"'
    run = writer_env.run(answers=[{"story": bad}, {"story": copy.deepcopy(bad)}], intent="build",
                         raises=htmlit_deck.HtmlitStoryNotBuiltError)
    assert run.model_calls == 2
    assert error not in run.prompts[0] and error in run.prompts[1]
    assert error in run.error.errors
    assert htmlit_deck.load(run.session_id) is None


# ---------------------------------------------------------------------------
# Every registry page loads (network)
# ---------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _reachable(host: str) -> bool:
    try:
        socket.create_connection((host, 443), timeout=8).close()
        return True
    except OSError:
        return False


def _get(url: str):
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (docs link check)"})
    try:
        with opener.open(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""


@pytest.mark.network
def test_every_registry_page_loads():
    """Each page answers 200 to a GET that does not follow redirects, and its title names its docs site (C1).

    An AWS title ends "| Databricks on AWS". A Microsoft Learn title ends "| Microsoft Learn" and names
    " - Azure Databricks"; some put a section breadcrumb between the two (Databricks SQL's overview reads
    "... - Azure Databricks - Databricks SQL | Microsoft Learn")."""

    def aws_title(title):
        return title.endswith("| Databricks on AWS")

    def azure_title(title):
        return title.endswith("| Microsoft Learn") and " - Azure Databricks" in title

    checks = []
    for name, aws, azure, _aliases in _entries():
        checks.append((name, aws, "docs.databricks.com", aws_title))
        if azure is not None:
            checks.append((name, azure, "learn.microsoft.com", azure_title))
    for host in {host for _, _, host, _ in checks}:
        if not _reachable(host):
            pytest.skip(f"{host} cannot be reached from here")
    failures = []
    for name, url, _host, title_ok in checks:
        status, body = _get(url)
        m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
        title = " ".join(_html.unescape(m.group(1)).split()) if m else ""
        if status != 200 or not title_ok(title):
            failures.append(f"{name}: {url} answered {status}, title {title!r}")
    assert not failures, "\n".join(failures)
