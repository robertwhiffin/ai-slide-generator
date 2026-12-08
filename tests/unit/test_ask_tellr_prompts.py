"""Ask Tellr, Task 5: what the architect and builder prompts must say about an edit.

The user points at parts of a slide; an Agent-mode update of an existing slide starts from its
stored HTML. Three blocks state the rules, each read from its own ``\\n\\n`` block:

* architect ``EDITING``: an update carries ``instruction``, what to change on that slide;
* architect ``STAGE SLIDE``: ``pointed_elements`` are what the message is about;
* builder ``EDIT MODE`` (a new block): edit ``current_html`` as it stands, inside the pointed
  elements, and never output the mark.

The phrase pins are short fragments of the rules the brief states, matched over the block's
backtick-free, whitespace- and case-normalised text (``_plain``, as in
``test_architect_edit_prompt.py``). The prompt author writes the prose around them, and later
prompt revisions keep every pinned phrase (ruling W2).

The brief changes the architect only in EDITING and STAGE SLIDE, and the builder only by adding
EDIT MODE, so every other HEAD block stays byte-identical (sha256 literals of the HEAD blocks at
71e38859, copied by hand; the architect's are a superset of ``HEAD_UNCHANGED_BLOCK_HASHES``).
Each ``evals/configs/<role>/ask-tellr.md`` is the role's ``INSTRUCTIONS`` byte for byte, and its
``ask-tellr.yaml`` changes nothing but the prompt. Since movable boxes (Task 11) the builder's
shipped prompt is ``evals/configs/builder/hand-edits.md`` (pinned by
``tests/unit/test_hand_edit_prompts.py``), so its ``ask-tellr.md`` is pinned as the historical
Ask Tellr prompt, by sha256; the EDIT MODE pins here still hold on the shipped prompt.
"""

from __future__ import annotations

import hashlib
import re

import pytest

import src.core.database  # noqa: F401  (must be imported before other src.* modules)
from evals.harness.case import EVALS_DIR
from evals.harness.config import load_config, v1_baseline
from src.core.skills.architect import INSTRUCTIONS as ARCHITECT
from src.core.skills.builder import INSTRUCTIONS as BUILDER

CONFIG_NAME = "ask-tellr"


def _plain(text: str) -> str:
    """Whitespace-collapsed, lower-cased text with markdown backticks removed."""
    return re.sub(r"\s+", " ", text.replace("`", "")).strip().lower()


def _block(prompt: str, heading: str) -> str:
    blocks = [b for b in prompt.split("\n\n") if b.startswith(heading)]
    assert len(blocks) == 1, f"expected exactly one {heading!r} block, found {len(blocks)}"
    return blocks[0]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# =========================================================================== architect EDITING

ARCHITECT_EDITING_PHRASES = (
    # An update carries instruction: one or two plain sentences on what to change there.
    "an update carries instruction",
    "one or two plain sentences saying what to change on that slide",
    # It names the pointed parts where there are any ("the title", "the three boxes").
    "it names the pointed parts where there are any",
    # Left out only when the user asks to start the slide over ("redo this slide completely").
    "leave instruction out only when the user asks to start the slide over",
    # A layout change of an existing slide is an instructed update, not a replace.
    "a layout change to an existing slide is an instructed update, not a replace",
    # The update's slides[0] still describes the whole slide after the change.
    "slides[0] entry still describes the whole slide after the change",
)


@pytest.mark.parametrize("phrase", ARCHITECT_EDITING_PHRASES)
def test_the_architect_editing_block_states_the_instruction_rule(phrase):
    assert phrase in _plain(_block(ARCHITECT, "EDITING")), f"EDITING block lacks {phrase!r}"


# =========================================================================== architect STAGE SLIDE

ARCHITECT_STAGE_PHRASES = (
    # When the payload carries pointed_elements, the user pointed at those parts of the stage
    # slide and the message is about them.
    "when the payload carries pointed_elements",
    "the user pointed at those parts of the stage slide",
    "the message is about them",
    # The change is an instructed update of the stage slide, and nothing else on it changes.
    "the change is an instructed update of the stage slide",
    "nothing else on the slide changes",
)


@pytest.mark.parametrize("phrase", ARCHITECT_STAGE_PHRASES)
def test_the_architect_stage_slide_block_states_the_pointed_rule(phrase):
    assert phrase in _plain(_block(ARCHITECT, "STAGE SLIDE\n")), (
        f"STAGE SLIDE block lacks {phrase!r}")


# =========================================================================== builder EDIT MODE

