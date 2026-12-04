# html-it decks as Tellr's default deck: design

Status: written 2026-12-04 by Morgan Williams's Claude Code session, from decisions Morgan made in
conversation on 2026-12-02 and 2026-12-03. Calls made while writing, without Morgan, are marked
**[call]**. The prototype this ports is the local branch `proto/htmlit-faithful` (never pushed).

## Intent

Robert asked on the 2026-11-30 call for the next PR to give Tellr "that HTML look", and said "we
probably set this as the new default because I think these look like nicer slides." This design does
that. New decks become html-it decks: one whole HTML deck with step-by-step builds, a presenter view
with a read-aloud script, and a talk-track runbook, all built by html-it's own builder from one JSON
story. Tellr keeps everything that comes before the slides: the architect, the data analyst, and the
user's data tools. Tellr's slide builder stays available for anyone who picks another design system.

Robert also asked: "is this just a different prompt to the builders", or "are we talking about
rebuilding like the whole ribbon, the whole presentation"? Neither. html-it replaces the
slide-by-slide stages and keeps everything before them:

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
  services, through the architect and data analyst exactly as today.
- The presenter is html-it 0.5.3's own: adjustable panes (a drag bar and a corner grip), a fixed
  read-aloud box that scrolls, and, with Builds off, one whole-slide script per topic
  (`data-whole-say`) written for the slide shown whole.
- Every html-it deck the story writer makes has a whole-slide script for every topic with builds.
- PowerPoint, PDF, and Google Slides exports work for an html-it deck.
- MCP callers (`create_deck`, `get_deck_status`, `edit_deck`, `get_deck`) work on html-it decks.
- An admin can make another design system the default again with Tellr's existing control.

## Non-goals

- Changing existing sessions. A session that already has Tellr slides keeps them, and its turns run
  exactly as today.
- Changing Legacy decks (`deck_mode = 'legacy'`; Legacy is Tellr's own name for that Deck Mode,
  beside Agent). They keep Tellr's slide builder.
- Merging the existing design system's logos and icons into html-it decks. That is the next PR, and
  this PR's body says so. An html-it deck carries the official Databricks lockup and Lucide icons,
  as html-it builds it today.
- Editable text in exported slides. An html-it export is one picture per topic.
- Click-to-rewrite editing, and Tellr's per-slide editing tools, on html-it decks.
- Making the story writer an eighth Graph Release role (see "Why the story writer is not a Graph
  Release role").

## Anti-goals (a failure even if it technically works)

- An html-it deck that never saw the user's Genie or MCP data.
- A question about the deck that rebuilds it.
- A Tellr edit to html-it's built HTML. Tellr stores the story and builds again; the vendored kit
  is never edited by hand.
- A security exception wider than the three html-it file routes.

## How a session becomes an html-it deck

### The html-it design system [call]

A one-time data migration, `_seed_htmlit_design_system`, runs from `_run_migrations`
(`src/core/database.py:443`). It is recorded in the `data_migrations` table
(`src/database/models/data_migration.py`; helpers `_data_migration_applied` at
`src/core/database.py:2336` and `_record_data_migration` at `:2353`), so it runs once per database.
In one transaction it:

1. inserts a `design_system` row named "html-it deck" (`src/database/models/design_system.py:109`)
   with `published = True`, `created_by = "system:htmlit"`, a one-line description, and
   `manifest_json = {"name": "html-it deck", "x-tellr-deck-kind": "htmlit"}`;
2. sets it as the org default the way `set_default_design_system`
   (`src/api/routes/settings/design_systems.py:816`) does: clears `is_default` on every other row,
   then sets it on this one.

It runs once, so an admin who later makes another design system the default through Settings, or
deletes the html-it row, keeps that choice. That is the off switch. The migration says in its
docstring, and the PR body says, that it replaces whatever default the install had.

`get_default_design_system_id` (`src/core/settings_db.py:116`) says design systems "are all
user-uploaded". Its docstring is updated to name the one built-in row. Its logic does not change.

### Which sessions are html-it decks

`htmlit_deck.session_kind(session_id)` answers `"htmlit"` or `"slides"` from stored facts, read on
the deck owner's session (the `_get_deck_owner_session` hop, as `resolve_engine_mode` does at
`src/api/services/chat_service.py:152`):

