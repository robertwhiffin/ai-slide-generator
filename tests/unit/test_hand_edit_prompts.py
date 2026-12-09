"""Movable boxes, Task 11 (spec §7, rulings P9, C25, C26): what the builder, fixer and build
reviewer prompts must say about hand edits.

The stage marks the user's hand edits in the stored HTML: ``data-tellr-hand`` lists the
inline-style properties the user set on an element, and ``data-tellr-hand-made`` marks an element
the user made (a ``spacer`` is one a delete left behind). Three prompt changes state the rules:

* builder ``EDIT MODE`` (the only builder block that changes): keep every hand edit exactly
  unless the instruction is about it; a revise-after-review instruction never is; a spacer is an
  empty placeholder.
* fixer, a new ``HAND EDITS:`` block of its own, before ``DECK STYLE`` and outside it (C26), so
  it applies with or without a deck style: never change a hand edit; the inline-colour rule does
  not apply to one (and grants no inline paint); a finding only a hand edit could fix is answered
  with the original unchanged.
* build reviewer (C25: parked for the owner): ``evals/configs/build_reviewer/hand-edits.md`` is
  ``build_reviewer.INSTRUCTIONS`` byte for byte, ``\\n\\n``, and one ``HAND EDITS:`` block: report
  a hand edit's problems as any other, start such a message with exactly ``Hand edit: ``, never
  report a spacer. ``INSTRUCTIONS`` itself never changes (the ``LegacyV1PromptTransition`` source).

The phrase pins are short fragments of the brief's rules, matched over the block's backtick-free,
whitespace- and case-normalised text (``_plain``, as in ``test_ask_tellr_prompts.py``); the prompt
author writes the prose around them, and revisions keep every pinned phrase. The builder and fixer
pins run on both the candidate ``.md`` and the shipped ``INSTRUCTIONS``: in phase A (P1) only the
candidates hold them, and the shipped-prompt pins and the ``.md == INSTRUCTIONS`` pins are red
until the promote (phase B).

Offline; no model.
"""

from __future__ import annotations

import hashlib
import re

import pytest
import yaml

import src.core.database  # noqa: F401  (must be imported before other src.* modules)
from evals.harness.case import EVALS_DIR
from evals.harness.config import load_config, v1_baseline
from src.core.skills import build_reviewer, builder, fixer
from src.domain.hand_edits import HAND_EDIT_PREFIX
from tests.unit.test_ask_tellr_prompts import (
    BUILDER_EDIT_MODE_PHRASES,
    HEAD_BUILDER_BLOCKS,
    PROMOTED_EDIT_MODE_PHRASES,
)
from tests.unit.test_builder_deck_style_prompt import _INLINE_PAINT_PERMISSION, NEG

CONFIG_NAME = "hand-edits"
ROLES = ("builder", "fixer", "build_reviewer")

#: sha256 of ``build_reviewer.INSTRUCTIONS`` at 868ef82e (C25: it never changes).
HEAD_BUILD_REVIEWER_INSTRUCTIONS = (
    "31172924f92d36d4c4bd6ad2f93571750754dfe47da241846a7085a0f61d918e")

#: sha256 of every fixer block at 868ef82e, in order (``\n\n``-separated). The HAND EDITS block is
#: added before DECK STYLE; none of these changes.
HEAD_FIXER_BLOCKS = (
    ("opening", "e3517efb96c04ead15e7598c8e5fc64e9ce5dfc7877127d0f0c67e62d4f5b9d5"),
    ("disposition", "06079940bec2f5bc15ffce5d072eaf41110629683e2f6b5aa5f1c44848715ef4"),
    ("input", "eb83cb559b8d0542b8b671deb4d45630d2a8c7c42bc4f36560fea2686b8210ef"),
    ("output", "4c0ddd855b0e2d90dbf5d73ce8adce9961b8af863acf49ab806e79474e42f990"),
    ("editing_rules", "d812cc5abcbc336983a5b56cf82463a19b8b84cfdfae203d0405e77ebed37d91"),
    ("return_replacement_html", "ac219adec5bae00dbb33116fe2f420b241935e7f0bd51aaf84ccc9985a85aa1e"),
    ("follow_these_rules", "067ab66b4160784ec5dcf44425b96eb64f2b32a95b8e71f24ca67b42c984b52b"),
    ("unsupported_operations", "81783dc831b4600a9b7b6d7ee2d9a61ee54c8ddcfa08af54ce66a3383ea923e5"),
    ("deck_style", "4bd2dfe5251892a8ac82ea1943b1096d071b4b1eec1dd420b8a16cb72f39db22"),
)
FIXER_DECK_STYLE_HEADING = "DECK STYLE (when deck_style is present):"


def _plain(text: str) -> str:
    """Whitespace-collapsed, lower-cased text with markdown backticks removed."""
    return re.sub(r"\s+", " ", text.replace("`", "")).strip().lower()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _block(prompt: str, heading: str) -> str:
    blocks = [b for b in prompt.split("\n\n") if b.startswith(heading)]
    assert len(blocks) == 1, f"expected exactly one {heading!r} block, found {len(blocks)}"
    return blocks[0]


