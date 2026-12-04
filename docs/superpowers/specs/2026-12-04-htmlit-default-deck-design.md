# html-it decks as Tellr's default deck: design

Status: revised 2026-12-04 by Morgan Williams's Claude Code session, after three cold reviews by the
Elephant-Goldfish Model (EGM) reviewers (zoom-out, design, codebase details). It carries decisions
Morgan made in conversation on 2026-12-02 and 2026-12-03. Calls made while writing, without Morgan,
are marked **[call]**. It ports the local prototype branch `proto/htmlit-faithful`, which was never
pushed.

## Intent

Robert asked on the 2026-11-30 call for the next PR to give Tellr "that HTML look", and said "we
probably set this as the new default because I think these look like nicer slides." This design does
that. New decks become html-it decks: one whole HTML deck with step-by-step builds, a presenter view
with a read-aloud script, and a talk-track runbook, all built by html-it's own builder from one JSON
story. Tellr keeps everything before the slides: the architect, the data analyst, and the user's
data tools. Tellr's slide builder stays for anyone who picks another design system.

Robert also asked whether this is "just a different prompt to the builders", or "rebuilding like the
whole ribbon, the whole presentation". Neither. html-it replaces the slide-by-slide stages and keeps
everything before them:

```
today:    message → architect ─┬─ needs data → data analyst ─┐
                               └─ build/edit ─────────────────┴→ foreman → builder → reviewer → fixer (per slide) → deck reviewer
html-it:  message → architect ─┬─ needs data → data analyst ─┐
                               └─ build/edit ─────────────────┴→ story writer → html-it builder → deck + presenter + runbook
```

Questions and discussion end at the architect in both, so a question never rebuilds the deck.

## Goals

- A new session is an html-it deck unless the user picks another design system or slide style.
- The user's data reaches the story: Genie Agents, Genie One, MCP connections, and AI Gateway
  services, through the architect and data analyst as today.
- The architect sees the html-it deck as it is on screen, so "topic 3" means the third topic.
- The presenter is html-it 0.5.3's own: adjustable panes (a drag bar and a corner grip), a fixed
  read-aloud box that scrolls, and, with Builds off, one whole-slide script per topic
  (`data-whole-say`) written for the slide shown whole.
- The story writer asks for a whole-slide script on every topic with builds, retries once when any
  is missing, and lists any still missing in its chat reply.
- Stop, timeout, and restore undo an html-it turn exactly as they undo a slides turn.
- MCP callers (`create_deck`, `get_deck_status`, `edit_deck`, `get_deck`) work on html-it decks.
- An admin can make another design system the default again with Tellr's existing controls.

## Non-goals

- Changing existing sessions. A session that already has Tellr slides keeps them, and its turns run
  exactly as today.
- Changing Legacy decks (`deck_mode = 'legacy'`; Legacy is Tellr's own name for that Deck Mode,
  beside Agent). They keep Tellr's slide builder, and the html-it design system never reaches them.
- Merging the existing design system's logos and icons into html-it decks. That is the next PR, and
  this PR's body says so. An html-it deck carries the official Databricks lockup and Lucide icons,
  as html-it builds it today.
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

A startup step, `_seed_htmlit_design_system`, runs from `_run_migrations` (`src/core/database.py:443`)
**after** the design-system migrations (`_migrate_design_system_tables` through
`_migrate_design_system_partial_name_index`, `src/core/database.py:571` to `:596`), so the columns
and the live-name index it relies on exist.

- **Identity.** The html-it row is the one with `created_by = "system:htmlit"`. Nothing else makes a
  design system an html-it deck. An imported bundle whose manifest happens to carry
  `"x-tellr-deck-kind"` is an ordinary design system, and an admin's edit cannot turn the built-in row
  into one (see "Admin actions").
- **Run once.** The step does nothing if any row with that `created_by` exists, active or deleted. It
  is also recorded in `data_migrations` (`_data_migration_applied` at `src/core/database.py:2336`,
  `_record_data_migration` at `:2353`). `_data_migration_applied` returns None when that table does
  not exist (`:2345`), and the step then relies on the `created_by` check alone, so it still runs only
  once.
- **What it writes, in one savepoint** (`conn.begin_nested()`), when no such row exists:
  1. a `design_system` row (`src/database/models/design_system.py:109`) with `created_by =
     "system:htmlit"`, `published = True`, a one-line description, and `manifest_json = {"name":
     <name>, "x-tellr-deck-kind": "htmlit"}`;
  2. the org default, the way `set_default_design_system` does it
     (`src/api/routes/settings/design_systems.py:821`): clear `is_default` on every other row, then
     set it on this one.
