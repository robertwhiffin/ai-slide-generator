# html-it general decks at reference quality: design

Date: 2026-12-16. Branch `feat/htmlit-tellr-export` (GitHub pull request #416, draft), base `8ec0375a`.
Approved by Morgan Williams on 2026-12-16: sections 1 to 3 one by one, then the whole design ("go ahead with the design as we've discussed"). See `DECISIONS.md` items 14, 16 and 17.

## Goal

Every general deck Tellr builds with html-it reaches the quality of Morgan's flagged html-it builds: diagram first, few words per node, one hero per slide, a clear arc, and a look that never turns gray or puts a dark logo on a dark ground.

The trigger was a devloop deck ("Geodistance on Databricks for Air Traffic Control") that Morgan called "uncompelling, boring, and poorly visualized", with a gray end slide carrying a dark logo.

Evidence lives in `/Users/morgan.williams/tellr-loop/2026-12-16-htmlit-deck-quality/`: the evaluation pack (`README.md`, `METRICS.md`, screenshots), two studies (`concepts_brief.md`, `concepts_brief_2.md`), and Morgan's answers (`DECISIONS.md`, items 1 to 17), which win over this spec on any conflict.

## What changes

- **Look and logo:** the logo decides whether title, section and end slides are dark or light, and a look's text colour never paints a ground.
- **Visuals:** content slides are mainly built from a `visual` tree of the kit's own parts, drawn by one renderer that owns builds, fit and escaping. There is no list of slide types.
- **Think, then check:** the architect may ask one question before the first build, and a check with no model call feeds the existing single retry.
- **Rollout:** two releases, the renderer first and the prompt second.

Terms used below: EGM (the Goldfish multi-lens review swarm) is the multi-reviewer study run on this design; DOM (Document Object Model) is the rendered HTML (HyperText Markup Language) tree; SVG is Scalable Vector Graphics; PR is a GitHub pull request; "I7" is the existing rule that brands a general deck with no look in the org's default design system.

## Settled constraints (not re-opened)

- Decks stay general purpose: no Databricks content directive, no required vertical, no positioning pack. A customer's own look still restyles a deck.
- No new model calls: one writer call per turn plus the existing single retry. The architect's existing turn may ask a question instead of building.
- Deck types come later through Deck Prompts. One engine.
- The Databricks demo and point-of-view (POV) layout stays a preset for pasted stories, unchanged.
- **No capability menu.** Nothing in the code, prompt or docs lists which slides or shapes html-it may build (Morgan: "we shouldn't be limiting what html-it can build").

## Root causes being fixed

1. **Look.** `_ROWS` in `src/services/htmlit_brand.py` maps a look's text colour onto `--navy`, which paints title, section and end grounds. The I7 fallback (`branded` in `src/services/htmlit_deck.py`) applies the org default look, whose dark image logo then sits on that dark ground.
2. **Visuals.** The seven general kinds (`KINDS` in `src/services/htmlit_general.py`) are text layouts. Only `close` draws arrows. General decks have a diagram on 12% of content slides; the kit template has 80%, the references 61%.
3. **Prompt.** `GENERAL_RULES` never says "diagram"; the model copies `GENERAL_EXAMPLE`.
4. **Fit.** `GENERAL_CSS` shrinks text and never sets `--hz`, so slides float small.
5. **No quality check**, so nothing catches a sequence written as bullet points.
6. **Iteration.** html-it reaches its quality through render, fix and critic rounds. Tellr has one writer call and no render, so it needs a fit owned by the renderer, a deterministic check, and worked examples in place of that loop.

## Section 1: look and logo

- **No look picked.** On a customer install, a general deck takes the org's default design system when one is set (I7 stays, as `branded` in `htmlit_deck.py` already applies it only when the install is not marked `databricks_install`). On a `databricks_install` install, or with no org default, it wears html-it's own look.
- **The logo decides the ground** of title, section and end slides:
  - Look has a light or "on dark" logo, or no logo: those slides are dark. They use the look's darkest brand colour if white text passes a 4.5:1 contrast check on it, otherwise html-it navy `#1B3139`.
  - Look's only logo is dark: those slides go light, on the look's background with its dark text and accent. The logo is never recoloured or plated.
  - Light or dark is decided deterministically: the asset's name or kind first, then the image's average brightness. No model call.
  - Section slides follow the title and end ground.
- **A look's text colour never paints a ground.** The `_ROWS` mapping of text colour onto `--navy` is removed.
- **html-it's own look:** on a `databricks_install` install, the light Databricks lockup on title and end slides. On a customer install, no logo.
- **Tests:** browser tests fail on a gray ground, a dark logo on a dark slide, or white text under 4.5:1. They replace the tests that pinned the old mapping and the no-logo rule (`test_htmlit_general_brand.py::test_1_without_a_look_the_general_deck_shows_no_logo`).

## Section 2: slides built from kit parts, not picked from kinds

**Contract.**
- A content topic gains an optional `visual` field: a tree of the kit's own parts, nested and combined freely. The vocabulary is the parts the vendored shell (`src/vendor/html_it/examples/demo-package/DEMO_DECK.html`) already styles and drives: nodes (key, value, subtitle, role label), emphasis, order in a row (connectors are implied, never routed), layers and groups, compare sides, states (simulate), detail panels (inspect), callouts and chips, plus layout settings (columns, rows, spans, gap) as checked values.
- Each part may carry a `step` number for builds, a role label and an emphasis flag. The model states the relationship ("four steps, step three is the point"); the renderer decides spacing and size.
- No list of slide types exists. A shape the parts cannot draw is answered by adding a kit part or layout setting, the way fe-html-it grows.
- Today's seven kinds stay valid for every story, new or stored. Title, section and end always use them. Stories that use `compare`, `figures` (sourced numbers only), `close` or `points` still build and render as today. A real list may stay `points` (decision 7); a sequence or a structure never does. For content, `visual` is what the prompt teaches first.
- `GENERAL_SCHEMA` already allows extra topic fields, so old code ignores `visual` and degrades safely.

**Renderer.**
- One `render_visual()` in `scripts/html_it_kit_patches/topic_kinds.py`, built on the kit helpers `node()`, `build_attrs()`, `detail()` and `topic()`.
- It owns `data-b`, `data-build-id`, aria labels, `data-sim-default`, and an automatic per-topic `--hz` fit to the 1360x765 canvas.
- Every string goes through the kit's `e()` escaping. Values for layout, tone and role come from fixed sets. The model writes no HTML and no script.
- Labels stay HTML (not SVG text), so PowerPoint export keeps them editable.
- Colour comes only from kit tokens, so a look restyles every visual.

**Frozen markup.**
- Title, section and end renderers, today's seven kind renderers, and `_preset_build` keep their DOM byte for byte.
- A golden-DOM test on stored fixtures guards this, because typed text and layout edits are keyed by DOM path (`_TEXT_ID`, `with_text`, `with_layout` in `htmlit_deck.py`), and stored decks re-render with current code.

**Stable keys for new topics.**
- Read-aloud lines for `visual` topics key on `data-build-id`, not the build index, so a revise that changes step count cannot move a line onto another build.
- Each part gets a stable id. The Story view locks it the way it locks `topics/*/id` (`isLocked` in `frontend/src/components/HtmlitDeck/HtmlitStoryView.tsx`), hides the tree's structure fields, and keeps label strings editable. `save_story_edit` and `check_story` grow to validate the tree.

**One "is a diagram" test, in one module.**
- A topic counts as a diagram when its hero places two or more parts in a relation, such as order in a row, layer order, two compared sides, states, or an axis. The relations grow as kit parts are added. Boxes alone do not count, so a list in cards cannot pass. Of today's kinds, `compare` (two sides) and `close` (order) pass; `points` and `figures` do not.
- The same test drives the 60% proof bar, the quality check and Medium builds.

**Builds (decision 10).**
- On general decks, Medium is the default and every topic that passes the diagram test builds piece by piece with spotlight then settle. `points`, title, section and end show whole. Off and On keep their meaning.
- The Medium rules live in the patch `scripts/html_it_kit_patches/builds_level.py` (never the vendored copy, which a kit sync overwrites). Its `BUILDS_MAX_TOPICS = 2` and `BUILDS_MAX_STEPS = 2` (the merge of each built topic into two builds) stay for the preset. On general decks there is no topic cap and no step merge: every step a passing topic declares builds.
- The reply text `story_writer._BUILDS_DOES["medium"]` ("one or two slides") changes to match.

**Opening (decision 9).** A general deck with five or more content slides opens with a map (goal, path, decision) right after the title, with a jump to each part. It replaces the points agenda. The map is renderer-owned. Shorter decks go straight to content.

**Prompt.**
- Replace the kinds prose in `GENERAL_RULES` and `GENERAL_EXAMPLE` with three things, about 6,000 to 8,000 characters in total:
  - Rules for matching a shape to an idea:
    - a sequence gets order in a row;
    - a difference is shown side by side, rows aligned;
    - a choice or what-if becomes states;
    - one hero per slide, one emphasised point;
    - short words in nodes, the spoken line in the script.
  - The kit parts.
  - Two or three worked example stories rebuilt from the template's topics. They show how a shape is chosen from the content, not shapes to reuse.
- The prompt says what slides are made of, never which slides may exist.

## Section 3: think first, then check

**Ask first, in Tellr's chat (decision 11).**
- Before the first build of a general deck, the architect decides whether one missing number or fact would change the main visual or story. If so, it asks one short question through the existing "discuss" intent (`_INTENT_ROUTES` in `src/services/graph/routers.py`, saved as `llm_response`), and that turn skips the build. The next turn builds on the answer. Otherwise it builds straight away and lists smaller gaps as advice after the build.
- This adds no model call. The architect prompt (`src/core/skills/architect.py`, `INSTRUCTIONS`) is pinned per graph release, so it ships in a new graph release.
- A figures, chart or simulate visual uses only numbers stated in the request or data. Numbers are never invented or "illustrative".

**A deterministic check on every answer**, before render, with no model call. It plugs into the existing split in `story_writer.py` (`story_writer_node`, `_check`, `_with_findings`).
- **Spend the single retry, with the reason fed back (decision 13):**
  - no diagram topic on a deck with five or more content slides;
  - a sequence written as points (numbered, or "first, then, finally" items);
  - a figure with no source in the request or data.
  These enter as **findings**, not hard errors. If the retry still fails them, the better answer is kept and the turn still builds; they never block a Story view save of a stored deck.
- **Advice, listed after the build and never retried:** diagram share under about 60%, a node heading over about 20 characters or a subtitle over about 30 (fe-html-it's "Fit the card" rule), more than five nodes in one row, not exactly one emphasised part, any on-screen string over 120 characters, and two points slides in a row. (The opening map is renderer-owned, so its absence is a test failure, not advice.)
- **A dark logo on a dark slide** cannot come from the model, because section 1 decides the ground. It is a browser test, not a trigger.

## Section 4: proof and scope

**Proof before anyone sees it.**
- **Openness test:** one hero panel from each of Morgan's nine flagged reference decks must be expressible as a `visual` tree. A failure adds a kit part, not a slide type.
- **Same requests, side by side:** rerun the geodistance and school-board requests on devloop, plus two varied ones, and compare with today's decks.
- **Metrics rerun** with the evaluation pack's scripts. The bar: at least 60% diagram topics by the diagram test, no gray or dark-logo grounds, a map opening on decks of five or more content slides.
- **Turn time:** measure writer output size and turn time on five requests; Morgan sees the numbers before the prompt release ships.
- **Fresh EGM study** on the new decks against the references.
- **Morgan's sign-off** on real decks before #416 leaves draft.

**Guards.**
- Every test is sabotage-checked (break the guarded line, see red, restore, see green).
- Regression run against `8ec0375a`, compared by failure cause.
- Golden test: preset and stored decks keep identical markup.
- No new model calls. Each turn logs one line with no content: whether the retry fired, error codes, diagram share, part counts, output tokens, latency per call.

**Rollout and rollback.**
1. Release A: the `visual` reader and `render_visual()`, the look and logo fix, the check, the stable keys and the frozen-markup tests. Old and new code both build stored decks.
2. Release B: the prompt that writes `visual`, the architect's ask-first, behind a `src/services/workspace_settings.py` toggle.
Each release is its own dev build on devloop. A rollback to code without the reader ignores `visual` and shows the topic's plain fields.

**In scope:** sections 1 to 3 on #416's branch, as a chained build.

**Later work (not limits on what html-it draws):**
- Moving the tree schema and `render_visual()` upstream into fe-html-it as its general mode, then deleting the Tellr patch.
- Deck types through Deck Prompts.
- A sanitised raw-markup escape hatch, only if the openness test finds a whole class of heroes the parts cannot draw.

**On hold:** message 2 to Robert Whiffin, until Morgan signs off on the new decks.

## Open defaults (main-session calls, open to Morgan's override)

- No raw-markup escape hatch in v1.
- The preset keeps its current Medium.
