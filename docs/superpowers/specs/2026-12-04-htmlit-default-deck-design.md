# html-it decks as Tellr's default deck: design

Status: draft for review, 2026-12-04. Decisions made without Morgan are marked **[call]**. Three fixes
have had prose checks but no design review: the Elephant-Goldfish Model (EGM) round-3 code fixes
(listed in "Review history"), the move of the 503 to the `POST /versions/create` route, and both save
points calling `create_version` directly on an html-it deck.

## Intent

Robert asked on the 2026-11-30 call for the next pull request (PR) to give Tellr "that HTML like look
to it", and said "we probably set this as the new
default because I think these look like nicer slides." This design does
that. New decks become html-it decks: one whole HyperText Markup Language (HTML) deck with step-by-step builds, a presenter view
with a read-aloud script, and a talk-track runbook, all built by html-it's own builder from one JavaScript Object Notation (JSON)
story. Tellr keeps everything before the slides: the architect, the data analyst, and the user's
data tools. Tellr's slide builder stays for anyone who picks another design system.

Robert also asked whether this is "just a different prompt to the builders", or "rebuilding like the
whole ribbon, the whole presentation". Neither. html-it replaces only the slide-by-slide stages:

```
today:    message → architect ─┬─ needs data → data analyst ─┐
                               └─ build/edit ─────────────────┴→ foreman → builder → reviewer → fixer (per slide) → deck reviewer
html-it:  message → architect ─┬─ needs data → data analyst ─┐
                               └─ build/edit ─────────────────┴→ story writer → html-it builder → deck + presenter + runbook
```

Questions and discussion end at the architect in both, so a question never rebuilds the deck.

### What we are asking you to accept