1. the owner has a `session_htmlit_decks` row → `"htmlit"`;
2. else the owner has any `session_slides` row → `"slides"`;
3. else the session's active design system's manifest has `"x-tellr-deck-kind": "htmlit"` and the
   owner's `deck_mode` is not `'legacy'` → `"htmlit"`;
4. else → `"slides"`.

So a deck's kind is fixed once its first deck is built. A lookup error answers `"slides"` and is
logged, as in the prototype, so Tellr's own path is the failure mode.

### New sessions and the dropdown

- `_apply_org_default_style_source` (`src/api/routes/chat.py:326`) and MCP `create_deck`
  (`src/api/mcp_server.py:507`) already seed the org default design system. No change, except that
  a session created with `deck_mode = 'legacy'` skips an html-it default (rule 3 would ignore it,
  and a Legacy deck with an empty design system would look worse than no design system).
- The design-system list response gains `deck_kind: "htmlit" | null`, read from the manifest. The
  dropdown (`frontend/src/components/AgentConfigBar/AgentConfigBar.tsx:785`) lists the html-it entry
  first. The default mirror (`frontend/src/contexts/AgentConfigContext.tsx:276`) needs no change: it
  already reads `is_default`.
- On a session whose kind is fixed, the dropdown disables the entries that would change the kind,
  with the tooltip "Start a new deck to switch between html-it and Tellr slides." The backend rule
  above is what decides; the tooltip only explains it.
- The architect's `design_system_library` payload (`_design_system_library`,
  `src/services/graph/nodes.py:1019`, used at `:4910`) leaves out the html-it row on a slides deck
  and is empty on an html-it deck, so the architect never proposes a design-contract change that
  would switch a deck's kind. The architect's prompt does not change.

## The turn

### Routing

- `invoke_graph` (`src/services/graph/builder.py:255`) writes `htmlit_deck: bool` into the turn's
  state on every invocation, next to `describe_only` (`:296`), from `session_kind`. `GraphState`
  (`src/services/graph/state.py`) declares it. Written every turn for the same reason
  `describe_only` is: a checkpointed value from an earlier turn must never be inherited.
- `architect_router` (`src/services/graph/routers.py`): when the destination is `"foreman"` and
  `state["htmlit_deck"]` is true, it returns `"story_writer"` instead. The describe-only guard runs
  first and still ends the turn, so the arc-review sweeper never rebuilds an html-it deck.
- `build_graph` adds the `story_writer` node, adds `"story_writer"` to the architect's
  conditional-edge map, and a static edge `story_writer → END`. The router rules in the
  `routers.py` docstring hold: one conditional-edge set per node, no payload key read.

Intent mapping on an html-it deck (`_INTENT_ROUTES`, `routers.py`):

| Architect intent | Today | html-it deck |
|---|---|---|
| `discuss` | END | END (reply in chat, deck unchanged) |
| `ask_data` | data analyst, then architect | the same |
| `build` | foreman | story writer: writes a story, or revises the current one if there is one |
| `edit` | foreman | story writer: revises the current story |
| `confirm_design_contract` | END | END (cannot arise: the library is empty on an html-it deck) |

The architect's per-slide `operations` on an edit are not used. The story writer revises from the
user's words and the current story.

### What the story writer receives

A payload built in code from state, never from model text alone:

- `request`: the user's message this turn.
- `deck_spec`: the architect's committed `DeckSpec` (`src/domain/deck_spec.py:158`): title,
  audience, purpose, argument, call to action, narrative arc, each slide's purpose and content
  brief, and `resolved_data` (`:81`): the analyst's `synthesis`, the code-built `figures`
  (`ResolvedFigure`, `:75`), and `gaps`. This is how Genie and MCP data reach the story.
