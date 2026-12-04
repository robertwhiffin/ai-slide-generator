"""Task 4: the html-it turn keys, the kind loader, and the analyst's synthesis.

This module's name contains ``htmlit``, so R1's autouse fixture leaves
``htmlit_deck.session_kind`` real here (PLAN-CORRECTIONS C12). No test below may
reach the real ``load_deck_kind``: each passes ``kind_loader=`` or patches
``builder_module.load_deck_kind`` itself.
"""

import typing

import pytest

from src.services import htmlit_deck
from src.services.graph import builder as builder_module
from src.services.graph import state as st
from src.services.graph.builder import invoke_graph
from src.services.graph.state import scoped, scoped_vals, turn_scoped_concat
from tests.unit.conftest_graph import graph_env  # noqa: F401  (the fixture)
from tests.unit.test_graph_builder import fake_graph  # noqa: F401  (the fixture)

NEW = {
    "htmlit_deck": False,
    "user_request": "",
    "htmlit_saved": None,
    "analyst_synthesis": [],
    "htmlit_changes": None,
}


def _slides(factory, session_id):
    return "slides"


def _htmlit(factory, session_id):
    return "htmlit"


# ---------------------------------------------------------------------------
# The state contract
# ---------------------------------------------------------------------------


def test_the_five_keys_are_registered_with_their_empty_values():
    for key, empty in NEW.items():
        assert key in st._EMPTY_FOR, key
        assert st._EMPTY_FOR[key] == empty, key
        # The type matters too: htmlit_deck must read a bool, not a falsy None.
        assert type(st._EMPTY_FOR[key]) is type(empty), key
        assert scoped_vals({"turn_id": "t"}, key) == empty


def test_graph_state_declares_them_and_only_synthesis_concatenates():
    hints = typing.get_type_hints(st.GraphState, include_extras=True)
    for key in NEW:
        assert key in st.GraphState.__annotations__, key
    # analyst_synthesis is written once per analyst round, so it carries the
    # turn-scoped concat reducer; the other four are single-writer keys.
    assert getattr(hints["analyst_synthesis"], "__metadata__", ()) == (turn_scoped_concat,)
    for key in ("htmlit_deck", "user_request", "htmlit_saved", "htmlit_changes"):
        assert not getattr(hints[key], "__metadata__", ()), key
    merged = turn_scoped_concat(scoped("t", ["one"]), scoped("t", ["two"]))
    assert scoped_vals({"turn_id": "t", "analyst_synthesis": merged}, "analyst_synthesis") == [
        "one",
        "two",
    ]


# ---------------------------------------------------------------------------
# invoke_graph seeds the turn
# ---------------------------------------------------------------------------


def test_invoke_graph_seeds_the_keys_from_the_turn(fake_graph):
    invoke_graph("sess-42", {"architect_message": "Build a churn deck"}, kind_loader=_htmlit)
    state = fake_graph.calls[0]["state"]
    turn_id = state["turn_id"]
    # Written as this turn's wrappers, so scoped_vals reads them and a later
    # turn cannot inherit them.
    assert state["htmlit_deck"] == scoped(turn_id, True)
    assert state["user_request"] == scoped(turn_id, "Build a churn deck")
    assert state["htmlit_saved"] == scoped(turn_id, None)
    assert scoped_vals(state, "htmlit_deck") is True
    assert scoped_vals(state, "user_request") == "Build a churn deck"


def test_a_slides_deck_reads_false(fake_graph):
    invoke_graph("sess-42", {"architect_message": "x"}, kind_loader=_slides)
    state = fake_graph.calls[0]["state"]
    # The wrapper itself, written on every turn: an absent key would also read False.
    assert state["htmlit_deck"] == scoped(state["turn_id"], False)
    assert scoped_vals(state, "htmlit_deck") is False


def test_a_seeded_htmlit_flag_is_overwritten_by_the_lookup(fake_graph):
    invoke_graph(
        "sess-42",
        {"architect_message": "x", "htmlit_deck": scoped("stale-turn", True)},
        kind_loader=_slides,
    )
    state = fake_graph.calls[0]["state"]
    assert state["htmlit_deck"] == scoped(state["turn_id"], False)


@pytest.mark.parametrize(
    "initial",
    [None, {}, {"stage_slide": None}, {"architect_message": None}],
    ids=["no-initial", "empty", "no-message-key", "message-none"],
)
def test_user_request_is_empty_without_a_message(fake_graph, initial):
    invoke_graph("sess-42", initial, kind_loader=_slides)
    state = fake_graph.calls[0]["state"]
    assert state["user_request"] == scoped(state["turn_id"], "")


def test_the_loader_gets_the_session_factory_and_id(fake_graph):
    seen = []
    invoke_graph("sess-42", {}, kind_loader=lambda f, s: seen.append((f, s)) or "slides")
    assert len(seen) == 1
    factory, session_id = seen[0]
    # The factory itself (what get_session_local() returns), not the getter.
    assert factory is builder_module.get_session_local()
    assert session_id == "sess-42"


def test_the_kind_is_read_after_the_pin_and_the_root(fake_graph):
    order = []

    def pin(factory, sid):
        order.append("pin")
        return 1

    def root(factory, sid):
        order.append("root")
        return sid

    def kind(factory, sid):
        order.append("kind")
        return "slides"

    invoke_graph("sess-42", {}, pin_loader=pin, root_loader=root, kind_loader=kind)
    assert order == ["pin", "root", "kind"]