- **The default is replaced, once.** The first boot after this PR makes the built-in html-it design
  system the org default, in place of whatever default the install had. An admin's later choice sticks
  ([The html-it design system](#the-html-it-design-system-call)).
- **The story writer borrows the builder role.** It uses the builder's endpoint and limits, and its
  calls are recorded under the builder definition, marked `prompt_owner="htmlit"`. It is not an eighth
  Graph Release role ([The model call](#the-model-call),
  [Why the story writer is not a Graph Release role](#why-the-story-writer-is-not-a-graph-release-role)).
- **Any page can frame `deck.html`.** The sandboxed presenter frames the deck in its previews, and a
  Content Security Policy (CSP) cannot name an opaque origin. The framed deck has no access to Tellr ([Security](#security)).
- **Exports are pictures.** An html-it export has one picture per topic, so slide text cannot be
  edited in PowerPoint or Google Slides ([Exports](#exports)).
- **Two new storage pieces.** A `session_htmlit_decks` table holds the story, and
  `GenerationSnapshot` gains an `htmlit_deck_json` column so Stop can undo it
  ([Storage, stop, and save points](#storage-stop-and-save-points)).

## Goals

- A new session is an html-it deck unless the user picks another design system or slide style, or
  has a personal default that says otherwise.
- The user's data reaches the story: Genie Agents, Genie One, Model Context Protocol (MCP)
  connections, and AI Gateway
  services, through the architect and data analyst as today.
- The architect sees the html-it deck as it is on screen, so "topic 3" means the third topic.
- The presenter is html-it 0.5.3's own: adjustable panes (a drag bar and a corner grip), a fixed
  read-aloud box that scrolls, and, with Builds off, one whole-slide script per topic
  (`data-whole-say`) written for the slide shown whole.
- The story writer asks for a whole-slide script on every topic with builds, retries once when any
  is missing, and lists any still missing in its chat reply.
- Stop, timeout, and restore undo an html-it turn exactly as they undo a slides turn.
- MCP callers (`create_deck`, `get_deck_status`, `edit_deck`, `get_deck`) work on html-it decks, and
  a failed html-it turn reports as failed.
- An admin can make another design system the default again with Tellr's existing controls.

## Non-goals

- Changing existing sessions. A session that already has Tellr slides keeps them, and its turns run
  exactly as today.
- Changing Legacy decks (`deck_mode = 'legacy'`; Legacy is Tellr's own name for that Deck Mode,
  beside Agent). They keep Tellr's slide builder, and the html-it design system never reaches them.
- Merging the existing design system's logos and icons into html-it decks. That is the next PR (see
  [The PR body discloses](#the-pr-body-discloses)). An html-it deck carries the official Databricks lockup and Lucide icons,
  as html-it builds it today.
- Images in html-it decks. html-it stories have no image field, so the architect's image tool is not
  offered on an html-it deck.
- Editable text in exported slides. An html-it export is one picture per topic.
- A one-click Google Slides export (see "Follow-up if Morgan approves html-it 0.5.4").
- Click-to-rewrite editing, and Tellr's per-slide editing tools, on html-it decks.
- Making the story writer an eighth Graph Release role (see "Why the story writer is not a Graph
  Release role").
- Changing the architect's prompt.

## Anti-goals (a failure even if it technically works)

- An html-it deck that never saw the user's Genie or MCP data.
- A question about the deck that rebuilds it.
- A `session_slides` row on an html-it deck.
- A Stop that leaves a story the turn wrote.
- A Tellr edit to html-it's built HTML. Tellr stores the story and builds again. The vendored kit is
  never edited by hand.
- A security exception wider than the three html-it file routes.

## How a session becomes an html-it deck

### The html-it design system [call]

On first boot after this PR, Tellr adds a built-in html-it design system and makes it the org default,
once. The migration's docstring says so plainly, and so does the PR body (see [The PR body discloses](#the-pr-body-discloses)).

- **Identity.** The html-it row is the one with `created_by = "system:htmlit"`. Nothing else makes a
  design system an html-it deck. An imported bundle whose manifest happens to carry
  `"x-tellr-deck-kind"` is an ordinary design system, and an edit to the built-in row's manifest
  cannot change what it is.
- **When it runs.** `_seed_htmlit_design_system` runs from `_run_migrations`
  (`src/core/database.py:443`), after the design-system migrations (`_migrate_design_system_tables`
  through `_migrate_design_system_partial_name_index`, `:571` to `:596`), so the columns and the
  live-name index it needs exist. It skips if any `created_by = "system:htmlit"` row exists, even a
  soft-deleted one. After it runs, it records itself in `data_migrations` (`_data_migration_applied`
  at `:2336`, `_record_data_migration` at `:2353`), so it never runs again.
- **One exception.** `_data_migration_applied` returns None when the `data_migrations` table does not
  exist (`:2346`), so only the row check guards the seed. On such an install (a hand-built schema; `create_all` always makes the table, `database.py:2339`),
  an admin's **hard**
  delete of the row (`delete_design_system` with `hard_delete`,
  `src/api/routes/settings/design_systems.py:776`, the `db.delete` at `:798`) means the next boot
  seeds it again, as the default. A soft delete does not.
- **What it writes, in one savepoint** (`conn.begin_nested()`), when no such row exists:
  1. a `design_system` row (`src/database/models/design_system.py:109`) with `created_by =
     "system:htmlit"`, `published = True`, a one-line description, and `manifest_json = {"name":
     <name>, "x-tellr-deck-kind": "htmlit"}`;
  2. the org default, the way `set_default_design_system` does it (`design_systems.py:821`): clear
     `is_default` on every other row, then set it on this one.
- **Name clash.** The live-name partial unique index `uq_design_system_name_active`
  (`src/database/models/design_system.py:228`) rejects a second live "html-it deck". The step tries
  "html-it deck", then "html-it deck (built in)", then "html-it deck (built in 2)". Any other error
  rolls back the savepoint and is logged. Startup carries on, and the next boot tries again. A failed
  seed never aborts `_run_migrations`' transaction (`src/core/database.py:462`).
- **Survives the existing readers.** The minimal manifest must pass the style compiler
  (`ensure_compiled_style_content_current`, reached from `src/services/agent_resolution.py:144`) and
  the list endpoint (`GET /design-systems`, `design_systems.py:494`). A unit test runs both on the
  seeded row.

`get_default_design_system_id`'s docstring (`src/core/settings_db.py:116`) says
design systems "are all user-uploaded"; it is updated to name the one built-in row. Its logic does
not change.

### The off switch, and admin actions on the row

- **Off switch.** An admin makes another design system the default (`set-default`,
  `design_systems.py:821`), or clears the default (`clear-default`, `:865`), for example on an install
  whose old default was a slide style. Either choice sticks. Deleting the row also works (see the
  hard-delete note above).
- **What an admin can change.** The Settings detail panel's only edit control is Rename
  (`frontend/src/components/config/DesignSystemDetailPanel.tsx`, `ds-rename-button`). It stays, and
  so do set default, clear default, and delete. `PUT /{ds_id}` (`design_systems.py:694`) can also
  replace `manifest_json` and the tokens. For the html-it row it accepts only `name` and
  `description`, and answers 409 "The html-it design system is built in" to anything else.
- **What is not there.** There is no Replace-bundle control and no asset write route: an import
  always creates a new row (`design_systems.py:537`), and `import_bundle` refuses a live name with a
  409 (`src/services/design_system_service.py:719` to `:726`). The only template writes are set and
  clear default template (`design_systems.py:990`, `:1030`), which find no template on the html-it
  row and answer 404 as today.
- **The panel.** For the html-it row, the panel shows one line in place of its empty colors, fonts,
  and templates: "Built in. html-it builds these decks with its own Databricks look."

### Which sessions are html-it decks

`htmlit_deck.session_kind(session_id)` answers `"htmlit"` or `"slides"` from stored facts, read on the
deck owner's session (the `_get_deck_owner_session` hop that `resolve_engine_mode` uses,
`src/api/services/chat_service.py:152`):

1. the owner has a `session_htmlit_decks` row → `"htmlit"`;
2. else the owner has any `session_slides` row → `"slides"`;
3. else the owner's `agent_config.design_system_id` names an **active** row with `created_by =
   "system:htmlit"`, and the owner's `deck_mode` is not `'legacy'` → `"htmlit"`;
4. else → `"slides"`.

A deck's kind is fixed once its first deck is built. Because html-it turns never write
`session_slides` (see "The architect on an html-it deck"), rule 2 cannot capture an html-it deck.

**Fail closed.** A lookup error raises `HtmlitKindUnavailableError`. This follows
`resolve_engine_mode`'s rule that a database error "is not an answer" (`chat_service.py:178`, #271 C24).

- **A chat or MCP turn fails.** `invoke_graph` raises, and the turn ends with Tellr's usual failure
  message.
- **Every other reader answers 503.** The refused routes, the `/htmlit/{file}` route, `POST
  /versions/create`, and duplicate answer 503 with "Tellr couldn't check this deck right now. Try again
  in a minute.", so a slide write never slips through. The MCP reply (`get_deck`, `get_deck_status`)
  returns the same text as its tool error.
- **Two readers fall back quietly,** logging the error: `GET /slides` (it answers "no html-it deck") and,
  through it, the dropdown.
- **Three readers need no lookup.** The save point after a turn and MCP's `deck_changed` read the turn's
  own state. `SessionManager.create_version` takes the story only from the `deck_dict` it is given, so a
  failed kind lookup never costs a turn its save point.

### Legacy decks never keep the html-it design system

The server is the authority. One helper, `htmlit_deck.strip_for_legacy(agent_config, deck_mode)`,
removes the html-it row from a config when `deck_mode = 'legacy'`. When that leaves no style source,
it seeds the default slide style (`get_default_slide_style_id`), as `_apply_org_default_style_source`
(`src/api/routes/chat.py:326`) would with no default design system. Four writers call it:

- **The lock.** `deck_mode` is NULL at creation and locks at the first message, in
  `SessionManager.add_user_message` (`src/api/services/session_manager.py:2101`; the lock at `:2156`
  to `:2171`). When the lock chooses `'legacy'`, the same transaction applies the helper to the
  owner's stored config.
- **The chat config sync.** Every browser chat request carries `agent_config`
  (`frontend/src/services/api.ts:1050`, `:1143`). `_maybe_create_session` writes it over the stored
  config on an existing session (`chat.py:537` to `:548`). It applies the helper first, using the
  owner's `deck_mode`.
- **The agent-config PUT** (`src/api/routes/agent_config.py:270`), the same way.
- **Load profile.** `POST /api/sessions/{session_id}/load-profile/{profile_id}` copies a saved
  profile's `agent_config` into the session (`src/api/routes/profiles.py:246`, the write at `:272`). It
  applies the helper before that write.

The browser follows the server:

- the browser sends the Deck Mode it wants with each chat request (`deck_mode`,
  `frontend/src/services/api.ts:1051`, `:1144`). After the first message it sends with `'legacy'`, it
  re-reads the session's config (`GET /api/sessions/{id}/agent-config`, `agent_config.py:208`), so it
  stops resending the html-it row;
- the dropdown disables the html-it entry on a Legacy deck, with the tooltip "html-it decks run on
  Agent mode."

Rule 3's `deck_mode` check stays as a backstop. A test sends two messages on a Legacy session whose
browser config still names the html-it row, and asserts that the stored config after each holds no
html-it row and holds the default slide style. A second test loads a profile that names the html-it
row into a Legacy session.

### New sessions and the dropdown

- New sessions take the org default through the paths that exist: `_apply_org_default_style_source`
  (`chat.py:326`), the browser's seeding (`frontend/src/contexts/AgentConfigContext.tsx:441` to `:450`,
  with the resolver at `:276`), and MCP `create_deck` (`src/api/mcp_server.py:452`, the default
  seeded at `:507`). None of them changes.
- A user's own preferred design system or slide style still outranks the org default
  (`AgentConfigContext.tsx:420` to `:438`), as today. Such a user gets their own choice, not html-it.
- The design-system list response gains `deck_kind: "htmlit" | null`, set from `created_by`. The
  dropdown (`frontend/src/components/AgentConfigBar/AgentConfigBar.tsx:785`) lists the html-it entry
  first.
- Once a deck's kind is fixed, the selectors disable every choice that would change it, with the
  tooltip "Start a new deck to switch between html-it and Tellr slides." A design system and a slide
  style clear each other (`AgentConfigBar.tsx:826`), so this covers both selectors and "None":
  - on an html-it deck: every other design system, every slide style, and "None";
  - on a slides deck: the html-it entry.

  The backend rule decides; the tooltip explains it.
- The architect's `design_system_library` payload (`_design_system_library`,
  `src/services/graph/nodes.py:1019`, used at `:4910`) leaves out the html-it row on a slides deck, and
  is empty on an html-it deck, so the architect never proposes a design-contract change that would
  switch a deck's kind.

## The turn

### Turn state

`invoke_graph` (`src/services/graph/builder.py:255`) writes `htmlit_deck`, `user_request`, and
`htmlit_saved` on every invocation, after the
pin load (`:345`) and next to `describe_only` (`:369`). `GraphState` (`src/services/graph/state.py`)
declares each, and each is registered in the closed `_EMPTY_FOR` map (`state.py:59`), because
`scoped_vals` raises `KeyError` for any key not in it.

| Key | Written | `_EMPTY_FOR` |
|---|---|---|
| `htmlit_deck` | `scoped(turn_id, session_kind(session_id) == "htmlit")` by `invoke_graph` | `False` |
| `user_request` | `scoped(turn_id, initial["architect_message"])` by `invoke_graph`, the user's message as `_send_message_streaming_graph` seeds it (`chat_service.py:2024`). Neither the architect nor the analyst writes it; both overwrite `architect_message` (`nodes.py:5168`, `:6487`). | `""` |
| `htmlit_saved` | `scoped(turn_id, None)` by `invoke_graph`; the story writer sets `True` | `None` |
| `analyst_synthesis` | by `data_analyst_node` (below), with the `turn_scoped_concat` reducer, like `analyst_figures` | `[]` |
| `htmlit_changes` | by the architect's html-it branch on an edit: `{"target_positions", "operations", "deck_changes"}` from the answer | `None` |

`htmlit_deck` is read with `scoped_vals`, as `describe_only` is read (`src/services/graph/routers.py:83`).

**`analyst_synthesis`.** `data_analyst_node` writes `scoped(turn_id, [architect_message])` beside
`analyst_figures` (`nodes.py:6488`). This is the spotlighted copy the architect already gets
(`nodes.py:6424` to `:6457`): the analyst's message with its delimiters neutralized and its Genie block
inside the prompt-injection wrapper. It is not the raw `out.synthesis`. Each analyst run in a turn
appends one entry, and the story writer joins them in order. The rounds-cap return (`nodes.py:6309`)
writes `[]`. So a turn with no analyst run, or only the capped one, has none.

### The architect on an html-it deck

When `scoped_vals(state, "htmlit_deck")` is true, `architect_node` (`nodes.py:4687`) runs in html-it
mode. It calls the model with the same prompt and payload fields. What changes is what goes into the
fields, how the answer is planned, and where the node returns.

**What it sees.** The story is read once, and the payload's existing fields describe the deck as it
is on screen:

- **`current_deck_spec`**: a `DeckSpec` built in memory from the story by
  `htmlit_deck.architect_view(story, htmlit_design_system_id)`, which takes the html-it row's id for
  `design_contract`. Nothing is written. Every required field has a defined value
  (`src/domain/deck_spec.py:75` to `:110`, `:158` to `:178`):

  | Field | Value |
  |---|---|
  | `title` | the story's `title` (required by html-it's schema) |
  | `audience` | the story's `audience` (required) |
  | `purpose` | the story's `decision` (required) |
  | `argument` | the deck's headline (`deck.headline`), else the story's `title` |
  | `call_to_action` | the story's `next_step` (required) |
  | `narrative_arc` | the topics' headlines, in deck order |
  | `design_contract` | `DesignContractRef` naming the html-it row's id, no template, no slide style |
  | `resolved_data` | `synthesis` "" ; `figures`, one `ResolvedFigure` per story key number (`key` its `label`, `value` its `value`, `source` its `source`, else "html-it story") ; `gaps` [] |
  | `slides` | one `SlideSpec` per topic, in deck order: `position` the topic's index; `purpose` its headline; `content_brief` its whole-slide script, else its settled script; `assumes` ""; `hands_off` ""; `data_references` []; the optional fields unset |

  A test asserts that `architect_view` validates (`DeckSpec.model_validate`) for both worked examples,
  the fixture stories, and a first build with no story (which gives no `current_deck_spec`, as today).
- **`committed_slide_count`**: the topic count.
- **`slide_numbering` and `slide_references`**: `architect_slide_payload`
  (`src/domain/slide_numbering.py:357`) over positions `0..n-1`, so "topic 3" and "slide 3" both
  resolve to the third topic. `slide_numbering` carries only ints (`slide_numbering.py:301`), so the
  headlines travel in `current_deck_spec`.
- **`stage_slide`**: always null. The deck frame has no Tellr stage.

No architect prompt change is needed. The prompt already reasons about slides by number and by the
spec's slides, and to it a topic is a slide. Had a change been needed, it would go through the eval
harness and `evals.harness.promote`, per Tellr's rules.

**What still runs, and why.** Everything from the start of the node to the say, with two changes:

- the payload reads above;
- the Gateway tool pass (`_architect_toolset`, `nodes.py:4532`), so architect-bound MCP and Gateway
  services still reach the turn. **Change:** the `generate_image` tool (`_ImageToolPass`,
  `nodes.py:4959`) is not bound, because a story cannot place an image;
- the model call and its parse retry (`nodes.py:4991` and below), and the deck-style sanitiser
  (`nodes.py:5098`);
- `_plan_answer` (`nodes.py:3156`), so its operations-ignored rule and its §L4 confirmation note
  still apply. **Change:** with `htmlit=True` it returns for every intent at the point where it
  already returns for a non-build intent (`nodes.py:3223`). That point has no persisted-spec guard,
  operations plan, position-set guard, template binding, alignment, or refusal. A planned html-it
  answer is therefore never refused, and the node's ask-again loop never fires on one.
- the Gateway failure notices (`nodes.py:5142`) and the `updates` dict (`:5166` to `:5184`).

**The one early return.** At `nodes.py:5186`, the branch `if intent not in ("build", "edit"):` says
the architect's message straight away and returns. In html-it mode the node takes that branch for
every intent: the condition becomes `if intent not in ("build", "edit") or htmlit:`. On a build or an
edit, before the return, the branch also:

- merges the code-owned Genie figures into the answer's spec, with the same pure helpers used at
  `nodes.py:5221` (`_code_owned_genie_figures`, `:3581`, and `_with_genie_figures`);
- puts the spec into `updates["deck_spec"]`. On a build that is the answer's `deck_spec`; on an edit
  with none, it is the in-memory `architect_view`;
- on an edit, puts the answer's `target_positions`, `operations`, and `deck_changes` into
  `updates["htmlit_changes"]`, scoped to the turn.

Every step after that return is skipped by construction, not by a list. That includes:

- the refusal path and `_degrade_edit` (`:5209`);
- the operations landing and the insert shift;
- the build or edit say (`:5437`);
- the blank-slide notices;
- `classify_spec_change`;
- the re-review;
- `_resanitise_committed_deck_style`;
- the `brand` and `title` state writes (`:5649` to `:5673`);
- `write_deck_level_columns` (`:5732`).

**A pasted story.** When `scoped_vals(state, "user_request")` already is a whole html-it story
(`story_in_message`, kept from the prototype), html-it mode makes no model call at all. The architect
returns intent `build`, says "Building the deck from the story you gave.", and returns through the
same branch.

### Routing

- `architect_router` (`routers.py`): when the destination is `"foreman"` and
  `scoped_vals(state, "htmlit_deck")` is true, it returns `"story_writer"`. The describe-only guard
  runs first and still ends the turn, so the arc-review sweeper never rebuilds an html-it deck.
- `build_graph` (`builder.py`) adds the `story_writer` node, adds `"story_writer"` to the architect's
  conditional-edge map, and a static edge `story_writer → END`. The router rules in `routers.py`'s
  docstring hold: one conditional-edge set per node, and no payload key read. The module docstring
  (`builder.py:18`, "Six nodes") is updated to seven.

| Architect intent | Today | html-it deck |
|---|---|---|
| `discuss` | END | END (reply in chat, deck unchanged) |
| `ask_data` | data analyst, then architect | the same |
| `build` | foreman | story writer: writes a story, or revises the current one |
| `edit` | foreman | story writer: revises the current story |
| `confirm_design_contract` | END | END (cannot arise: the library is empty) |

### What the story writer receives

A payload built in code from state:

- `request`: `scoped_vals(state, "user_request")`.
- `outline`: `state["deck_spec"]`, as the architect's html-it branch wrote it. On a first build that
  is always the answer's spec, because a build answer must carry a `deck_spec`. On a pasted story no
  `deck_spec` is written this turn, so the state may hold an earlier one; the story writer ignores
  `outline` there.
- `changes`: on an edit, the architect answer's structured fields (`src/domain/skill_io.py:96` to
  `:100`): `target_positions`, `operations`, and `deck_changes`, as the model gave them. html-it mode
  skips the step that would turn them into a slide plan, so the html-it branch puts them in
  `htmlit_changes` (see "Turn state"). Positions mean
  topics, in deck order, because the architect saw the topics as slides. The prompt tells the model to
  change the named topics and keep every other topic as it is.
- `data`: this turn's analyst figures (`_turn_analyst_figures`, `nodes.py:3605`); the joined
  `scoped_vals(state, "analyst_synthesis")`; and the outline's `resolved_data`.
- `architect_message`: what the architect told the user this turn.
- `current_story`: the stored story, or absent on a first build.

### The story writer

Ported from the prototype's `story_for_turn` (`src/services/htmlit_deck.py` on `proto/htmlit-faithful`).

- **The prompt.** html-it's story guide (`DEMO_PACKAGE.md`), its JSON Schema, and its two worked
  examples, all vendored, plus Tellr's short rules block. The rules add, from 0.5.3: write
  `deck.whole_say` for every topic with builds, in two to four short beats ending on the settled
  question; and use only names and figures from `data` and `request`, never invented ones.
- **The checks.** `check_story` runs four checks:
  - the schema;
  - URL schemes: **every** string value in the story, under any key, that reads as a uniform resource
    locator (URL) with a scheme must be an absolute `https:` or `http:` URL. The check reads a value as
    a browser reads a link: it removes tabs, newlines, and carriage returns, and drops leading control
    characters and spaces. A value with `scheme:` followed straight away by a non-space character is a
    link, for example `javascript:alert(1)` or the same with a tab inside `javascript`. "Ratio: 3 to 1"
    and a headline ending "Leakage:" are words, not links. That covers the kit's link fields, `acts[].url`, `resources[].url`, and
    `products[].docs` (`demo_story.schema.json:211`, written into `<a href>` at
    `build_demo_deck.py:804`), and any field the kit adds later. The kit uses no `mailto:`. This
    matters because the deck's links open through the sandbox's `allow-popups-to-escape-sandbox`, and
    the builder does not check schemes;
  - both builds (deck and runbook);
  - the whole-slide check: `build_demo_deck.whole_say_gaps(deck_html)` (html-it 0.5.3), plus any
    `deck.whole_say` key that names no topic in the deck. The builder only prints those stray keys to
    stderr (`build_demo_deck.py:184`), so Tellr compares the keys with the deck's topic ids itself.
- **A pasted story.** No model call: `check_story`, then save. If any of the first three checks fails,
  nothing is saved and the turn fails as below, with the builder's errors listed. Gaps are listed in
  the reply, as for a written story.
- **One retry.** For a written or revised story, any check failure, gaps and stray keys included,
  gets one retry with the problems fed back.
- **After the retry.** Gaps or stray keys do not block the save. The reply lists them, and the
  presenter reads that topic's build lines in order, as html-it does. Schema, URL, or build errors
  block the save and fail the turn (next section).
- **The save.** One transaction (see "Storage, stop, and save points"). Then `htmlit_saved` is set to
  `True`, and the node persists its reply as an assistant `llm_response` message, tagged with the
  turn's request id, after the architect's message. The reply is "Wrote the story and built the
  html-it deck: N topics." (or "Revised the story and rebuilt…"), plus any gaps listed. The node never
  renames the session and never makes a save point.
- **Progress.** Two new `TurnPhase` values (`src/services/graph/progress.py:65`), each with an explicit
  `PHASE_RANK` after the existing ones (`progress.py:80`):
  - `WRITING_STORY = "writing_story"`, rank 3: reported when the node starts. The model call, the
    checks, and the retry all run inside this phase.
  - `BUILDING_DECK = "building_deck"`, rank 4: reported once the final story has passed its checks,
    for the save and the final build.

  Phases only move forward (`progress.py:118` to `:120`), so a retry never shows "Writing the story"
  again after "Building the deck", and it does not need to, because no retry happens after that point.
  `frontend/src/types/turnProgress.ts` gains both values and their labels, "Writing the story…" and
  "Building the deck…", with the ellipsis every existing label carries. The conformance test (`frontend/src/utils/turnProgress.conformance.test.ts`)
  is updated. `stopNeedsConfirmation` (`frontend/src/components/ChatPanel/stopGenerationCopy.ts:30`),
  a boolean, returns true for both. `stopDialogMessage` (`:24` to `:27`) gets an html-it variant for
  them: "Your deck is being written. If you stop now, the deck goes back to how it was before you
  sent this message."

### When the story writer fails

A story that still fails its schema, URL, or build checks after the retry fails the turn. The node
raises `HtmlitStoryNotBuiltError(message)`. Its message is "html-it's builder reported:", followed by
up to eight of html-it's errors, each cut to 300 characters. It does not repeat that nothing changed,
because the chat's own notice already says so.

- **The chat.** `_send_message_streaming_graph`'s failure branch (`chat_service.py:2060` to `:2081`)
  today keeps a `SessionNotFoundError` unwrapped (`:2070`), wraps everything else in
  `GraphTurnFailedError`, and always emits an `ERROR` event with `GRAPH_TURN_FAILED_MESSAGE`
  (`:265`). It gains one case: an `HtmlitStoryNotBuiltError` is kept unwrapped, and the `ERROR` event
  it puts on the event queue carries the html-it message (`error=str(e)`).
- **The one exception to "never `str(e)`".** The branch's comment says the client gets the code-owned
  message, never `str(e)` (`chat_service.py:2063` to `:2064`), because exception text can carry model
  output. `HtmlitStoryNotBuiltError` is the one exception, and it is safe. Tellr's code builds its text
  from html-it's schema and build errors, at most eight, each cut to 300 characters. The only story text
  it can quote is the story's own values, which are the deck content the user asked for. The code
  comment says so.
- **What the user sees.** No frontend change. On the polling path a request in `error` becomes a
  `ChatTurnError` (`frontend/src/services/api.ts:1361`). The rollback deletes the turn's messages
  (`src/services/generation_rollback.py:554`), and `finishAfterRollback` shows the notice "Generation
  failed. Nothing was changed." (`FAILED_NOTICE`, `stopGenerationCopy.ts:12`) with the server's
  message as its muted second line (`frontend/src/components/ChatPanel/ChatPanel.tsx:152` to `:155`,
  `:461` to `:465`). So the user reads: "Generation failed. Nothing was changed." then "html-it's
  builder reported: …".
- **The request.** The job queue's failure path (`src/api/services/job_queue.py:392` to `:407`) rolls
  the turn back with `error_message=str(e)`, so the request's status is `error` with the html-it
  message. Nothing was saved, so the rollback changes nothing in the deck.
- **MCP.** `get_deck_status` reports a request in `error` as `"status": "failed"` with that message,
  as it does for every failed turn. It is never a clarification.

### The model call

The story writer goes through Tellr's runtime, so the call is resolved, recorded, and attributed like
every other agent call:

- **A new runtime entry point.** `AgentRuntime.run_code_owned_prompt(agent_key, graph_release_id,
  prompt, schema, assembly_context)` (`src/services/agent_runtime.py`).
  - It resolves the definition with `run`'s exact role check and loader try/except
    (`agent_runtime.py:1061` to `:1087`).
  - It takes the definition's model configuration (`saved_model_configuration`, `:228`): the pinned
    release's endpoint and its own `max_tokens`, with no override.
  - It records the call through the same identity sink `_run_resolved` uses (`:1306` to `:1375`):
    release, definition revision, `content_hash`, and the root and actor sessions from the assembly
    context.
  - The recorded identity also carries `prompt_owner="htmlit"`, a new optional field on
    `AgentInvocationIdentity` (`src/services/agent_runtime_identity.py:14`, `None` for every other
    call). Without it, the record names the builder's prompt. The hash and revision are the builder's,
    because the call uses its endpoint and limits. The prompt is html-it's.
  - It invokes the model adapter with the code-owned prompt and schema, in place of the assembled
    ones.
  - It maps `ModelProviderUnavailableError` to `PinnedInvocationEndpointError`
    (`src/services/persisted_graph_release.py:105`), as `_run_resolved` does (`:1353`), so
    `_send_message_streaming_graph` shows its pinned-configuration error, as for every other node.
- **The call.** The story writer passes `agent_key="builder"`, the session's pinned
  `graph_release_id`, and `StoryAnswer`, a one-field schema `story: dict[str, Any]`. `check_story`
  validates what comes back.
- **The client.** `DatabricksModelAdapter` builds its client with `gateway_chat_model(component=
  "generation", ...)` (`agent_runtime.py:641`), so usage counts in `system.ai_gateway.usage` (PR #396).
  Its `call_model` retries and limiter apply, and their log lines name `builder`. That is acceptable,
  because the endpoint and limits are the builder's.
- **Tests.** `test_run_published_baseline_resolves_exactly_as_run_does`
  (`tests/unit/test_agent_runtime.py:1679`) is extended to assert that `run_code_owned_prompt`'s
  resolution matches `run`'s, statement for statement.
- **Limits.** A story cut short by a low `max_tokens` fails the schema check, is retried once, then
  fails the turn as above. The eval logs each story's size, so a tight limit shows up there.

### Why the story writer is not a Graph Release role

Graph Releases are built around exactly seven roles:

- `AgentKey` and `GRAPH_V1_AGENT_KEYS` (`src/services/graph_definition_manifest.py:61`, `:70`);
- the bootstrap's `_EXPECTED_AGENT_KEYS` (`src/services/graph_configuration_bootstrap.py:41`), checked
  against every persisted release (`:132`);
- the code-ship comparison of "the active release's seven definitions" with "the packaged manifest's
  seven" (`src/services/graph_configuration_shipping.py:1`);
- a frozen manifest that "has no generator since #271";
- about 65 files that reference the keys.

An eighth role would change every persisted release's validation. On an install where an admin has
hand-edited a role, the code-ship would publish nothing until an admin adopted it.

So in this PR the story writer's prompt is code-owned and versioned with the vendored kit: it is
html-it's own guide, schema, and examples, and html-it's releases are where it changes. It borrows
the builder role's endpoint and limits, and its calls are recorded under that role's definition,
marked `prompt_owner="htmlit"`.
**Robert has nothing to do beyond review and merge:** no release to publish, and no admin step after
deploy. Making the story writer a tunable Graph Release role is a follow-up if Robert wants one.

## Storage, stop, and save points

- **The story.** `session_htmlit_decks` (`HtmlitDeck`, from the prototype) has one row per deck owner
  session, holding `story_json` and `version`. The prototype's `kit_version` column is dropped,
  because nothing reads it. The version shown in the deck frame comes from the vendored kit's
  `PROVENANCE.md`. The table is created by `create_all` on fresh installs, and by an idempotent
  `_migrate_*` step on existing ones (the pattern of `_migrate_session_slide_speaker_notes`,
  `src/core/database.py:1574`).
- **The deck row.** The mutation log needs a `session_slide_decks` row: `record_shared_deck_mutation`
  requires one (`src/services/shared_deck_attribution.py:64`), and the event table's check constraint
  allows only the existing operation names (`src/database/models/session.py:505` to `:511`). So the
  save creates the owner's deck row if there is none, and sets its `title` to the story's title and
  its `slide_count` to the topic count, with no slides. It records `operation="save_deck",
  object_type="deck"`. This is the only `session_slide_decks` write on an html-it turn; the
  architect's deck-level write stays skipped.
  - **What readers show.** The session lists read the deck row: `has_slide_deck` and `slide_count`
    (`src/api/services/session_manager.py:1575`, `:1576`; `src/api/routes/sessions.py:275`, `:276`).
    So an html-it deck lists as a deck with its topic count. Neither list renders slide thumbnails. The
    MCP preview has its own html-it builder (see "MCP").
- **The save transaction.** `fence_turn_write(db)` (`src/services/generation_fence.py:63`), then the
  story upsert (version + 1), the deck row, and the mutation record, all in one transaction, as
  `SlideWriter` does (`src/api/services/slide_repository.py:214`, `:279`). The fence refuses a stopped
  turn's write. A contributor's save is attributed to the contributor, so `_foreign_change_since`
  (`src/services/generation_rollback.py:384`) sees it.
- **Stop and rollback.**
  - **Where the story is kept.** `GenerationSnapshot` (`src/database/models/generation_snapshot.py:24`
    to `:38`) gains a nullable text column, `htmlit_deck_json` (JSON text, like its sibling columns), added by a `_migrate_*` step beside
    `_migrate_generation_snapshots` (`src/core/database.py:1526`). NULL means the owner had no
    `session_htmlit_decks` row; otherwise it holds `{"story_json", "version"}`.
  - **Taking it.** `take_generation_snapshot` (`generation_rollback.py:183`) fills the column.
  - **Restoring it.** `_restore_deck` (`:436`) restores the story **first**, before its
    `if not snapshot.deck_present:` early return (`:453` to `:460`). It deletes a row the turn created,
    or puts the old story and version back. So a Stop, a timeout, or an orphan recovery undoes the
    story with everything else, on a first build too. The seal (`seal_generation`, `:305`) is the
    commit point, as today.
  - **Tests.** Stop after the save on a first build (the story row and the deck row both go), and Stop
    after the save on an edit (the previous story and version return).
- **Save points.** There is still one save point per completed turn, minted after the seal, never in a
  node (`chat_service.py:2187` to `:2229`).
  - **When.** On an html-it deck, it is minted only when `htmlit_saved` is true, and described as
    "html-it deck: wrote the story" or "html-it deck: revised the story".
  - **How.** Today's block loads the slide deck and calls `create_save_point`. An html-it deck has no
    slides, so `_get_or_load_deck` returns `None` (`chat_service.py:3176`) and no save point would be
    made. So on an html-it deck the block skips both. It calls `create_version` directly, with
    `htmlit_deck.save_point_snapshot(htmlit_deck.load(session_id)["story"])` as the `deck_dict`
    (`{"title", "slides": [], "htmlit_story"}`; `load` returns `{"story", "version", "updated_at"}`),
    an empty verification map, and `request_id=request_id`. The seal already refuses a stopped turn.
    The request id keeps the turn fence, so a turn that a timeout ended gets no save point;
    `TurnFencedError` is caught as today.
  - **The story goes in.** Both html-it callers pass the story in their `deck_dict`, and
    `SessionManager.create_version` (`src/api/services/session_manager.py:3529`) stores it as given. It
    does no kind lookup and no story read. Its only other caller, `create_save_point`, runs on slide decks,
    which have no story, so a slide save point costs no extra query.
  - **The manual save point.** `POST /versions/create` (`src/api/routes/slides.py:742`) checks the kind
    after its `CAN_EDIT` check and before its `try`, whose `except Exception` would turn a 503 into a 500.
    A failed lookup answers 503. On an html-it deck it then saves the same way as the turn's save point,
    with `save_point_snapshot`, because `create_save_point` needs slides.
  - **The count.** `create_version` also sets that `deck_json`'s `slide_count` to the topic count. It
    reports that count (`session_manager.py:3647`), and the save-point list shows it
    (`SavePointDropdown.tsx:153`), so an html-it save point reads "10 slides", not "0 slides".
  - **Restore.** `restore_version` (`session_manager.py:3816`) writes the story back inside its own
    transaction, as the prototype does.
- **Duplicate.** `SessionManager.duplicate_session` (`session_manager.py:1693`), behind `POST
  /{session_id}/duplicate` (`src/api/routes/sessions.py:676`), copies the story into the new session:
  - from the live deck, it copies the owner's current story;
  - with `version_number`, it copies that save point's `htmlit_story`;
  - the copied story starts at `version` 1 in the new session, and the copy's deck row gets the topic
    count as `slide_count` (duplicate copies it from the deck dict, `session_manager.py:1746`).

  So a copy of an html-it deck is an html-it deck.
- **Title.** One writer: the existing first-message title generation (`run_title_gen`,
  `chat_service.py:2086`). The story writer does not rename the session. In html-it mode the
  architect returns before its `title` state write, and before `write_deck_level_columns`.
- **MCP.** The turn's `COMPLETE` metadata carries `htmlit_saved`. On a completed turn, `deck_changed`
  (`src/api/mcp_server.py:941`) is true only when the intent is `build` or `edit` **and** `htmlit_saved`
  is true. A failed save never completes the turn (see "When the story writer fails").

## Building and serving the deck

- Tellr stores the story, not the built HTML. The three files are built from it:
  - `deck.html` with `build_demo_deck.build`;
  - `runbook.html` with `build_demo_runbook.render`;
  - `deck_presenter.html`, which is the vendored `template-present-notes.html` as is.
- **Cache [call].** Built HTML is cached in process, keyed by the SHA-256 of the story JSON and the
  vendored kit version, with a small bound (64 entries). Opening Present loads the deck three times
  (the deck, then the presenter's two previews), so the cache keeps it to one build. `topic_count`,
  `whole_say_gaps`, `architect_view`'s headlines, and the MCP preview read the same cached deck.
- **Kit upgrades.** A newer vendored kit rebuilds every deck in its current template. If a stored
  story no longer builds, the deck route returns a 200 page, under the same headers, saying "This deck
  was made with an earlier html-it. Send any message in the chat to rebuild it." The next build or
  edit turn revises the story. A kit-compatibility unit test builds a set of stored-story fixtures with
  the vendored kit: both worked examples, the prototype's tested story, and a story without
  `whole_say`. Every re-vendor must pass it.

## Viewing, presenting, and editing

- **The deck view.** `GET /api/sessions/{id}/slides` adds an `htmlit` block (version, title, mode,
  updated time, vendored kit version), as the prototype does. When it is present, the editor shows
  `HtmlitDeckFrame` in place of `SlideViewer`
  (`frontend/src/components/SlideViewer/SlideViewer.tsx`, mounted from
  `frontend/src/components/Layout/AppLayout.tsx`). The frame is named `htmlit-deck`, which html-it's
  presenter needs to find the deck.
- **Present.** It is html-it's own presenter (`template-present-notes.html`, 0.5.3), opened in one of
  two ways:
  - the deck's own Present button;
  - Tellr's Present button, through html-it's host protocol. Tellr sends `{type: "htmlit:host-cmd",
    cmd: "state"}` and reads the `presenter` link from `htmlit:host-state`.
    - The link is relative, so Tellr resolves it against the deck frame's URL.
    - Tellr opens it with `window.open` **without** `noopener`. The presenter finds the deck through
      `window.opener` and the frame named `htmlit-deck` (`template-present-notes.html:195` to `:221`).

  Tellr's own presenter window (`/sessions/:id/present`,
  `frontend/src/components/Presenter/PresenterPage.tsx`) is not used for an html-it deck. Opened
  directly, it shows one line saying the deck presents from its own Present button, with a link back.
- **Pane sizes.** html-it keeps the presenter's pane sizes in `localStorage`. The presenter is served
  sandboxed, with no storage, so a resized layout lasts until the presenter window closes, then
  returns to the default. html-it already handles the blocked storage without errors (the `PANES_KEY`
  block in `template-present-notes.html`; see [The PR body discloses](#the-pr-body-discloses)).
- **Editing.** Chat edits revise the story and rebuild the whole deck. Tellr's per-slide tools are
  hidden for an html-it deck: "Edit slide HTML" and `HTMLEditorModal`, reorder, duplicate slide,
  delete, insert, the notes editor, and verification.
- **The deck's own Edit button** stays. It lets the user pick part of a slide and write what should
  change. With no host unlocking Send (`htmlit:edit-host`, in `examples/demo-package/DEMO_DECK.html`),
  Send copies the request to the clipboard (the frame allows `clipboard-write`). The user then pastes
  it into Tellr's chat, and the story writer revises. Picks queued in the panel last until the frame
  reloads, because the sandbox blocks `sessionStorage`. Wiring Send straight into the chat is a
  follow-up.
- **Talk track fields.** Tellr's talk track and notes fields (`session_slides.talk_track`,
  `speaker_notes`, PR #395) are not filled for an html-it deck. html-it's presenter and runbook carry
  the script.

### Refused routes

For an html-it deck these return 409 "This is an html-it deck. Change it through the chat.", or, for
exports, 409 "This is an html-it deck. Export it from the deck's Print menu.":

- **Slides** (`src/api/routes/slides.py`):
  - `POST ""` (`:190`), `PUT /reorder` (`:278`);
  - `PATCH /{index}` (`:348`), `PATCH /{index}/notes` (`:418`), `POST /{index}/duplicate` (`:476`),
    `DELETE /{index}` (`:546`), `PATCH /{index}/verification` (`:623`);
  - `PATCH /versions/{n}/verification` (`:787`), `POST /versions/sync-verification` (`:842`).
- **Verification** (`src/api/routes/verification.py`): `POST /api/verification/{slide_index}` (`:111`),
  `POST /api/verification/{slide_index}/feedback` (`:298`).
- **Export** (`src/api/routes/export.py`):
  - `POST /api/export/pptx` (`:541`), `/pptx/async` (`:725`);
  - `/pptx/editable` (`:1065`), `/pptx/editable/huashu/from-html` (`:1399`);
  - `/pptx/editable/from-records` (`:948`) and `/pptx/editable/from-images` (`:1015`). Their `session_id`
    is optional (`:942`, `:1007`), so each refuses only when one is sent and names an html-it deck.
- **Google Slides** (`src/api/routes/google_slides.py`): `POST /api/export/google-slides` (`:361`),
  `/from-records` (`:547`), `/from-huashu` (`:619`).

These routes keep working: `POST /versions/create` (`:742`, covered by "The manual save point" above),
`GET /versions`, `GET /versions/current`, `GET /versions/{n}`, and `POST /versions/{n}/restore`.

## Exports

An html-it deck exports through its own Print menu. That menu builds a `.pptx` in the browser with one
picture per settled topic, the whole-slide script as speaker notes, and live link hot spots (html-it
`CAPABILITIES.md`, "Export to PowerPoint"), or prints a Portable Document Format (PDF) file. The slide text is a picture, so it cannot
be edited in PowerPoint or Google Slides (see [The PR body discloses](#the-pr-body-discloses)).

- **PowerPoint and PDF.** The deck's Print menu does both inside the frame, which allows downloads and
  modals.
- **Google Slides.** Download the `.pptx` from the Print menu, then open it in Google Slides (upload
  it to Google Drive and open it with Google Slides). This is html-it's own instruction, and the deck
  links to Google Drive when the file is saved.
- **Tellr's Export menu.** On an html-it deck, the menu shows these two lines in place of its export
  items, and starts nothing new.
- The export block loads html-to-image and PptxGenJS from `cdn.jsdelivr.net`, pinned by version and
  integrity hash, and embeds DM Sans from `fonts.googleapis.com` and `fonts.gstatic.com` (see the CSP in "Security").

## MCP

- `create_deck` and `edit_deck` need no change: both run on the graph engine
  (`src/api/mcp_server.py:559`, `deck_mode="agent"`), so they reach the story writer.
- `get_deck_status` and `get_deck` read `reply` from the turn's last assistant `llm_response` row
  (`mcp_server.py:924` to `:931`). That is the story writer's reply on a saved turn, and the
  architect's on a `discuss` or `ask_data` turn.
- When ready, both build their reply in `_build_deck_reply` (`mcp_server.py:624`). For an html-it deck
  it sets `slide_count` to the topic count and calls a new `build_htmlit_preview(deck_html, deck_url)`
  in `src/services/mcp_deck_preview.py`. The preview is:
  - the deck title;
  - an ordered list of the topics' headlines, read from the built deck's topic headers;
  - the line "Preview: open the full html-it deck in tellr", with the link.

  It is a few kilobytes, well under `MCP_RESULT_BUDGET_BYTES` (`mcp_deck_preview.py:32`). The JSON
  part keeps its shape.
- `deck_changed` is set as "Storage, stop, and save points" describes (its MCP item).
- Speaker notes and read-aloud scripts never appear in the reply. A new test mirrors
  `test_get_deck_reply_keeps_speaker_notes_out` (`tests/unit/test_mcp_server.py:4039`) for an html-it
  deck.

## Security

The prototype's design, with tighter resource limits.

- **The route.** `GET /api/sessions/{id}/htmlit/{file}` serves only `deck.html`, `deck_presenter.html`,
  and `runbook.html`, from one folder path, so the deck opens its presenter by the relative name
  html-it writes into `data-notes-url`. It checks `CAN_VIEW` (`_check_deck_permission_for_session`,
  `src/api/routes/_authz.py:187`), sends `Cache-Control: no-store`, and builds from the stored story
  through the cache.
- **The middleware.** The route marks its response, and `SecurityHeadersMiddleware`
  (`src/api/middleware/security_headers.py`) replaces the headers for these three responses only.
  Every other response keeps today's headers: `X-Frame-Options: DENY` and `Referrer-Policy:
  same-origin` on every response (`_STATIC_HEADERS`, `:106`), and `DOCUMENT_CSP` (`:90`) or `API_CSP`
  (`:104`).
- **What the three files get:**

  | Header | `deck.html` | `deck_presenter.html`, `runbook.html` |
  |---|---|---|
  | `Content-Security-Policy` | the sandbox and resource policy below | the same, plus `frame-ancestors 'self'` |
  | `X-Frame-Options` | removed | `SAMEORIGIN` |
  | `Referrer-Policy` | `no-referrer` | `no-referrer` |
  | `Cache-Control` | `no-store` | `no-store` |

- **The policy.** `sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals
  allow-downloads; default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; style-src
  'unsafe-inline' https://fonts.googleapis.com; font-src data: https://fonts.gstatic.com; img-src data:
  blob:; connect-src https://cdn.jsdelivr.net https://fonts.googleapis.com https://fonts.gstatic.com;
  frame-src 'self'; form-action 'none'; base-uri 'none'; object-src 'none'`.
  - The `sandbox` has no `allow-same-origin`, so the page runs in an opaque origin. Its script runs,
    but it cannot read Tellr's cookies or storage, or call Tellr's application programming interface (API) as the user.
  - The prototype's `allow-forms` is dropped. No vendored page has a `<form>`, and `form-action
    'none'` would block one anyway.
  - `connect-src` covers html-to-image's font fetch during export.
  - `frame-src 'self'` lets the presenter show the deck in its previews. A browser test proves it holds
    inside an opaque origin.
  - The editor's frame carries the same sandbox list.
  - Links the deck opens escape the sandbox, which is why `check_story` allows only `https:` and
    `http:` URLs in the story.
- **Framing.** The presenter and runbook allow framing only by Tellr's own pages. `deck.html` allows
  any framer, for a reason. The presenter frames the deck in its "On screen now" and "Up next"
  previews, and the presenter is itself sandboxed, so its origin is opaque. An opaque origin never
  matches `'self'`, and CSP cannot name it, so any `frame-ancestors` rule would blank the previews.
  The trade-off, as in Enrich: any page can frame a deck the user can already open. The framed deck is
  still an opaque origin with no access to Tellr, and it has no action that changes anything, so
  framing it gains a page nothing.
- **`postMessage`.**
  - Tellr acts only on messages whose `event.source` is the deck frame's window and whose `type` it
    expects (`htmlit:host-state`).
  - Tellr sends `htmlit:host-cmd` with `targetOrigin` `"*"`, because an opaque origin cannot be named.
    The command carries nothing secret (`state`).
  - The deck answers `state` from whichever window is its parent, and acts on `builds` only from its
    parent on its own web origin (`examples/demo-package/DEMO_DECK.html:2490` to `:2492`).
  - The deck posts `htmlit:host-state`, which carries the presenter's link token, only to its own web
    origin, which is Tellr's.

## The vendored kit

- html-it 0.5.3, from Morgan's installed release `/Users/morgan.williams/.claude/plugins/marketplaces/html-it`
  (`plugin.json` 0.5.3, commit `32c31cf`), vendored with the prototype's `scripts/sync_html_it_kit.sh`.
  - The script copies the twelve files the builders and story writer read, and rewrites
    `src/vendor/html_it/PROVENANCE.md` with the version, the commit, and a SHA-256 hash per file.
    `tests/unit/test_htmlit_deck.py` checks the hashes.
  - 0.5.3's builders read no file outside that list.
  - The built deck's chrome and engine come from `examples/demo-package/DEMO_DECK.html`
    (`build_demo_deck.py:23`), which is in the list. `template-present-deck.html` is not vendored.
- Never vendor from the field copy (`fe-html-it@fe-vibe`, 0.4.1), or from a working clone on another
  branch.
- 0.5.3 is what carries Morgan's presenter work into Tellr:
  - fixed pane sizes across builds, with a scrolling read-aloud box;
  - the drag bar and corner grip;
  - the Builds-off whole-slide script, with both worked examples now writing `deck.whole_say`.

## Porting the prototype

The prototype is ported onto `feat/htmlit-default-deck` from `origin/main`, not rebased. Main was 342
commits ahead of its base `b11fde3`.

| Prototype piece | Here |
|---|---|
| `src/services/htmlit_deck.py`: kit loading, render, `check_story`, warnings, storage, `story_in_message`, the prompt | Kept. `session_is_htmlit` becomes `session_kind`, which fails closed on turns. `check_story` adds the URL, whole-slide, and stray-key checks. The prompt takes the story-writer payload. The build cache, `architect_view`, and `strip_for_legacy` are new. |
| `_send_message_streaming_htmlit` in `chat_service.py`, a side path that skipped the graph | Dropped. Its work moves into the `story_writer` node, and its save point and rename are dropped (see "Storage, stop, and save points"). |
| `src/database/models/htmlit_deck.py` | Kept without `kit_version`, plus its `_migrate_*` step. |
| `restore_version` hook in `session_manager.py` | Kept. `create_version` and `duplicate_session` gain the story. |
| `/htmlit/{file}` route and the `htmlit` block in `sessions.py` | Kept, plus the cache, and the fallback page in place of a 500 (prototype `sessions.py:1271`). |
| `security_headers.py` marker and policies | Kept, plus the resource limits, without `allow-forms`. |
| `HtmlitDeckFrame.tsx`, the `AppLayout.tsx` switch, the `api.ts` helpers | Kept. The frame gains its name and the Present bridge. |
| `scripts/sync_html_it_kit.sh`, `src/vendor/html_it/` | Kept, re-vendored at 0.5.3. |
| `tests/unit/test_htmlit_deck.py` | Kept and extended. |
| `frontend/vite.proto.config.ts` (prototype worktree), `/Users/morgan.williams/Vibe/tellr_conversation/proto_run_050/proto_app.py` (run folder) | Not ported; both were only for launching the prototype. |

## Hazards the builder must close

Each rule lives in its own section. This is the checklist:

- [ ] **Three entry points.** Browser chat (`POST /chat/stream`, `POST /chat/async`), the job queue,
  and MCP all reach `send_message_streaming`, so the branch in [Routing](#routing) and
  [The architect on an html-it deck](#the-architect-on-an-html-it-deck) covers all three. A test
  covers each.
- [ ] **The slides read** never fails because of html-it ([Which sessions are html-it decks](#which-sessions-are-html-it-decks), quiet fallback).
- [ ] **Kind drift**: rules 1 and 2 of `session_kind` decide, not the dropdown ([Which sessions are html-it decks](#which-sessions-are-html-it-decks)).
- [ ] **Describe-only** turns never reach the story writer ([Routing](#routing)).
- [ ] **Release pin**: the story writer reads the session's pinned release, never the active one ([The model call](#the-model-call)).
- [ ] **No slide rows** on an html-it turn ([Anti-goals](#anti-goals-a-failure-even-if-it-technically-works)).

## Testing

- **Backend unit tests** (`uv run --no-sync pytest tests/unit`):
  - `session_kind`: its four rules, inactive and imported rows, and fail closed on turns but quiet on
    `GET /slides`.
  - **The seed:**
    - it runs once and sets the default;
    - it survives a later set-default, clear-default, or soft delete;
    - it takes a suffixed name on a clash, and never aborts startup;
    - with no `data_migrations` table, it runs once and seeds again after a hard delete;
    - the seeded row passes the compiler and the list endpoint.
  - The html-it row's `PUT` accepts a rename, and answers 409 to manifest or token changes.
  - **Legacy:** the lock clears the html-it design system and seeds the default slide style. The
    two-message test covers the chat sync and the agent-config PUT, and a load-profile test covers
    the fourth writer.
  - The router: each intent, describe-only, html-it versus slides.
  - **The architect in html-it mode:**
    - `architect_view` validates, and the payload fields resolve "topic 3" to position 2;
    - `_plan_answer(htmlit=True)` never refuses;
    - the image tool is not bound;
    - an edit with operations and inserts reaches the story writer, with no `session_slides` row
      written, and no `write_deck_level_columns`, no title write, and no say at `:5437`;
    - a pasted story makes no architect model call.
  - **State:** the five new keys are in `_EMPTY_FOR`; `user_request` comes from
    `initial["architect_message"]`; `analyst_synthesis` holds the spotlighted copy, concatenates
    across two rounds, and is empty after the rounds cap.
  - **The story writer, with a fake adapter:**
    - write, and revise;
    - retry on a schema error, and on gaps and stray keys;
    - gaps after the retry are saved and listed;
    - a non-http(s) URL is refused in `products[].docs`, `acts[].url`, an `href`, and a `javascript:`
      value in a field that is not a link;
    - "change topic 3" end to end, with a fake model: the payload carries the edit fields with
      position 2, the third topic changes, and every other topic is byte for byte the same;
    - a build error keeps the stored deck and raises `HtmlitStoryNotBuiltError`;
    - a pasted story makes no model call, and a bad one saves nothing;
    - the reply is an `llm_response` after the architect's message.
  - **The failure path:** the chat's `ERROR` event carries "html-it's builder reported: …", not
    `GRAPH_TURN_FAILED_MESSAGE`; the request ends in `error` with that message; MCP reports it as
    `failed`. The existing ChatPanel rollback test is extended: the notice is `FAILED_NOTICE` and its
    detail is the html-it message.
  - **The runtime entry point:** its resolution matches `run`'s (the extended abstract syntax tree (AST) test), the identity
    sink records the builder definition with `prompt_owner="htmlit"`, the pinned configuration is
    used, and
    `PinnedInvocationEndpointError` is mapped.
  - **Stop:** after the save on a first build and on an edit; a foreign contributor's save refuses a
    stop.
  - **Save points:** exactly one per turn that saved a story, carrying `htmlit_story`, and none on a
    `discuss` turn. `POST /versions/create` and restore round-trip the story. Duplicate, live and from
    a version, copies it.
  - Every refused route returns its 409, and `from-records` and `from-images` only with an html-it
    `session_id`. A failed kind lookup on any of them answers 503.
  - The three file routes: their headers (the table above), and the fallback page.
  - The cache, the kit-compatibility fixtures, and the vendored hashes.
  - The MCP reply, its notes-out test, and `deck_changed`.
  - The session lists show an html-it deck with its topic count.
- **Frontend unit tests** (`npm run test:unit`, Vitest):
  - the frame and its name;
  - the dropdown's order and its disabled choices (design system, slide style, "None"), including the
    html-it entry on a Legacy deck, and the config re-read after a Legacy lock;
  - the hidden per-slide controls, and the Export menu's two lines;
  - the Present bridge: the `event.source` check, the relative link, and no `noopener`;
  - the new `TurnPhase` labels, `stopNeedsConfirmation`, the `stopDialogMessage` variant, and the
    conformance test;
  - the html-it row's panel line.
- **Browser tests**, on the shared headless browser (port 9555):
  - the deck route's CSP lets the deck load its export libraries and fonts;
  - the presenter shows the deck in its previews from an opaque origin;
  - with Builds off, the presenter reads each topic's whole-slide script.
- **Story-writer eval [call].** Tellr's eval harness accepts only the seven Graph Release roles
  (`evals/harness/config.py:110`), so the story writer gets a small eval of its own in
  `evals/story_writer/`:
  - two cases, run against the real model: one source with analyst figures, and one revise of a stored
    story;
  - deterministic scorers only: the story builds, there are no whole-slide gaps, and every figure in
    the story appears in the source or the analyst's figures;
  - each story's size is logged;
  - no large language model (LLM) judge yet; add one when someone tunes the prompt.

  No step here renders in a browser. If one is added, it runs through
  `/Users/morgan.williams/Vibe/tellr_conversation/eval_scripts/run_eval_shared_browser.py`.
- **Full local run before pushing.** Run the whole unit suite, the frontend unit suite, `tsc -b`, and
  `vite build`. #395 once went red on main because its checks never ran.

## Follow-up if Morgan approves html-it 0.5.4

Not in this PR. Morgan has not decided. If he approves, this folds in:

- **html-it 0.5.4.** The deck's host listener (`examples/demo-package/DEMO_DECK.html`, the
  `htmlit:host-cmd` handler at `:2490`, which today acts on `state` and `builds`) gains `{cmd: "export",
  format: "pptx", to: "host"}`.
  - The deck builds the `.pptx` and posts `{type: "htmlit:host-export", version: 1, name, bytes}` to
    its parent, with `targetOrigin` set to its own web origin, as `htmlit:host-state` does.
  - Like `builds`, it acts only on its parent on its own origin.
  - Released on html-it's `main`, then re-vendored, with the hash check covering `DEMO_DECK.html`.
- **`POST /api/export/google-slides/from-pptx`.** Tellr posts the bytes here after checking
  `event.source`.
  - **Who:** the deck's owner only, and the session must be an html-it deck. This is stricter than
    today's routes because the bytes come from the browser, while they build from the stored deck
    (`google_slides.py:574`, `:684`).
  - **Google auth:** the same checks as `/from-huashu` (`google_slides.py:652` to `:661`).
  - **Size and file checks:** a 50 megabyte (MB) cap enforced while streaming, before buffering. The bytes must
    be a PowerPoint file: a zip whose `[Content_Types].xml` names `presentationml`, read with a bound
    on entry count and uncompressed size, as a zip-bomb guard.
  - **Upload:** `_upload_session_deck` (`google_slides.py:512`), as the huashu route does (`:738`).
- Tellr's Export menu then gets a Google Slides item for an html-it deck.

## The PR body discloses

- The five items in [What we are asking you to accept](#what-we-are-asking-you-to-accept).
- The presenter's resized panes last until its window closes, because the sandbox has no storage.
- Merging the existing design system's logos and icons into html-it decks is the next PR.

## What's new (draft for the PR body)

```
## What's new

- **New decks are html-it decks.** Describe your story in the chat, and Tellr builds a whole deck with step-by-step builds.
- **A presenter view you can read aloud.** Click Present for a script per build, live previews, and panes you can resize.
- **Builds off reads the whole slide.** Turn Builds off, and the presenter reads one script for each whole slide.
- **Export from the deck's Print menu.** Save a PDF or a PowerPoint file that opens in Google Slides.
- **Tellr slides are still there.** In a new deck, pick another design system in the Design System menu to build Tellr slides.
```

## Constraints

- Follow Tellr's rules: plans in `docs/superpowers/plans/` with `Models:` tags, `uv sync --extra dev`
  in each worktree and `uv run`, the PR body's `## What's new`, and `tellr-code-review` before opening
  the PR.
- Push the branch to `origin` as the personal account, so checks run without approval.

## Left to the builder

- The wording of the chat replies and progress labels, in Tellr's existing style.
- The exact eval sources, within the shape above.

## How we'll know it works

- In a new browser session with a Genie Agent attached, ask for a deck about that data.
  - The deck's figures match the Genie answer.
  - A follow-up question gets a chat reply, and the deck version does not change.
  - "Change topic 3 to ..." revises the third topic and bumps the version.
- Present opens html-it's presenter. Its panes resize. With Builds off, each topic reads one
  whole-slide script that does not repeat its build lines.
- Stop during the story-writing phase leaves the deck as it was.
- The PowerPoint file from the Print menu opens in PowerPoint and in Google Slides, one picture per
  topic, with the scripts as notes.
- An MCP `create_deck`, then `get_deck`, returns an html-it deck, the topic-list preview, and no
  notes. A story that cannot be built reports as `failed`.
- An existing slides session, and a new Legacy session, behave exactly as before, over several
  messages.
- After an admin sets another default, or clears it, new sessions get Tellr slides.

## Review history

Morgan Williams's Claude Code session wrote this spec on 2026-12-04 from decisions Morgan made in
conversation on 2026-12-02 and 2026-12-03. It ports the local prototype branch `proto/htmlit-faithful`,
which was never pushed. Cold reviewers from the Elephant-Goldfish Model (EGM) reviewed it in three rounds:
zoom-out, design, and codebase details; then design and codebase details; then codebase details. The
round-3 fixes (the URL check on every string, the failed-turn wording, the load-profile writer, the edit
fields passed to the story writer, `prompt_owner`, and the nits) were applied after it and are
**unreviewed**. A prose review followed, and its fixes changed wording only. A second prose review
(round 2) and a plan-readiness review followed. Their fixes state each trade-off once, name the one
exception to the never-`str(e)` rule, make every reader but `GET /slides` and the dropdown fail closed,
and correct three anchors. A third prose review (round 3) returned Ready, 4/5. Its one fix moved the 503
from `create_version`, which every save point calls, to the `POST /versions/create` route. Tracing that
route showed it saves through `create_save_point`, which needs slides, so the route now saves an html-it
story through `create_version` directly. Round 4 (Ready, 4/5) found the turn's save point had the same
gap, so it calls `create_version` directly too. Round 5 (Ready, 4/5) had it pass the turn's request id.
Round 6 (Ready, 4/5) confirmed both. Its last wording fixes (the story inside `load`'s result, and the
seal, not the fence, handling Stop) are **unreviewed**.