def _md_path(role: str):
    return EVALS_DIR / "configs" / role / f"{CONFIG_NAME}.md"


def _md(role: str) -> str:
    path = _md_path(role)
    assert path.is_file(), f"missing {path}"
    return path.read_bytes().decode()


SHIPPED = {"builder": builder.INSTRUCTIONS, "fixer": fixer.INSTRUCTIONS}


def _prompt(role: str, source: str) -> str:
    return SHIPPED[role] if source == "INSTRUCTIONS" else _md(role)


SOURCES = ("candidate", "INSTRUCTIONS")


# =========================================================================== builder EDIT MODE

BUILDER_HAND_PHRASES = (
    # Elements carrying either marker are the user's hand edits ...
    "data-tellr-hand or data-tellr-hand-made",
    "are the user's hand edits",
    # ... kept, with their listed style properties and both markers, exactly as written ...
    "their listed style properties and both markers exactly as written",
    # ... unless the user's instruction is about them: pointed at, or plainly named.
    "unless the user's instruction is about them",
    "pointed at, or the instruction plainly names them",
    # A spacer is an empty placeholder: keep it, never fill it.
    'data-tellr-hand-made="spacer"',
    "is an empty placeholder",
    "never put content in it",
)

#: The revise-after-review instruction (graph nodes' prefix) is never about a hand edit.
REVISE_RULE = re.compile(
    r"an instruction that begins\W+revise this slide so it no longer fails review:\W+"
    r"is never about them")


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("phrase", BUILDER_HAND_PHRASES)
def test_the_builder_edit_mode_block_states_the_hand_edit_rule(source, phrase):
    block = _plain(_block(_prompt("builder", source), "EDIT MODE"))
    assert phrase in block, f"{source}: EDIT MODE block lacks {phrase!r}"


@pytest.mark.parametrize("source", SOURCES)
def test_the_builder_edit_mode_block_says_a_revise_instruction_is_never_about_them(source):
    block = _plain(_block(_prompt("builder", source), "EDIT MODE"))
    assert REVISE_RULE.search(block), f"{source}: EDIT MODE block lacks the revise rule"


def test_the_revise_rule_quotes_the_graph_s_own_prefix():
    """The prompt names the instruction the deck re-review really sends."""
    from src.services.graph import nodes

    prefix = _plain(nodes._REVIEW_EDIT_INSTRUCTION_PREFIX)
    assert prefix == "revise this slide so it no longer fails review:"
    assert prefix in _plain(_block(_md("builder"), "EDIT MODE"))


@pytest.mark.parametrize("phrase", BUILDER_EDIT_MODE_PHRASES + PROMOTED_EDIT_MODE_PHRASES)
def test_the_candidate_edit_mode_block_keeps_every_ask_tellr_rule(phrase):
    """``test_ask_tellr_prompts.py`` pins these on the shipped prompt; the candidate keeps them."""
    assert phrase in _plain(_block(_md("builder"), "EDIT MODE")), phrase


def test_the_candidate_builder_changes_only_the_edit_mode_block():
    blocks = _md("builder").split("\n\n")
    present = {_sha(b) for b in blocks}
    changed = [name for name, h in HEAD_BUILDER_BLOCKS.items() if h not in present]
    assert not changed, f"builder blocks other than EDIT MODE changed: {changed}"
    new = [b.split("\n", 1)[0] for b in blocks if _sha(b) not in HEAD_BUILDER_BLOCKS.values()]
    assert len(new) == 1 and new[0].startswith("EDIT MODE"), f"new builder blocks: {new}"


# =========================================================================== fixer HAND EDITS

FIXER_HAND_PHRASES = (
    # Never change a hand-listed property, any part of a hand-made element, or the markers.
    "never change a property listed in data-tellr-hand",
    "any part of an element with data-tellr-hand-made, or the markers",
    # The inline-colour rule's exception, stated as "does not apply to" (P9).
    "the rule against inline colour, background and border colour does not apply to",
    # A finding only a hand edit could fix: the original, unchanged.
    "if a finding can only be fixed by changing a hand edit, return the original unchanged",
)


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("phrase", FIXER_HAND_PHRASES)
def test_the_fixer_hand_edits_block_states_the_rule(source, phrase):
    block = _plain(_block(_prompt("fixer", source), "HAND EDITS:"))
    assert phrase in block, f"{source}: HAND EDITS block lacks {phrase!r}"


@pytest.mark.parametrize("source", SOURCES)
def test_the_fixer_hand_edits_block_grants_no_inline_paint(source):
    """Its exception lifts the inline-colour rule from hand edits; it never permits paint."""
    block = _plain(_block(_prompt("fixer", source), "HAND EDITS:"))
    for m in _INLINE_PAINT_PERMISSION.finditer(block):
        context = block[max(0, m.start() - 30): m.end()]
        assert re.search(NEG, context), (
            f"{source}: HAND EDITS block permits inline paint: {context!r}")