def test_a_missing_pin_fails_before_the_kind_is_read(fake_graph):
    seen = []

    class PinMissing(Exception):
        pass

    def pin(factory, sid):
        raise PinMissing(sid)

    with pytest.raises(PinMissing):
        invoke_graph(
            "sess-42",
            {},
            pin_loader=pin,
            kind_loader=lambda f, s: seen.append(s) or "slides",
        )
    assert seen == []
    assert fake_graph.calls == []


def test_no_kind_loader_means_the_builder_module_global_at_call_time(fake_graph, monkeypatch):
    seen = []

    def patched(factory, sid):
        seen.append((factory, sid))
        return "htmlit"

    # Patched AFTER import: only a call-time lookup of builder.load_deck_kind
    # reaches this function (a default bound at definition time would not).
    monkeypatch.setattr(builder_module, "load_deck_kind", patched, raising=False)
    invoke_graph("sess-42", {"architect_message": "x"})
    assert seen == [(builder_module.get_session_local(), "sess-42")]
    state = fake_graph.calls[0]["state"]
    assert state["htmlit_deck"] == scoped(state["turn_id"], True)


def test_kind_loader_none_is_the_same_as_omitting_it(fake_graph, monkeypatch):
    seen = []
    monkeypatch.setattr(
        builder_module,
        "load_deck_kind",
        lambda f, s: seen.append(s) or "slides",
        raising=False,
    )
    invoke_graph("sess-42", {}, kind_loader=None)
    assert seen == ["sess-42"]


def test_the_builder_default_is_htmlit_decks_loader():
    # The production default the fallback reaches is Task 3's loader.
    assert builder_module.load_deck_kind is htmlit_deck.load_deck_kind


def test_invoke_graph_fails_closed_when_the_kind_lookup_fails(fake_graph):
    def boom(factory, sid):
        raise htmlit_deck.HtmlitKindUnavailableError("db down")

    with pytest.raises(htmlit_deck.HtmlitKindUnavailableError):
        invoke_graph("sess-42", {"architect_message": "x"}, kind_loader=boom)
    assert fake_graph.calls == []


# ---------------------------------------------------------------------------
# The analyst's synthesis
# ---------------------------------------------------------------------------


def test_the_analyst_writes_the_message_it_hands_the_architect(graph_env):
    from src.domain.skill_io import AnalystOutput
    from src.services.graph.nodes import data_analyst_node

    graph_env.skills.set("data_analyst", AnalystOutput(outcome="missing_data", gap="no churn table"))
    state = graph_env.state(architect_message="DATA REQUEST: churn")
    updates = data_analyst_node(state)
    assert "no churn table" in updates["architect_message"]
    assert updates["analyst_synthesis"] == scoped(state["turn_id"], [updates["architect_message"]])
    merged = {**state, **updates}
    assert scoped_vals(merged, "analyst_synthesis") == [updates["architect_message"]]


def test_two_rounds_in_one_turn_give_two_entries_and_a_new_turn_starts_fresh(graph_env):
    from src.domain.skill_io import AnalystOutput
    from src.services.graph.nodes import data_analyst_node

    def apply(state, updates):
        # The graph's reducers for the two concat keys, applied by hand.
        out = {**state, **updates}
        for key in ("analyst_synthesis", "analyst_rounds", "analyst_figures"):
            if key in updates:
                out[key] = turn_scoped_concat(state.get(key), updates[key])
        return out

    graph_env.skills.set("data_analyst", AnalystOutput(outcome="missing_data", gap="gap one"))
    state = graph_env.state(architect_message="DATA REQUEST: first")
    first = data_analyst_node(state)
    state = apply(state, first)

    graph_env.skills.set("data_analyst", AnalystOutput(outcome="missing_data", gap="gap two"))
    state["architect_message"] = "DATA REQUEST: second"
    second = data_analyst_node(state)
    state = apply(state, second)

    assert first["architect_message"] != second["architect_message"]
    assert scoped_vals(state, "analyst_synthesis") == [
        first["architect_message"],
        second["architect_message"],
    ]

    graph_env.skills.set("data_analyst", AnalystOutput(outcome="missing_data", gap="gap three"))
    state["turn_id"] = "turn-2"
    state["architect_message"] = "DATA REQUEST: third"
    assert scoped_vals(state, "analyst_synthesis") == []
    third = data_analyst_node(state)
    state = apply(state, third)
    assert scoped_vals(state, "analyst_synthesis") == [third["architect_message"]]


def test_the_rounds_cap_writes_an_empty_synthesis(graph_env):
    from src.services.graph.nodes import MAX_ANALYST_ROUNDS_PER_TURN, data_analyst_node

    state = graph_env.state(architect_message="DATA REQUEST: x")
    state["analyst_rounds"] = scoped(state["turn_id"], [{"answers": 1}] * MAX_ANALYST_ROUNDS_PER_TURN)
    updates = data_analyst_node(state)
    # C7: the key itself, as this turn's empty list. scoped_vals of an absent key
    # also reads [], so asserting through it would pass before the change.
    assert updates["analyst_synthesis"] == scoped(state["turn_id"], [])
    assert graph_env.skills.calls_for("data_analyst") == []