- `architect_message`: what the architect told the user this turn.
- `current_story`: the stored story on a revise, else absent.

### The story writer

Ported from the prototype's `story_for_turn` (`src/services/htmlit_deck.py` on the prototype):

- A message that already is a whole story (Solution Builder hands one over) is used as is, with no
  model call. Kept from the prototype.
- Otherwise one model call writes or revises `demo_story.json`. The prompt is html-it's story guide
  (`DEMO_PACKAGE.md`), its JSON Schema, and its two worked examples, all vendored, plus Tellr's short
  rules block. The rules block adds, from 0.5.3: write `deck.whole_say` for every topic with builds,
  in two to four short beats that end on the settled question; and use only names and figures from
  `deck_spec.resolved_data` and the request, never invented ones.
- The story is checked: schema errors first, then both builds (deck and runbook), then
  `build_demo_deck.whole_say_gaps(deck_html)` (html-it 0.5.3). Any failure, or any topic with builds
  and no whole-slide script, gets one retry with the problems fed back. After the retry, schema or
  build errors fail the turn and the stored deck is unchanged. Remaining whole-slide gaps do not
  fail the turn: the deck is saved, and the chat reply lists them (the presenter then reads that
  topic's build lines in order, as html-it does).
- A saved story bumps `session_htmlit_decks.version`, renames the session to the story's title, and
  mints one save point, as the prototype does.
- The node emits progress through the turn's emitter ("Writing the story", "Building the deck"), the
  way the slide pipeline reports its stages, so the chat shows the turn is alive.

### The model call

- Through `gateway_chat_model(component="generation", ...)` (`src/services/gateway_clients.py:82`),
  so the call carries the `source: tellr` request tag and counts in `system.ai_gateway.usage` like
  every other generation call (PR #396). Gateway clients are built only in `gateway_clients.py`;
  `tests/unit/test_gateway_clients.py:264` enforces it.
- Under Tellr's process limiter and retry policy: `call_model` with `DEFAULT_RETRY_POLICY` and
  `get_model_call_limiter()` (`src/services/model_calls.py:439`, `:383`, `:273`).
- **[call]** The endpoint is the session's pinned release's `builder` endpoint
  (`ResolvedDefinition.content.model.endpoint_name`, `src/services/persisted_graph_release.py:123`,
  `src/services/graph_definition_manifest.py:98`), so an admin's model choice for building applies.
  `max_tokens` is 16,000, as in the prototype, because one story is larger than one slide.
- The client identity is the app's system client, as `DatabricksModelAdapter` uses
  (`src/services/agent_runtime.py:601`).

### Why the story writer is not a Graph Release role

Graph Releases are built around exactly seven roles. `AgentKey` and `GRAPH_V1_AGENT_KEYS`
(`src/services/graph_definition_manifest.py:61` and `:70`), the bootstrap's `_EXPECTED_AGENT_KEYS`
(`src/services/graph_configuration_bootstrap.py:41`, checked against every persisted release at `:132`), the code-ship comparison ("The active
release's seven definitions are compared with the packaged manifest's seven",
`src/services/graph_configuration_shipping.py:1`), the frozen manifest that "has no generator since
#271", and 64 files that reference the keys all assume seven. An eighth role would change every
persisted release's validation. On an install where an admin has hand-edited any role, the code-ship
would not publish at all, and an admin would have to Adopt it.

So in this PR the story writer's prompt is code-owned and versioned with the vendored kit. The
prompt is html-it's own guide, schema, and examples, and html-it releases are where it changes.
**What Robert must do: nothing beyond review and merge.** No release needs publishing, and no admin
step is needed after deploy. Making the story writer a tunable Graph Release role is a follow-up if
Robert wants it.

## Storage and save points

Kept from the prototype:

- `session_htmlit_decks` (`HtmlitDeck`): one row per deck owner session, holding `story_json`,
  `kit_version`, and `version`. Created by `create_all` on fresh installs and by an idempotent
  `_migrate_*` step on existing ones (the pattern of `_migrate_session_slide_speaker_notes`,
  `src/core/database.py:1574`).
- Tellr stores the story, not the built HTML, and builds on every read. A newer vendored kit
  rebuilds every deck in its current template.
- Save points store `{"title", "slides": [], "htmlit_story": story}` as their `deck_json`.
  `restore_version` (`src/api/services/session_manager.py:3816`) writes the story back, inside its
  own transaction.
- Contributor sessions read and write the owner's row.

## Viewing, presenting, and editing

- `GET /api/sessions/{id}/slides` adds an `htmlit` block (version, title, mode, kit version,
  updated time), as the prototype does. The editor shows `HtmlitDeckFrame` in place of
  `SlideViewer` (`frontend/src/components/SlideViewer/SlideViewer.tsx`, mounted from
  `frontend/src/components/Layout/AppLayout.tsx`) when the block is present. The frame is named
  `htmlit-deck`, which html-it's host protocol needs to hand Tellr the presenter link.
- Present is html-it's own presenter (`template-present-notes.html`, 0.5.3), opened by the deck's
  Present button, or by Tellr's Present button through html-it's host protocol (`htmlit:host-cmd`
  `state`, then the `presenter` link in `htmlit:host-state`). Tellr's own presenter window
  (`/sessions/:id/present`, `frontend/src/components/Presenter/PresenterPage.tsx`) is not used for
  an html-it deck; opened directly, it shows one line saying the deck presents from its own Present
  button, with a link back.
- **Pane sizes.** html-it keeps the presenter's pane sizes in `localStorage`. The presenter is
  served sandboxed with no storage, so a resized layout lasts until the presenter window closes and
  then returns to the default. html-it already handles the blocked storage without errors
  (`template-present-notes.html`, the `PANES_KEY` block). The PR body says so.
- **Editing.** Chat edits revise the story and rebuild the whole deck. Tellr's per-slide tools are
  hidden for an html-it deck (the "Edit slide HTML" button and `HTMLEditorModal`, reorder,
  duplicate, delete, insert, the notes editor, verification), and the API refuses them with 409
  "This is an html-it deck. Change it through the chat.": `POST ""` (`src/api/routes/slides.py:190`),
  `PUT /reorder` (`:278`), `PATCH /{index}` (`:348`), `PATCH /{index}/notes` (`:418`),
  `POST /{index}/duplicate` (`:476`), `DELETE /{index}` (`:546`), `PATCH /{index}/verification`
  (`:623`). Version routes (`:742` to `:1030`) keep working.
- Tellr's talk track and notes fields (`session_slides.talk_track`, `speaker_notes`, PR #395) are not
  filled for an html-it deck. html-it's presenter and runbook carry the script.

## Exports

An html-it deck exports through html-it's own export block, which builds a `.pptx` in the browser
with one picture per settled topic, the whole-slide script as speaker notes, and live link hot spots
(html-it `CAPABILITIES.md`, "Export to PowerPoint"). The text is a picture, so it cannot be edited in
PowerPoint or Google Slides. The PR body says so.

- **PowerPoint and PDF.** The deck's own Print menu does both inside the frame (the frame allows
  downloads and modals). Tellr's Export menu, on an html-it deck, sends the frame
  `{type: "htmlit:host-cmd", cmd: "export", format: "pptx" | "pdf"}`.
- **Google Slides.** Tellr's Export menu sends `{cmd: "export", format: "pptx", to: "host"}`. The
  deck builds the `.pptx` and posts `{type: "htmlit:host-export", version: 1, name, bytes}` (an
  `ArrayBuffer`) to its parent. Tellr checks `event.source` is the deck frame's window, then posts
  the bytes to a new `POST /api/export/google-slides/from-pptx`. The route checks `CAN_VIEW`
  (`_check_deck_permission_for_session`, `src/api/routes/_authz.py:187`) and that the session is an
  html-it deck, caps the body at 50 MB, checks the bytes are a PowerPoint file (a zip whose
  `[Content_Types].xml` names `presentationml`), then calls `_upload_session_deck`
  (`src/api/routes/google_slides.py:512`), the helper the huashu route uses at `:738`. A re-export
  replaces the session's presentation, as today.
- **Dependency: html-it 0.5.4.** html-it's host protocol today acts on two commands only, `state`
  and `builds` (`template-present-deck.html`, the `htmlit:host-cmd` listener). The `export` command
  and the `htmlit:host-export` reply are a small html-it change, released as 0.5.4 on html-it's
  `main` and vendored here. Like `builds`, the deck acts on `export` only from its parent on its
  own web origin.
- The export block loads html-to-image and PptxGenJS from `cdn.jsdelivr.net`, pinned by version and
  integrity hash, and embeds DM Sans from `fonts.googleapis.com` and `fonts.gstatic.com` (see the
  CSP below).
- Tellr's per-slide export routes (`/api/export/pptx/editable/huashu/from-html`,
  `/google-slides/from-huashu`) are not called for an html-it deck. Called anyway, they return the
  existing 404 "No slides available", because the deck has no slides.