BUILDER_EDIT_MODE_PHRASES = (
    # When the payload carries current_html, you are editing an existing slide.
    "when the payload carries current_html, you are editing an existing slide",
    # Return current_html with only the change edit_instruction asks for ...
    "return current_html with only the change edit_instruction asks for",
    # ... and current_scripts unchanged unless the instruction concerns a chart.
    "current_scripts unchanged unless the instruction concerns a chart",
    # The pointed elements reach the builder only as marks in current_html (Addendum Task 4).
    "elements marked data-tellr-pointed are what the user pointed at",
    # Change only them and their contents, unless the instruction plainly names their container.
    "change only them and their contents",
    "unless the instruction plainly names their container",
    # Keep everything else exactly as written, handles included.
    "keep every other element, attribute, class, inline style and handle exactly as written",
    # A user-asked colour, size or font may be an inline style on the pointed elements only,
    # overriding the deck-style rule against inline colour for this edit.
    "when the instruction asks for a specific colour, size or font",
    "as an inline style on the pointed elements only",
    "this overrides the deck-style rule against inline colour for this edit",
    # slide_spec is context.
    "slide_spec is context",
    # The mark never comes back.
    "never output data-tellr-pointed",
)


@pytest.mark.parametrize("phrase", BUILDER_EDIT_MODE_PHRASES)
def test_the_builder_edit_mode_block_states_the_rule(phrase):
    assert phrase in _plain(_block(BUILDER, "EDIT MODE")), f"EDIT MODE block lacks {phrase!r}"


#: Rules the promoted EDIT MODE block carries beyond the brief's list, each measured with it
#: (Task 5 review): pinned so that a later revision cannot drop one unnoticed.
PROMOTED_EDIT_MODE_PHRASES = (
    # Edit mode wins where the blocks differ; the other blocks still say how to build the change.
    "in edit mode these rules take precedence over every other block where they differ",
    # An unmarked current_html (a deck-level review edit, Task 3) is about the whole slide.
    "when no element is marked, the instruction is about the whole slide",
    # Ruling W16: no asides on an edit; the stored talk track and notes stay.
    "presenter text and source line do not apply: write no asides",
    "the slide keeps its own talk track and speaker notes",
    # Revision R1: a shortening keeps every point.
    "keep every point it makes and cut words, not points",
)


@pytest.mark.parametrize("phrase", PROMOTED_EDIT_MODE_PHRASES)
def test_the_builder_edit_mode_block_keeps_its_promoted_rules(phrase):
    assert phrase in _plain(_block(BUILDER, "EDIT MODE")), f"EDIT MODE block lacks {phrase!r}"


def test_edit_mode_is_its_own_block():
    blocks = [b for b in BUILDER.split("\n\n") if "edit mode" in _plain(b.splitlines()[0])]
    assert len(blocks) == 1, f"expected one block headed EDIT MODE, found {len(blocks)}"
    assert blocks[0].startswith("EDIT MODE")


# =========================================================================== nothing else moved

#: Every HEAD architect block but EDITING and STAGE SLIDE (the two the brief changes).
HEAD_ARCHITECT_OTHER_BLOCKS = {
    "opening": "345a85e933fd76a597e00695029c5098e9de1534574c258d01689bcf36532034",
    "intent_classification": "dccff17eb03ebe5c411b07ec48cc8594aba6a617fc16288f1c9229550cd7d500",
    "payload_rules": "d07be9efae1e9d166e870a6a61e15fef1934751681383eb4f07e5b5115effd9d",
    "data_sources": "b0e82dc6c9a2a858a3eb7721e5e1667b73bb0da9f0c6b5d00b6a3ce13afdfeec",
    "read_only_tools": "074a4ca0c675f91317c261e133f5e9e8ddac33c533855db76cf7b4dd6eb833c4",
    "design_systems": "4e4661d1287817ce62cccee3c556f3622308ec9457c2b070d9cba5ecd8f776bf",
    "deckspec_construction": "1beac208b08cfe80d0ca0baa9c52cd60ca43885a55e394740efa2b9af59b46c3",
    "deck_scale_and_structure": "161e424a42a9641fad78a2574897a95bc40e513d41d8ea901d37bf7b0547e732",
    "vary_the_exhibits": "03ae83369a7f25f30df8a789b3f0ea09011cfaf8b635ceb3c5ca7f130c3da7b8",
    "slidespec_fields": "96ccd2ce7e8b332243dbef4add8d762be19b8481cce1b152522831c0c3a9ac39",
    "visual_template_binding": "fafdaf6804ae9ec67e5a36d6c4f2c5a5743694ce02abd0f4ed3467ec7cbda981",
    "deck_style": "ce60f1fcbf45deb8d0e12d8e5461fee599929643226e0ceb1648b58458b8ed67",
    "slide_numbers": "dc3945f4a6cbb04ad4f3816d054a6a91c4de564b1663d643c9bbefbf0f46e38f",
    "closing": "4b4000313dfac2e346b4b524a6dab465eca1d9316b227e0374c17d1517e54d7b",
}