- **Name clash.** The live-name partial unique index `uq_design_system_name_active`
  (`src/database/models/design_system.py:226`) rejects a second live "html-it deck". The step tries
  "html-it deck", then "html-it deck (built in)", then "html-it deck (built in 2)". Any other error
  rolls back the savepoint and is logged; startup carries on, and the next boot tries again. A failed
  seed never aborts `_run_migrations`' transaction (`src/core/database.py:462`).
- **Survives the existing readers.** The minimal manifest must pass the style compiler
  (`ensure_compiled_style_content_current`, reached from `src/services/agent_resolution.py:144`) and
  the list endpoint (`GET /design-systems`, `design_systems.py:494`). A unit test runs both on the
  seeded row.

The default replaces whatever default the install had, once. The migration's docstring and the PR
body say so plainly. `get_default_design_system_id`'s docstring (`src/core/settings_db.py:116`) says
design systems "are all user-uploaded"; it is updated to name the one built-in row. Its logic does
not change.

### The off switch, and admin actions on the row

- **Off switch.** An admin makes another design system the default (`set-default`,
  `design_systems.py:821`), or clears the default (`clear-default`, `:865`), for example on an
  install whose old default was a slide style. Because the seed runs once, either choice sticks.
  Deleting the row also works.
- **Admin actions.** Settings hides Edit, Replace bundle, Templates, and Assets for the html-it row,
  and the API refuses them for it with 409 "The html-it design system is built in": `PUT /{ds_id}`
  (`:694`), template and asset writes, and the import that replaces a bundle. Set default, clear
  default, and delete stay.

### Which sessions are html-it decks

`htmlit_deck.session_kind(session_id)` answers `"htmlit"` or `"slides"` from stored facts, read on the
deck owner's session (the `_get_deck_owner_session` hop `resolve_engine_mode` uses,
`src/api/services/chat_service.py:152`):