## MCP

- `create_deck` and `edit_deck` need no change: both run on the graph engine
  (`src/api/mcp_server.py:559`, `deck_mode="agent"`), so they reach the story writer.
- `get_deck_status` (ready) and `get_deck` build their reply in `_build_deck_reply`
  (`src/api/mcp_server.py:624`). For an html-it deck it sets `slide_count` to the topic count and
  calls a new `build_htmlit_preview(story, deck_url)` in `src/services/mcp_deck_preview.py`: an
  ordered list of the topics' headlines, the deck title, and the line "Preview: open the full
  html-it deck in tellr", with the link. It is a few kilobytes, well under
  `MCP_RESULT_BUDGET_BYTES` (`mcp_deck_preview.py:32`). The JSON part keeps its shape.
- Speaker notes and read-aloud scripts never appear in the reply. A new test mirrors
  `test_get_deck_reply_keeps_speaker_notes_out` (`tests/unit/test_mcp_server.py:4039`) for an
  html-it deck.

## Security

Kept from the prototype, with one tightening.

- `GET /api/sessions/{id}/htmlit/{file}` serves only `deck.html`, `deck_presenter.html`, and
  `runbook.html`, from one folder path, so the deck opens its presenter by the relative name html-it
  writes into `data-notes-url`. It checks `CAN_VIEW`, sends `Cache-Control: no-store`, and builds the
  page from the stored story.