@pytest.mark.parametrize("source", SOURCES)
def test_the_fixer_hand_edits_block_stands_before_and_outside_deck_style(source):
    """C26: a rule inside DECK STYLE is skipped on every deck without a deck style."""
    blocks = _prompt("fixer", source).split("\n\n")
    hand = [i for i, b in enumerate(blocks) if b.startswith("HAND EDITS:")]
    deck = [i for i, b in enumerate(blocks) if b.startswith(FIXER_DECK_STYLE_HEADING)]
    assert len(hand) == 1 and len(deck) == 1, (hand, deck)
    assert hand[0] < deck[0], "HAND EDITS comes before DECK STYLE"
    assert "data-tellr-hand" not in blocks[deck[0]], "no hand-edit rule inside DECK STYLE"


@pytest.mark.parametrize("source", SOURCES)
def test_the_fixer_only_gains_the_hand_edits_block(source):
    """DECK STYLE and every other HEAD block stay byte-identical and in order."""
    blocks = _prompt("fixer", source).split("\n\n")
    rest = [_sha(b) for b in blocks if not b.startswith("HAND EDITS:")]
    assert rest == [h for _, h in HEAD_FIXER_BLOCKS], (
        "the fixer prompt changed outside its HAND EDITS block")
    assert len(blocks) == len(HEAD_FIXER_BLOCKS) + 1


def test_the_candidate_fixer_keeps_its_prose_rules():
    """``test_skill_prose.py`` pins these on the shipped prompt; the candidate keeps them."""
    text = _md("fixer")
    assert "MINIMAL" in text
    assert "1280x720" not in text


# =========================================================================== build reviewer

REVIEWER_HAND_PHRASES = (
    # Report a hand edit's problems as any other.
    "report problems a hand edit causes as you would any other",
    # Start the message with exactly the prefix when the finding is about one, or caused by one.
    "start the message with exactly",
    "a property listed in data-tellr-hand",
    "an element with data-tellr-hand-made",
    "or is caused by one",
    # Never report a spacer.
    "never report a spacer",
)


def _reviewer_hand_block() -> str:
    md = _md("build_reviewer")
    head = build_reviewer.INSTRUCTIONS + "\n\n"
    assert md.startswith(head), "the candidate does not start with the v1 INSTRUCTIONS"
    return md[len(head):]


def test_build_reviewer_instructions_never_change():
    """C25: ``INSTRUCTIONS`` is the v1 composite and the v1->v2 transition's source."""
    assert _sha(build_reviewer.INSTRUCTIONS) == HEAD_BUILD_REVIEWER_INSTRUCTIONS


def test_the_build_reviewer_candidate_is_instructions_plus_one_hand_edits_block():
    block = _reviewer_hand_block()
    assert block.startswith("HAND EDITS:"), block[:40]
    assert "\n\n" not in block, "exactly one block follows INSTRUCTIONS"


@pytest.mark.parametrize("phrase", REVIEWER_HAND_PHRASES)
def test_the_build_reviewer_hand_edits_block_states_the_rule(phrase):
    assert phrase in _plain(_reviewer_hand_block()), f"HAND EDITS block lacks {phrase!r}"


def test_the_build_reviewer_block_names_the_exact_prefix():
    """Case and the trailing space matter: the graph routes on ``HAND_EDIT_PREFIX`` exactly."""
    text = re.sub(r"\s+", " ", _reviewer_hand_block().replace("`", ""))
    rule = re.compile(r"(?i:start the message with exactly)\W*" + re.escape(HAND_EDIT_PREFIX))
    assert rule.search(text), f"the block does not give the prefix {HAND_EDIT_PREFIX!r} exactly"


# =========================================================================== the eval configs

@pytest.mark.parametrize("role", ["builder", "fixer"])
def test_the_config_prompt_file_is_the_instructions_byte_for_byte(role):
    """Phase B: the promoted INSTRUCTIONS are the measured candidate, byte for byte."""
    assert _md(role).encode() == SHIPPED[role].encode()


@pytest.mark.parametrize("role", ROLES)
def test_the_config_file_sets_only_its_four_keys(role):
    path = EVALS_DIR / "configs" / role / f"{CONFIG_NAME}.yaml"
    assert path.is_file(), f"missing {path}"
    text = path.read_text()
    assert text.startswith("#"), "the config opens with a header comment"
    assert yaml.safe_load(text) == {
        "agent_key": role, "name": f"{role}-hand-edits", "base": "v1",
        "prompt_file": f"{CONFIG_NAME}.md"}


@pytest.mark.parametrize("role", ROLES)
def test_the_config_loads_for_its_role_and_changes_only_the_prompt(role):
    path = EVALS_DIR / "configs" / role / f"{CONFIG_NAME}.yaml"
    assert path.is_file(), f"missing {path}"
    cfg = load_config(path)
    assert cfg.agent_key == role
    assert cfg.name == f"{role}-hand-edits"
    assert cfg.content.prompt_text == _md(role)
    assert cfg.image_tool is False and cfg.data_tools is False
    base = v1_baseline(role).content
    assert cfg.content.model_copy(update={"prompt_text": ""}) == base.model_copy(
        update={"prompt_text": ""}), "the config changes more than the prompt"