#: Every HEAD builder block: EDIT MODE is added beside them, and none of them changes.
HEAD_BUILDER_BLOCKS = {
    "opening": "0abef850e395016a4ceb0bdb4e88d576e0d4844b393f69ae4b315f2db543ac3d",
    "input": "9169b9fa92918a20a16535925ad8e2b62842033a114c50809936ba2106694cca",
    "output": "67bc26dc2621a721dd9792c9da6617fc74e3326218624fd51757e088a1f9e4b7",
    "check_for_data": "6fb3865e3bfbdd98cf9b1fab2d899bb0a16d6477c34d9c07ac8eaf864b76f750",
    "source_line": "e8e97d601acb587954786ce634cce4f359c35f4c04a3b3230a6a261aad19549d",
    "slide_content_rules": "5931cc638e6039fe689eb9dd8bc70353eab45407ab50ab95a965ba8b8ac8e3fb",
    "chart_rules": "5274d6674034aec71e4db41e3b98cb760b4476588a65f245a413f6fdabab5d30",
    "data_absent_fallback": "4e467200d5069930eefe528e597438740202501f948f16bf358d13290d6edbb0",
    "presenter_text": "29f668ed26f4e3b6b48ec977c3940b20d67f2e45dc4084e3d96062d3a9b61a65",
    "bound_template_section": "9cd37a622810bf15755ad2d96695798230177a8da110ce75480819f36a4907e1",
    "no_bound_section": "2b76712cf850b8cf6d8de0de94cb8bb71233c038cd9b6059094dee814b2d289f",
    "deck_style": "2f99e8cbd607bdc871e20308f5ca7f065184c179e50b4d18a82d7cd22b8c988e",
    "html_rules": "88f7be255e7db07215029ae6e2825a0e3e5280847234b4a7cc46fb3fa1ff6c5d",
    "image_rules": "ec45bf78eac4edc2951c41d1e7813f4cd4248092f9405c149797b0a4f03bdb25",
}


def test_the_architect_changes_only_editing_and_stage_slide():
    present = {_sha(b) for b in ARCHITECT.split("\n\n")}
    changed = [name for name, h in HEAD_ARCHITECT_OTHER_BLOCKS.items() if h not in present]
    assert not changed, f"architect blocks outside EDITING and STAGE SLIDE changed: {changed}"
    headings = [b.split("\n", 1)[0] for b in ARCHITECT.split("\n\n")]
    assert len(headings) == len(HEAD_ARCHITECT_OTHER_BLOCKS) + 2, (
        f"the architect prompt gained or lost a block: {headings}")


def test_the_builder_only_gains_the_edit_mode_block():
    blocks = BUILDER.split("\n\n")
    present = {_sha(b) for b in blocks}
    changed = [name for name, h in HEAD_BUILDER_BLOCKS.items() if h not in present]
    assert not changed, f"builder blocks other than EDIT MODE changed: {changed}"
    new = [b.split("\n", 1)[0] for b in blocks if _sha(b) not in HEAD_BUILDER_BLOCKS.values()]
    assert len(new) == 1 and new[0].startswith("EDIT MODE"), f"new builder blocks: {new}"


# =========================================================================== the eval configs

ROLES = {"architect": ARCHITECT, "builder": BUILDER}

#: The roles whose shipped prompt is still their ``ask-tellr`` config's.
SHIPPED_ROLES = ("architect",)

#: sha256 of ``evals/configs/builder/ask-tellr.md``: the Ask Tellr builder prompt as measured and
#: promoted (content 6acada96). The shipped builder prompt has since gained the hand-edit rules
#: (evals/configs/builder/hand-edits.yaml, movable boxes Task 11), and
#: ``tests/unit/test_hand_edit_prompts.py`` pins that config to ``INSTRUCTIONS``; this keeps the
#: Ask Tellr prompt pinned as the historical one it measured.
HISTORICAL_BUILDER_ASK_TELLR_SHA256 = (
    "0bea789eb3585601cee0fee43e28080588c4b53b179733ac1c7059c65884f95d")


def _prompt_file(role: str):
    md = EVALS_DIR / "configs" / role / f"{CONFIG_NAME}.md"
    assert md.is_file(), f"missing {md}"
    return md


@pytest.mark.parametrize("role", SHIPPED_ROLES)
def test_the_config_prompt_file_is_the_instructions_byte_for_byte(role):
    assert _prompt_file(role).read_bytes() == ROLES[role].encode()


def test_the_builder_config_prompt_file_is_the_historical_ask_tellr_prompt():
    data = _prompt_file("builder").read_bytes()
    assert hashlib.sha256(data).hexdigest() == HISTORICAL_BUILDER_ASK_TELLR_SHA256


@pytest.mark.parametrize("role", sorted(ROLES))
def test_the_config_loads_for_its_role_and_changes_only_the_prompt(role):
    path = EVALS_DIR / "configs" / role / f"{CONFIG_NAME}.yaml"
    assert path.is_file(), f"missing {path}"
    cfg = load_config(path)
    assert cfg.agent_key == role
    expected = (ROLES[role] if role in SHIPPED_ROLES
                else _prompt_file(role).read_bytes().decode())
    assert cfg.content.prompt_text == expected
    if role not in SHIPPED_ROLES:
        assert _sha(cfg.content.prompt_text) == HISTORICAL_BUILDER_ASK_TELLR_SHA256
    base = v1_baseline(role).content
    assert cfg.content.model_copy(update={"prompt_text": ""}) == base.model_copy(
        update={"prompt_text": ""}), "the config changes more than the prompt"