- The route marks its response, and `SecurityHeadersMiddleware`
  (`src/api/middleware/security_headers.py`) replaces the document policy for these three responses
  only. Every other response keeps today's `DOCUMENT_CSP` (`:90`) or `API_CSP` (`:104`).
- All three get a CSP `sandbox` without `allow-same-origin` (`allow-scripts allow-popups
  allow-popups-to-escape-sandbox allow-modals allow-downloads allow-forms`). The page runs in an
  opaque origin: its script runs, but it cannot read Tellr's cookies or storage, or call Tellr's API
  as the user. The editor's frame carries the same sandbox. `Referrer-Policy: no-referrer`.
- **The tightening [call].** The prototype's deck policy was the `sandbox` directive alone, as in
  Enrich. Here all three also carry resource limits: `default-src 'none'; script-src 'unsafe-inline'
  https://cdn.jsdelivr.net; style-src 'unsafe-inline' https://fonts.googleapis.com; font-src data:
  https://fonts.gstatic.com; img-src data: blob:; connect-src https://cdn.jsdelivr.net
  https://fonts.googleapis.com https://fonts.gstatic.com; frame-src 'self'; form-action 'none';
  base-uri 'none'; object-src 'none'`. `connect-src` covers html-to-image's font fetch for the
  export. `frame-src 'self'` lets the presenter show the deck in its previews; a browser test proves
  it holds inside an opaque origin.