1. the owner has a `session_htmlit_decks` row → `"htmlit"`;
2. else the owner has any `session_slides` row → `"slides"`;
3. else the owner's `agent_config.design_system_id` names an **active** row with `created_by =
   "system:htmlit"`, and the owner's `deck_mode` is not `'legacy'` → `"htmlit"`;
4. else → `"slides"`.

A deck's kind is fixed once its first deck is built. Because html-it turns never write
`session_slides` (see "The architect on an html-it deck"), rule 2 cannot capture an html-it deck.

**Fail closed.** On a chat or MCP turn, a lookup error fails the turn: `invoke_graph` raises, and the
turn ends with Tellr's usual failure message. This follows `resolve_engine_mode`'s rule that a
database error "is not an answer" (`chat_service.py:178`, #271 C24). Only two readers fall back
quietly, logging the error: `GET /slides` (it answers "no html-it deck") and the dropdown.

### Legacy decks never get the html-it design system

`deck_mode` is NULL when a session is created, and locks at the first message, in
`SessionManager.add_user_message` (`src/api/services/session_manager.py:2101`; the lock at `:2156` to
`:2171`). The browser seeds the default design system itself (`frontend/src/contexts/AgentConfigContext.tsx:276`),
so a Legacy session can be created holding the html-it row. The fix sits where the lock happens: when
the lock chooses `'legacy'` and the owner's `agent_config.design_system_id` is the html-it row, the
same transaction clears `design_system_id` and seeds the default slide style
(`get_default_slide_style_id`), as `_apply_org_default_style_source` (`src/api/routes/chat.py:326`)
would have with no default design system. Rule 3's `deck_mode` check is the backstop.

### New sessions and the dropdown

- New sessions take the org default through the paths that exist: `_apply_org_default_style_source`
  (`chat.py:326`), the browser mirror (`AgentConfigContext.tsx:276`), and MCP `create_deck`
  (`src/api/mcp_server.py:452`, default seeded at `:507`). None of them changes.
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
  `src/services/graph/nodes.py:1019`, used at `:4910`) leaves out the html-it row on a slides deck and
  is empty on an html-it deck, so the architect never proposes a design-contract change that would
  switch a deck's kind.

## The turn

### Turn state

`invoke_graph` (`src/services/graph/builder.py:255`) writes three keys on every invocation, next to
`describe_only` (`:369`), and `GraphState` (`src/services/graph/state.py`) declares them:

- `htmlit_deck`: `scoped(turn_id, session_kind(session_id) == "htmlit")`, read with `scoped_vals`, as
  `describe_only` is read (`src/services/graph/routers.py:83`).
- `user_request`: `scoped(turn_id, message)`, the user's message this turn. Neither the architect nor
  the analyst writes it. Today the message rides on `architect_message`, which the architect
  overwrites (`nodes.py:5168`) and the analyst overwrites (`nodes.py:6487`).
- `htmlit_saved`: `scoped(turn_id, None)`. The story writer sets it to `True` or `False`.

`data_analyst_node` also writes `analyst_synthesis: scoped(turn_id, synthesis)` beside
`analyst_figures` (`nodes.py:6488`), so the story writer has the analyst's answer after the architect
has replaced `architect_message`.

### The architect on an html-it deck

When `scoped_vals(state, "htmlit_deck")` is true, `architect_node` (`nodes.py:4687`) runs in html-it
mode. It calls the model with the same prompt and payload fields. What changes is what goes into the
fields, and what it does with the answer.

**What it sees.** The story is read once, and the payload's existing fields describe the deck as it
is on screen:

- `current_deck_spec`: a `DeckSpec` (`src/domain/deck_spec.py:158`) built in memory from the story by
  `htmlit_deck.architect_view(story)`. It has one `SlideSpec` per topic, in deck order: `position` is
  the topic's index, `purpose` is its headline, and `content_brief` is its whole-slide script (else its
  settled script). Title, audience, argument, and call to action come from the story, and
  `resolved_data.figures` from its key numbers. Nothing is written.
- `committed_slide_count`: the topic count.
- `slide_numbering` and `slide_references`: `architect_slide_payload`
  (`src/domain/slide_numbering.py:366`) over positions `0..n-1`, so "topic 3" and "slide 3" both
  resolve to the third topic. `slide_numbering` carries ints only (`slide_numbering.py:301`), so the
  headlines travel in `current_deck_spec`.
- `stage_slide`: always null (the deck frame has no Tellr stage).

No architect prompt change is needed. The prompt already reasons about slides by number and by the
spec's slides, and a topic is a slide to it. Had a change been needed, it would go through the eval
harness and `evals.harness.promote`, per Tellr's rules.

**What it skips.** In html-it mode the node keeps the model call, the answer's sanitising and parse
retry, the analyst's figures (`_code_owned_genie_figures`, `nodes.py:3580`), its chat message, and its
gateway and image bookkeeping. It skips everything that plans or writes Tellr slides:

- the build and edit guards in `_plan_answer` (`nodes.py:3156`): the persisted-spec guards, the
  operations plan (`_plan_operations_edit`, `:2628`), the position-set guard, the template bindings,
  and the alignment;
- every refusal they can raise, and `_degrade_edit` (`:2422`);
- `_apply_edit_plan` and `apply_slide_layout` (`:2772`, `:2819`; `:5241`);
- `SlideWriter().insert_pending_slides` (`:5380`);
- `rereview_committed_slides` (`:5526`);
- `write_deck_level_columns` (`:5732`), and the `title` writes (`:5658`, `:5714`).

It returns `architect_intent`, `architect_message`, and, on a build, the answer's `deck_spec` as the
story writer's outline.

**A pasted story.** When `user_request` already is a whole html-it story (`story_in_message`, kept
from the prototype), the architect in html-it mode makes no model call. It returns intent `build`
with the message "Building the deck from the story you gave."

### Routing

- `architect_router` (`routers.py`): when the destination is `"foreman"` and
  `scoped_vals(state, "htmlit_deck")` is true, it returns `"story_writer"`. The describe-only guard
  runs first and still ends the turn, so the arc-review sweeper never rebuilds an html-it deck.
- `build_graph` (`builder.py`) adds the `story_writer` node, adds `"story_writer"` to the architect's
  conditional-edge map, and a static edge `story_writer → END`. The router rules in `routers.py`'s
  docstring hold: one conditional-edge set per node, and no payload key read.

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
- `outline`: the architect's `deck_spec` on a build, else `architect_view(current_story)`.
- `data`: this turn's analyst figures (`_turn_analyst_figures`, `nodes.py:3605`),
  `scoped_vals(state, "analyst_synthesis")`, and the outline's `resolved_data`.
- `architect_message`: what the architect told the user this turn.
- `current_story`: the stored story, or absent on a first build.

### The story writer

Ported from the prototype's `story_for_turn` (`src/services/htmlit_deck.py` on `proto/htmlit-faithful`).

- **The prompt.** html-it's story guide (`DEMO_PACKAGE.md`), its JSON Schema, and its two worked
  examples, all vendored, plus Tellr's short rules block. The rules add, from 0.5.3: write
  `deck.whole_say` for every topic with builds, in two to four short beats ending on the settled
  question; and use only names and figures from `data` and `request`, never invented ones.
- **The checks.** `check_story` (schema, then both builds: deck and runbook) and the whole-slide
  check. The whole-slide check uses `build_demo_deck.whole_say_gaps(deck_html)` (html-it 0.5.3),
  plus any `deck.whole_say` key that names no topic in the deck. The builder only prints those to
  stderr (`build_demo_deck.py:184`), so Tellr compares the keys with the deck's topic ids itself.
- **One retry.** Any check failure, gaps and stray keys included, gets one retry with the problems
  fed back.
- **After the retry:**
  - Schema or build errors block the save. The stored deck is unchanged. The node persists a chat
    reply, "I could not build an html-it deck from that, so the deck is unchanged:", followed by up
    to eight of html-it's errors. It sets `htmlit_saved` to `False` and ends the turn normally. It
    does not raise, so the reply is not replaced by `GRAPH_TURN_FAILED_MESSAGE`
    (`chat_service.py:265`; the replacement happens at `:2060` to `:2081`).
  - Gaps or stray keys do not block the save. The chat reply lists them. The presenter then reads
    that topic's build lines in order, as html-it does.
- **The save.** One transaction (see "Storage, stop, and save points"), then `htmlit_saved` is set to
  `True`. The node never renames the session and never makes a save point.
- **Progress.** Two new `TurnPhase` values, `WRITING_STORY = "writing_story"` and `BUILDING_DECK =
  "building_deck"` (`src/services/graph/progress.py:65`), ranked after `GATHERING_DATA` in
  `PHASE_RANK`. Their labels and `frontend/src/types/turnProgress.ts` are added, and the frontend
  conformance test (`frontend/src/utils/turnProgress.conformance.test.ts`) is updated, so polling
  clients show "Writing the story" and "Building the deck".

### The model call

The story writer uses Tellr's own adapter, so it gets the Gateway tag, the retry policy, the process
limiter, the system client, and token usage like every graph call:

- `DatabricksModelAdapter().invoke(agent_key="builder", configuration=..., schema=StoryAnswer,
  prompt=...)` (`src/services/agent_runtime.py:601`). The adapter builds its client with
  `gateway_chat_model(component="generation", ...)` (`:641`), so usage counts in
  `system.ai_gateway.usage` (PR #396). `StoryAnswer` is a one-field model, `story: dict[str, Any]`.
  The adapter binds it as the output tool, and `check_story` validates what comes back.
- `configuration` is `saved_model_configuration(definition.content.model)` (`agent_runtime.py:228`)
  of the `builder` definition in **the session's pinned release**. It is resolved through a small new
  `AgentRuntime.resolve_definition(graph_release_id, agent_key)`, which has `run`'s exact error mapping
  (`agent_runtime.py:1061` to `:1087`). The pinned release's endpoint and its own `max_tokens` apply,
  with no override. A story cut short by a low `max_tokens` fails the schema check; it is retried once,
  then reported as above. The eval logs each story's size, so a tight limit shows up there.
- A `ModelProviderUnavailableError` becomes `PinnedInvocationEndpointError` (`src/services/persisted_graph_release.py:105`),
  as `_run_resolved` does (`agent_runtime.py:1353`), so `_send_message_streaming_graph` shows its
  pinned-configuration error, as for every other node.
- The runtime's agent-key check (`MODEL_DRIVEN_AGENT_KEYS`) is not touched. If an existing AST test
  pins every resolve path to `run`'s, `resolve_definition` is added to it.

### Why the story writer is not a Graph Release role

Graph Releases are built around exactly seven roles:

- `AgentKey` and `GRAPH_V1_AGENT_KEYS` (`src/services/graph_definition_manifest.py:61`, `:70`);
- the bootstrap's `_EXPECTED_AGENT_KEYS` (`src/services/graph_configuration_bootstrap.py:41`), which
  is checked against every persisted release (`:132`);
- the code-ship comparison of "the active release's seven definitions" with "the packaged manifest's
  seven" (`src/services/graph_configuration_shipping.py:1`);
- a frozen manifest that "has no generator since #271";
- 64 files that reference the keys.

An eighth role would change every persisted release's validation. On an install where an admin has
hand-edited a role, the code-ship would publish nothing until an admin adopted it.

So in this PR the story writer's prompt is code-owned and versioned with the vendored kit: it is
html-it's own guide, schema, and examples, and html-it's releases are where it changes. It borrows
the builder role's endpoint and limits. **Robert has nothing to do beyond review and merge:** no
release to publish, and no admin step after deploy. Making the story writer a tunable Graph Release
role is a follow-up if Robert wants one.

## Storage, stop, and save points

- **The story.** `session_htmlit_decks` (`HtmlitDeck`, from the prototype) has one row per deck owner
  session, holding `story_json` and `version`. The prototype's `kit_version` column is dropped,
  because nothing reads it. The version shown in the deck frame comes from the vendored kit's
  `PROVENANCE.md`. The table is created by `create_all` on fresh installs, and by an idempotent
  `_migrate_*` step on existing ones (the pattern of `_migrate_session_slide_speaker_notes`,
  `src/core/database.py:1574`).
- **The deck row.** The mutation log needs a `session_slide_decks` row: `record_shared_deck_mutation`
  requires one (`src/services/shared_deck_attribution.py:64`), and the event table's check constraint
  allows only the existing operation names (`src/database/models/session.py:501`). So the save creates
  the owner's deck row if there is none, with the story's title and no slides, and records
  `operation="save_deck", object_type="deck"`. This is the only `session_slide_decks` write on an
  html-it turn. The architect's deck-level write stays skipped.
- **The save transaction.** `fence_turn_write(db)` (`src/services/generation_fence.py:63`), then the
  story upsert (version + 1), the deck row if needed, and the mutation record, in one transaction, as
  `SlideWriter` does (`src/api/services/slide_repository.py:214`, `:279`). A stopped turn's write is
  refused by the fence. A contributor's save is attributed to the contributor, so `_foreign_change_since`
  (`src/services/generation_rollback.py:384`) sees it.
- **Stop and rollback.** `take_generation_snapshot` (`generation_rollback.py:183`) also records the
  owner's `session_htmlit_decks` row, or "no row". `_restore_deck` (`:436`) puts it back, or deletes
  a row the turn created, in the same restore. So a Stop, a timeout, or an orphan recovery undoes the
  story with everything else, and the seal (`seal_generation`, `:305`) is the commit point as today.
- **Save points.** There is still one save point per completed turn, minted after the seal, never in a
  node (`chat_service.py:2187` to `:2229`). On an html-it deck it is minted only when `htmlit_saved`
  is true, and is described as "html-it deck: wrote the story" or "html-it deck: revised the story".
  `SessionManager.create_version` (`src/api/services/session_manager.py:3529`) adds `htmlit_story` to
  the save point's `deck_json` whenever the owner has a story. So `POST /versions/create`
  (`src/api/routes/slides.py:742`) on an html-it deck saves the story too. `restore_version`
  (`session_manager.py:3816`) writes it back inside its own transaction, as the prototype does.
- **Title.** One writer: the existing first-message title generation (`run_title_gen`,
  `chat_service.py:2086`). The story writer does not rename the session, and the architect's title
  write is skipped in html-it mode.
- **MCP.** The turn's `COMPLETE` metadata carries `htmlit_saved`. `deck_changed`
  (`src/api/mcp_server.py:941`) is true only when the intent is `build` or `edit` **and**
  `htmlit_saved` is not `False`.

## Building and serving the deck

- Tellr stores the story, not the built HTML. The three files are built from it:
  - `deck.html` with `build_demo_deck.build`;
  - `runbook.html` with `build_demo_runbook.render`;
  - `deck_presenter.html`, which is the vendored `template-present-notes.html` as is.
- **Cache [call].** Built HTML is cached in process, keyed by the SHA-256 of the story JSON and the
  vendored kit version, with a small bound (64 entries). Opening Present loads the deck three times
  (the deck, then the presenter's two previews), so this keeps it to one build. `topic_count`,
  `whole_say_gaps`, and the MCP preview read the same cached deck.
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
  host protocol needs.
- **Present.** It is html-it's own presenter (`template-present-notes.html`, 0.5.3), opened in one of
  two ways:
  - the deck's own Present button;
  - Tellr's Present button, through html-it's host protocol. Tellr sends `{type: "htmlit:host-cmd",
    cmd: "state"}` and reads the `presenter` link from `htmlit:host-state`. That link is relative, so
    Tellr resolves it against the deck frame's URL.

  Tellr's own presenter window (`/sessions/:id/present`,
  `frontend/src/components/Presenter/PresenterPage.tsx`) is not used for an html-it deck. Opened
  directly, it shows one line saying the deck presents from its own Present button, with a link back.
- **Pane sizes.** html-it keeps the presenter's pane sizes in `localStorage`. The presenter is served
  sandboxed, with no storage, so a resized layout lasts until the presenter window closes, then
  returns to the default. html-it already handles the blocked storage without errors (the `PANES_KEY`
  block in `template-present-notes.html`). The PR body says so.
- **Editing.** Chat edits revise the story and rebuild the whole deck. Tellr's per-slide tools are
  hidden for an html-it deck: "Edit slide HTML" and `HTMLEditorModal`, reorder, duplicate, delete,
  insert, the notes editor, and verification.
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

- slides (`src/api/routes/slides.py`): `POST ""` (`:190`), `PUT /reorder` (`:278`), `PATCH /{index}`
  (`:348`), `PATCH /{index}/notes` (`:418`), `POST /{index}/duplicate` (`:476`), `DELETE /{index}`
  (`:546`), `PATCH /{index}/verification` (`:623`), `PATCH /versions/{n}/verification` (`:787`),
  `POST /versions/sync-verification` (`:842`);
- verification (`src/api/routes/verification.py`): `POST /api/verification/{slide_index}` (`:111`),
  `POST /api/verification/{slide_index}/feedback` (`:298`);
- export (`src/api/routes/export.py`): `POST /api/export/pptx` (`:541`), `/pptx/async` (`:725`),
  `/pptx/editable/from-records` (`:948`), `/pptx/editable/from-images` (`:1015`), `/pptx/editable`
  (`:1065`), `/pptx/editable/huashu/from-html` (`:1399`);
- Google Slides (`src/api/routes/google_slides.py`): `POST /api/export/google-slides` (`:361`),
  `/from-records` (`:547`), `/from-huashu` (`:619`).

The version routes `POST /versions/create` (`:742`, covered by `create_version` above), `GET
/versions`, `GET /versions/current`, `GET /versions/{n}`, and `POST /versions/{n}/restore` keep
working.

## Exports

An html-it deck exports through its own Print menu. That menu builds a `.pptx` in the browser with one
picture per settled topic, the whole-slide script as speaker notes, and live link hot spots (html-it
`CAPABILITIES.md`, "Export to PowerPoint"), or prints a PDF. The slide text is a picture, so it cannot
be edited in PowerPoint or Google Slides. The PR body says so.

- **PowerPoint and PDF.** The deck's Print menu does both inside the frame, which allows downloads and
  modals.
- **Google Slides.** Download the `.pptx` from the Print menu, then open it in Google Slides (upload
  it to Google Drive and open it with Google Slides). This is html-it's own instruction, and the deck
  links to Google Drive when the file is saved.
- **Tellr's Export menu.** On an html-it deck, the menu shows these two lines in place of its export
  items, and starts nothing new.
- The export block loads html-to-image and PptxGenJS from `cdn.jsdelivr.net`, pinned by version and
  integrity hash, and embeds DM Sans from `fonts.googleapis.com` and `fonts.gstatic.com` (see the CSP).

## MCP

- `create_deck` and `edit_deck` need no change: both run on the graph engine (`src/api/mcp_server.py:559`,
  `deck_mode="agent"`), so they reach the story writer.
- `get_deck_status` (when ready) and `get_deck` build their reply in `_build_deck_reply`
  (`src/api/mcp_server.py:624`). For an html-it deck it sets `slide_count` to the topic count and calls
  a new `build_htmlit_preview(deck_html, deck_url)` in `src/services/mcp_deck_preview.py`. The preview
  is the deck title, an ordered list of the topics' headlines read from the built deck's topic
  headers, and the line "Preview: open the full html-it deck in tellr", with the link. It is a few
  kilobytes, well under `MCP_RESULT_BUDGET_BYTES` (`mcp_deck_preview.py:32`). The JSON part keeps
  its shape.
- `deck_changed` follows `htmlit_saved` (see "Storage, stop, and save points").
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
    but it cannot read Tellr's cookies or storage, or call Tellr's API as the user.
  - The prototype's `allow-forms` is dropped. No vendored page has a `<form>`, and `form-action
    'none'` would block one anyway.
  - `connect-src` covers html-to-image's font fetch during export.
  - `frame-src 'self'` lets the presenter show the deck in its previews. A browser test proves it holds
    inside an opaque origin.
  - The editor's frame carries the same sandbox list.
- **Framing.** The presenter and runbook allow framing only by Tellr's own pages. `deck.html` allows
  any framer, for a reason. The presenter frames the deck in its "On screen now" and "Up next"
  previews, and the presenter is itself sandboxed, so its origin is opaque. An opaque origin never
  matches `'self'`, and CSP cannot name it, so any `frame-ancestors` rule would blank the previews.
  The trade-off, as in Enrich: any page can frame a deck the user can already open. The framed deck is
  still an opaque origin with no access to Tellr, and it has no action that changes anything, so
  framing it gains a page nothing.
- **`postMessage`.** Tellr acts only on messages whose `event.source` is the deck frame's window and
  whose `type` it expects (`htmlit:host-state`). It sends commands to the frame with `targetOrigin`
  `"*"`, because an opaque origin cannot be named, and they carry nothing secret (`state`). The deck
  acts on host commands only from its parent on its own web origin (html-it's rule, in the vendored
  `examples/demo-package/DEMO_DECK.html` host listener).

## The vendored kit

- html-it 0.5.3, from Morgan's installed release `/Users/morgan.williams/.claude/plugins/marketplaces/html-it`
  (`plugin.json` 0.5.3, commit `32c31cf`), vendored with the prototype's `scripts/sync_html_it_kit.sh`.
  The script copies the twelve files the builders and story writer read, and rewrites
  `src/vendor/html_it/PROVENANCE.md` with the version, commit, and a SHA-256 hash per file.
  `tests/unit/test_htmlit_deck.py` checks the hashes. 0.5.3's builders read no file outside that list.
  The built deck's chrome and engine come from `examples/demo-package/DEMO_DECK.html`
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
| `src/services/htmlit_deck.py`: kit loading, render, `check_story`, warnings, storage, `story_in_message`, the prompt | Kept. `session_is_htmlit` becomes `session_kind`, which fails closed on turns. `check_story` adds the whole-slide and stray-key checks. The prompt takes the story-writer payload. The build cache and `architect_view` are new. |
| `_send_message_streaming_htmlit` in `chat_service.py`, a side path that skipped the graph | Dropped. Its work moves into the `story_writer` node, and its save point and rename are dropped (see "Storage, stop, and save points"). |
| `src/database/models/htmlit_deck.py` | Kept without `kit_version`, plus its `_migrate_*` step. |
| `restore_version` hook in `session_manager.py` | Kept. `create_version` gains the story. |
| `/htmlit/{file}` route and the `htmlit` block in `sessions.py` | Kept, plus the cache and the fallback page instead of a 500 (prototype `sessions.py:1271`). |
| `security_headers.py` marker and policies | Kept, plus the resource limits, without `allow-forms`. |
| `HtmlitDeckFrame.tsx`, the `AppLayout.tsx` switch, the `api.ts` helpers | Kept. The frame gains its name and the Present bridge. |
| `scripts/sync_html_it_kit.sh`, `src/vendor/html_it/` | Kept, re-vendored at 0.5.3. |
| `tests/unit/test_htmlit_deck.py` | Kept and extended. |
| `frontend/vite.proto.config.ts` (prototype worktree), `/Users/morgan.williams/Vibe/tellr_conversation/proto_run_050/proto_app.py` (run folder) | Not ported; both were only for launching the prototype. |

## Hazards the builder must close

- **Three entry points.** Browser chat (`POST /chat/stream`, `POST /chat/async`), the job queue, and
  MCP all reach `send_message_streaming`. The html-it branch sits in the graph's router and the
  architect node, so all three get it with no per-entry check. A test covers each.
- **The slides read.** `GET /slides` must never fail because of html-it. Its html-it lookup uses the
  quiet loader.
- **Kind drift.** Changing the design system on a built deck must not change its kind. Rules 1 and 2
  of `session_kind` decide, not the dropdown.
- **Describe-only.** The arc-review sweeper's describe-only turns must never reach the story writer.
- **Release pin.** The story writer reads the builder definition from the session's own pinned
  release, never the active one.
- **No slide rows.** No html-it turn may write `session_slides`, whatever the architect answers.

## Testing

- **Backend unit tests** (`uv run --no-sync pytest tests/unit`):
  - `session_kind`: its four rules, inactive and imported rows, and fail closed on turns but quiet on
    `GET /slides`.
  - The seed: runs once; sets the default; survives a later set-default, clear-default, or deletion;
    takes a suffixed name on a clash; never aborts startup; runs once without `data_migrations`; and
    the seeded row passes the compiler and the list endpoint.
  - The admin-action 409s on the html-it row.
  - The Legacy lock clears the html-it design system and seeds the default slide style.
  - The router: each intent, describe-only, html-it versus slides.
  - The architect in html-it mode: `architect_view` and the payload fields ("topic 3" resolves to
    position 2), and an edit with operations and inserts reaches the story writer. Assert that no
    `session_slides` row is written, and that `write_deck_level_columns` and the title write never
    run.
  - A pasted story: no architect model call.
  - The story writer, with a fake adapter: write; revise; retry on a schema error; retry on gaps and
    stray keys; gaps after the retry saved and listed; a build error keeps the stored deck, persists
    the html-it reply, and sets `htmlit_saved` to `False`.
  - The payload carries `user_request`, the analyst's figures, and `analyst_synthesis`.
  - The adapter call: `agent_key="builder"`, the pinned release's configuration, and
    `PinnedInvocationEndpointError` mapped.
  - Stop after the save rolls the story back; a foreign contributor's save refuses a stop.
  - Exactly one save point per turn that saved a story, carrying `htmlit_story`, and none on a
    `discuss` turn. `POST /versions/create` and restore round-trip the story.
  - Every refused route returns its 409.
  - The three file routes: their headers (the table above) and the fallback page.
  - The cache and the kit-compatibility fixtures; the vendored hashes.
  - The MCP reply, its notes-out test, and `deck_changed` after a failed save.
- **Frontend unit tests** (`npm run test:unit`, Vitest):
  - the frame and its name;
  - the dropdown's order and its disabled choices (design system, slide style, "None");
  - the hidden per-slide controls and the Export menu's two lines;
  - the Present bridge, including the `event.source` check and the relative link;
  - the new `TurnPhase` labels and the conformance test.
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
  - no LLM judge yet; add one when someone tunes the prompt.

  No step here renders in a browser. If one is added, it runs through
  `/Users/morgan.williams/Vibe/tellr_conversation/eval_scripts/run_eval_shared_browser.py`.
- **Full local run before pushing.** Run the whole unit suite, the frontend unit suite, `tsc -b`, and
  `vite build`. #395 once went red on main because its checks never ran.

## Follow-up if Morgan approves html-it 0.5.4

Not in this PR. Morgan has not decided. If he approves, this folds in:

- **html-it 0.5.4.** The deck's host listener (`examples/demo-package/DEMO_DECK.html`, the
  `htmlit:host-cmd` handler, which today acts only on `state` and `builds`) gains `{cmd: "export",
  format: "pptx", to: "host"}`. The deck then builds the `.pptx` and posts `{type: "htmlit:host-export",
  version: 1, name, bytes}` to its parent, with `targetOrigin` set to its own web origin, as
  `htmlit:host-state` does. Like `builds`, it acts only on its parent on its own origin. Released on
  html-it's `main`, then re-vendored, with the hash check covering `DEMO_DECK.html`.
- **`POST /api/export/google-slides/from-pptx`.** Tellr posts the bytes here after checking
  `event.source`.
  - **Who:** the deck's owner only, because the bytes come from the browser, unlike today's routes,
    which build from the stored deck (`google_slides.py:574`, `:684`). The session must also be an
    html-it deck.
  - **Google auth:** the same checks as `/from-huashu` (`google_slides.py:652` to `:661`).
  - **Size and file checks:** a 50 MB cap enforced while streaming, before buffering. The bytes must
    be a PowerPoint file: a zip whose `[Content_Types].xml` names `presentationml`, read with a bound
    on entry count and uncompressed size, as a zip-bomb guard.
  - **Upload:** `_upload_session_deck` (`google_slides.py:512`), as the huashu route does (`:738`).
- Tellr's Export menu then gets a Google Slides item for an html-it deck.

## What's new (draft for the PR body)

```
## What's new

- **New decks are html-it decks.** Describe your story in the chat, and Tellr builds a whole deck with step-by-step builds.
- **A presenter view you can read aloud.** Click Present for a script per build, live previews, and panes you can resize.
- **Builds off reads the whole slide.** Turn Builds off, and the presenter reads one script for each whole slide.
- **Export from the deck's Print menu.** Save a PDF or a PowerPoint file; open the PowerPoint file in Google Slides.
- **Tellr slides are still there.** Pick another design system in the Design System menu to build Tellr slides.
```

## Constraints

- Follow Tellr's rules: plans in `docs/superpowers/plans/` with `Models:` tags, `uv sync --extra dev`
  in each worktree and `uv run`, the PR body's `## What's new`, and `tellr-code-review` before opening
  the PR.
- Push the branch to `origin` as the personal account, so checks run without approval.

## Left to the builder

- The wording of the chat replies and progress labels, in Tellr's existing style.
- How `architect_view` fills `audience` and `argument` when a story leaves them out (plain defaults).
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
  notes.
- An existing slides session, and a new Legacy session, behave exactly as before.
- After an admin sets another default, or clears it, new sessions get Tellr slides.