- **Framing.** The presenter and runbook carry `frame-ancestors 'self'` and
  `X-Frame-Options: SAMEORIGIN`. `deck.html` carries neither. The presenter frames the deck in its
  "On screen now" and "Up next" previews, and the presenter is itself sandboxed, so its origin is
  opaque. An opaque origin never matches `'self'`, and CSP cannot name it, so any `frame-ancestors`
  rule would blank the previews. The trade-off, as in Enrich: any page can frame a deck the user can
  already open. The framed deck is still an opaque origin with no access to Tellr, and it has no
  action that changes anything, so framing it gains a page nothing.
- `postMessage`: Tellr acts only on messages whose `event.source` is the deck frame's window and
  whose `type` is one it expects. The deck acts on host commands only from its parent on its own
  web origin (html-it's rule).

## The vendored kit

- html-it 0.5.3, from Morgan's installed release `/Users/morgan.williams/.claude/plugins/marketplaces/html-it`
  (`plugin.json` 0.5.3, commit `32c31cf`), then 0.5.4 for the export command. Vendored with the
  prototype's `scripts/sync_html_it_kit.sh`, which copies the same twelve files the builders read
  and rewrites `src/vendor/html_it/PROVENANCE.md` with the version, commit, and a SHA-256 per file.
  `tests/unit/test_htmlit_deck.py` checks the hashes. 0.5.3's builders read no file outside that
  list.
- Never vendor from the field copy (`fe-html-it@fe-vibe`, 0.4.1) or from a working clone on another
  branch.
- 0.5.3 is what carries Morgan's presenter work into Tellr: fixed pane sizes across builds and a
  scrolling read-aloud box, the drag bar and corner grip, and the Builds-off whole-slide script, with
  both worked examples now writing `deck.whole_say`.

## Porting the prototype

The prototype is ported onto `feat/htmlit-default-deck` from `origin/main`, not rebased (main was
342 commits ahead of its base `b11fde3`).

| Prototype piece | Here |
|---|---|
| `src/services/htmlit_deck.py`: kit loading, render, `check_story`, warnings, storage, save points, `story_in_message`, the prompt | Kept. `session_is_htmlit` becomes `session_kind` (above). `check_story` adds the whole-slide gap check. The prompt takes the story-writer payload instead of the raw message. |
| `_send_message_streaming_htmlit` in `chat_service.py` (a side path that skipped the graph) | Dropped. The work moves into the `story_writer` graph node. |
| `src/database/models/htmlit_deck.py` | Kept, plus its `_migrate_*` step. |
| `restore_version` hook in `session_manager.py` | Kept. |
| `/htmlit/{file}` route and the `htmlit` block in `sessions.py` | Kept. |
| `security_headers.py` marker and policies | Kept, plus the resource limits above. |
| `HtmlitDeckFrame.tsx`, `AppLayout.tsx` switch, `api.ts` helpers | Kept; the frame gains its name, the export bridge, and the Present bridge. |
| `scripts/sync_html_it_kit.sh`, `src/vendor/html_it/` | Kept; re-vendored at 0.5.3, then 0.5.4. |
| `tests/unit/test_htmlit_deck.py` | Kept and extended. |
| `frontend/vite.proto.config.ts`, `proto_run_050/proto_app.py` | Dropped (prototype launch only). |

## Hazards the builder must close

- **Three entry points.** Browser chat (`POST /chat/stream`, `POST /chat/async`), the job queue,
  and MCP all reach `send_message_streaming`. Because the html-it branch is in the graph's router,
  all three get it with no per-entry check. A test covers each.
- **The slides read.** `GET /slides` must never fail because of html-it: the html-it lookup there
  uses the quiet loader, as in the prototype.
- **Kind drift.** Changing the design system on a built deck must not change its kind. Rules 1 and
  2 of `session_kind` decide, not the dropdown.
- **Describe-only.** The arc-review sweeper's describe-only turns must never reach the story writer.
- **Release pin.** The story writer reads the builder endpoint from the session's own pinned
  release, never the active one.

## Testing

- **Backend unit** (`uv run --no-sync pytest tests/unit`): `session_kind`'s four rules and its
  failure mode; the seed migration (runs once, sets the default, respects a later admin choice and a
  deletion, skips a Legacy session); the router (each intent, describe-only, html-it versus slides);
  the story-writer node with a fake model (write, revise, story-in-message, retry on schema error,
  retry on whole-slide gaps, failure keeps the stored deck); the payload carries `resolved_data`;
  the Gateway call uses `component="generation"`; the 409s on every per-slide route; the three file
  routes and their headers; `from-pptx` (permission, kind, size cap, file check); the MCP reply and
  its notes-out test; save point and restore; the vendored hashes.
- **Frontend** (`npm run test:unit`, Vitest): the frame and its name; the dropdown order and
  disabled entries; the hidden per-slide controls; the export bridge's source check; the Present
  bridge.
- **Browser** (on the shared headless browser, port 9555): the deck route's CSP lets the deck load
  its export libraries and fonts, and lets the presenter show the deck in its previews from an
  opaque origin; Builds off in the presenter reads each topic's whole-slide script.
- **Story-writer eval** [call]. Tellr's eval harness accepts only the seven Graph Release roles
  (`evals/harness/config.py:110`), so the story writer gets its own small eval in
  `evals/story_writer/`: about eight cases (POV and demo sources, one with analyst figures, one
  revise, one question that must not reach it), run against the real model. Scorers: the story
  builds (`check_story`); no whole-slide gaps; no hard prose-lint findings; every figure in the story
  appears in the source or `resolved_data`; and an LLM judge (`evals/harness/judge.py`) on fidelity
  and plain words with a `judge_prompt.md`. Results go to MLflow experiment
  `tellr-story-writer-eval`. There is no promotion step, because the prompt is code-owned. Any run
  that renders in a browser goes through
  `/Users/morgan.williams/Vibe/tellr_conversation/eval_scripts/run_eval_shared_browser.py`.
- **Full local run before pushing**: the whole unit suite, the frontend unit suite, `tsc -b`, and
  `vite build`, because #395 once went red on main when its checks never ran.

## What's new (draft for the PR body)

```
## What's new

- **New decks are html-it decks.** Describe your story in the chat, and Tellr builds a whole deck with step-by-step builds.
- **A presenter view you can read aloud.** Click Present for a script per build, live previews, and panes you can resize.
- **Builds off reads the whole slide.** Turn Builds off, and the presenter reads one script for each whole slide.
- **Export to PowerPoint, PDF, or Google Slides.** Each slide exports as a picture, with its script as speaker notes.
- **Tellr slides are still there.** Pick another design system in the Design System menu to build Tellr slides.
```

## Constraints

- Follow Tellr's rules: plans in `docs/superpowers/plans/` with `Models:` tags, `uv sync --extra dev`
  per worktree and `uv run`, the PR body's `## What's new`, and `tellr-code-review` before opening.
- Push the branch to `origin` as the personal account, so checks run without approval.

## Left to the builder

- The wording of the chat replies and progress lines, inside Tellr's existing style.
- Where `build_htmlit_preview` reads topic headlines (the built deck's topic headers, or the story's
  `deck` titles with html-it's defaults).
- The exact eval cases, within the shape above.

## How we'll know it works

- A new session in the browser, with a Genie Agent attached, asks for a deck about that data. The
  deck's figures match the Genie answer. A follow-up question gets a chat reply and the deck version
  does not change. A follow-up edit bumps the version.
- Present opens html-it's presenter. Its panes resize. With Builds off, each topic reads one
  whole-slide script that does not repeat its build lines.
- PowerPoint and Google Slides exports open, one picture per topic, with the scripts as notes.
- An MCP `create_deck` then `get_deck` returns an html-it deck, the topic list preview, and no notes.
- An existing slides session, and a Legacy session, behave exactly as before.
- After an admin sets another default, new sessions get Tellr slides.
