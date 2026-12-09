# html-it decks: Robert's feedback (2026-12-09) Implementation Plan

Execution: chained

> **For agentic workers:** REQUIRED SUB-SKILL: load `.claude/skills/executing-plans-tellr/SKILL.md` with
> superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship everything Robert listed for html-it decks in one branch he reviews at once: a single-file HTML
export with the presenter inside, builds only in Present, wheel paging, a topic ribbon, a visible and editable
story, typing in place on the slide (then box move and resize if it maps), and Tellr design systems giving an
html-it deck its look.

**Architecture:** An html-it deck is one HTML file built from the vendored kit (`src/vendor/html_it/`) and shown in
a sandboxed frame with no same-origin (`frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx`). Every new
behaviour inside the deck is a new kit patch in `scripts/html_it_kit_patches/`, and every exchange with Tellr is a
`postMessage` (`{type:'htmlit:host-cmd', cmd}` in; `htmlit:*` out). A person's own edits (lines, typed text, box
layout, look) are stored in the story under `deck.*`, survive every chat turn in code, and are applied the same
way in every place the deck renders: Tellr's frame, the topic thumbnails, the presenter previews, the PowerPoint
and Google Slides exports, and the single-file download.

**Tech Stack:** FastAPI and SQLAlchemy (`src/`), React, Vite and Vitest (`frontend/`), the vendored html-it 0.5.3 kit
(Python builders plus one HTML shell), Playwright attached to the shared headless browser for in-browser checks.

**Spec:** `/Users/morgan.williams/Vibe/tellr_conversation/plans/2026-12-09-robert-htmlit-feedback.md` (Robert's eight
points; its "Proposed work" column) plus the **Requirements** section below, which records Morgan's 2026-12-09 brief
and binds where the two differ (Morgan chose direction A for point 6, and "we need to do all of what robert
listed"). Groundwork for text editing: `/Users/morgan.williams/Vibe/tellr_conversation/research/2026-12-07-robert-edit-prs-for-htmlit.md`.
The proven single-file presenter: `/Users/morgan.williams/Vibe/gmr/qbr_2026_q4/deck/v9/build.py` (`assemble`, the
`__PRESENTER_B64__` replacement), `/Users/morgan.williams/Vibe/gmr/qbr_2026_q4/deck/v9/shell.html` (the top script,
lines 10-28, and `embeddedPresenter()` / `withToken()` near line 1966), and
`/Users/morgan.williams/Vibe/gmr/qbr_2026_q4/deck/README.md` line 23 (why a `blob:` presenter paints blank previews).

## Requirements (Morgan, 2026-12-09)

1. **Save as HTML ships ONE file with the presenter inside.** Today's download is `deck.html`; its Present opens a
   sibling `deck_presenter.html` that is not there (ERR_FILE_NOT_FOUND). The exported file must open from `file://`,
   its Present must open the presenter from the same file, and both presenter previews must paint. Inside Tellr,
   Present keeps going through Tellr (`present_via_host`), unchanged.
2. **Builds only in Present** (Robert point 7): the editor's deck always shows each slide in its finished view; the
   Builds toggle leaves the deck bar; the presenter window still builds.
3. **Scroll pages the deck** (point 1a): the wheel over the deck pages one topic per gesture, with Tellr's threshold
   (2) and cooldown (350 ms).
4. **A topic ribbon** (point 1b): one finished-view thumbnail per topic beside the deck, scrollable, where a click
   jumps the deck there (a new `goto` host command). It matches `ThumbnailRibbon`'s look and placement.
5. **The story, visible and editable** (point 4): a "Story" view in the Spec tab's place on an html-it deck, readable
   sections, saved through the story save path, which rebuilds the deck. Plus one html-it tip in
   `frontend/src/tips/tips.json` following `frontend/src/tips/README.md`.
6. **Text editing in place on html-it slides, consistent with #402** (point 5): click text, type, saved durably.
   Then, as a separate later task, #406-style box move and resize if it maps onto html-it layouts; that task may be
   parked with a reason if it does not.
7. **Design systems on html-it decks** (point 6, direction A): an html-it deck takes a chosen Tellr design system's
   colours, fonts and logo, a customer's uploaded one included, by mapping design-system tokens onto the kit's CSS
   variables. html-it stays its own deck kind. What does not map is said plainly (Task 10, "What does not map").

Robert reviews all of it at once, so no task waits on him.

## Global Constraints

- Every test, eval or script run carries `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true`. A test that needs a real
  workspace must fail, never sign in. A sign-in page or tab opening by itself is a stop signal: kill the process,
  record it in the ledger, never re-run unchanged.
- Python: run `uv sync --extra dev` once in the worktree root, then `uv run pytest ...`. Never `pip install`.
- Frontend: from `frontend/`, `npx vitest run <paths>` and `npx tsc -b`. Both must be green at the end of every task
  that touches `frontend/`.
- Tests first, written by a separate agent at the task's `test=` tier, with behavioural assertions (skill §9).
- **Existing tests:** an edit to an existing test is allowed only where one of Robert's points, or one of Morgan's
  stated requirements above (the single-file Save as HTML, Requirement 1), changes the tested behaviour. Each such edit is its own commit, named in the ledger for the PR body. Never remove or loosen a check
  without a replacement that proves the new behaviour. Adding a new patch's entry to `PATCHES` and `ORDER` in
  `tests/unit/test_htmlit_kit_patches.py` is an extension each patch task makes, also its own commit. The edits this
  plan expects are listed under "Expected edits to existing tests".
- **Kit changes** go in new patch files in `scripts/html_it_kit_patches/`, never as hand-edits to
  `src/vendor/html_it/`. Each new patch: one `TARGET`, one `MARKER`, one `OLD`/`NEW` pair (the shape
  `tests/unit/test_htmlit_kit_patches.py`'s `_upstream` swaps back), idempotent, exits 1 with no change when its
  anchor is missing or doubled. Every `OLD` contains at least one `(`, because
  `test_a_missing_anchor_fails_and_changes_nothing` breaks an anchor with `OLD.replace("(", "( ", 1)`. Add it to `PATCHES=(...)` in `scripts/sync_html_it_kit.sh` after the existing four,
  in this plan's order, add a row to `scripts/html_it_kit_patches/README.md`, and add it to `PATCHES` and `ORDER`
  in the test. Re-vendor with `bash scripts/sync_html_it_kit.sh ~/.claude/plugins/marketplaces/html-it` (that
  checkout is html-it 0.5.3, `32c31cf`, checked 2026-12-09); this rewrites `src/vendor/html_it/PROVENANCE.md` with
  the patched checksums. If that checkout is no longer at `32c31cf`, park the task: never hand-edit PROVENANCE.md.
- Patch order after this plan: `host_toolbar.py present_via_host.py presenter_link.py presenter_line_edit.py
  single_file_presenter.py single_file_present_open.py host_nav.py text_edit.py box_layout.py`. Every new deck
  patch anchors on html-it's own text, never on another patch's text, so each can be removed alone.
- Every deck command a new patch hears is checked as `host_toolbar.py` checks its own: `ev.source === window.parent`,
  `ev.origin === location.origin`, a known `cmd` name, and only the typed fields it names. Every message a patch posts
  goes to `window.parent` with target `location.origin`, only after the host's `{cmd:'state'}`, only when framed on
  `http(s)`, never from a `?embed=1` preview.
- Storage of a person's edits: under the story's `deck` object, keys `lines` (exists), `text` (Task 7), `layout`
  (Task 9), `look` (Task 10). Listed in `htmlit_deck.PERSON_EDIT_KEYS` (Task 5). A model turn never writes, drops or
  changes them; the Story view never shows or writes them.
- New routes for html-it edits live in `src/api/routes/slides.py` beside `PATCH /htmlit/lines` and mirror
  `save_htmlit_line`: CAN_EDIT, the editing lock (423), the session lock (409 while busy), a stale
  `expected_version` (409), not an html-it deck (409), a refused value (400), no save point. No new path may end in
  `/notes`, `/duplicate` or `/verification` (they would match the `/{index}/...` routes).
- No agent opens browser tabs, windows or viewers, deploys, pushes or signs in. In-browser checks attach only to the
  shared headless browser (`/Users/morgan.williams/Vibe/bin/vibe-browser.sh status`, then `start` if needed; port
  9555) with `SHARED_BROWSER_CDP=http://127.0.0.1:9555`, one browser context per test, closed after it, following
  `tests/unit/test_htmlit_browser.py`'s fixtures. Never set `CI` locally: with `CI` set and no `SHARED_BROWSER_CDP`,
  those fixtures launch their own Chromium. These attach-only tests are part of a task's own test cycle (they run in
  CI too) and do not put a task outside the chain. Every browser step runs its file with the full command
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest <file> -q -rs`
  and passes only when pytest reports **0 skipped** for that file: a skip means the browser was not reached, which is
  a failed step, not a green one.
- `HtmlitDeckFrame` never calls `useToast` (it throws outside a `ToastProvider`, and every frame test renders the frame
  bare). A frame that must tell the person something gets it from a prop AppLayout wires to `showToast` (Task 8).
- After a save that can change the `htmlit` block's other fields (a Story edit can change the title and topics; a Look
  change sets `look`), AppLayout re-reads the whole block with `refreshHtmlitBlock()` (Task 6), never only the
  version.
- The chain's final agent runs with `{{PUBLISH}}=no`: no push and no PR from any agent. Morgan pushes (Task 12).
- Copy rules for any user-facing text (labels, tips, toasts): plain words, no internal terms, no PR numbers, no em
  dashes.

## Review Focus

1. **A person's own words in the downloaded file.** The lines block (`tellr-lines`) is applied only inside
   `host_toolbar.py`'s host block, which returns early unless the deck is framed on `http(s)` (read in
   `DEMO_DECK.html`, the host IIFE near line 2468). So a `file://` deck shows html-it's lines, not the person's.
   Expected: the single file reads aloud and shows the person's lines and typed text. Tests: Task 1 (lines baked into
   the single file on the server) and Task 8 (typed text applied at boot on `file://`).
2. **A chat turn rewrites a topic under a typed edit.** A text override is keyed by a structural path. Expected: when
   the element at that path no longer holds the text the override was made against, the override is skipped, never
   applied to a different element. Test: Task 8 (browser, `old` mismatch is skipped); Task 5 and Task 7 (a turn keeps
   `deck.text`).
3. **Trackpad bursts and mouse notches.** Expected: a burst of wheel events inside 350 ms pages exactly one topic, a
   single notch of `deltaY` 3 pages one topic, and the wheel never pages while a slide's text is being typed in.
   Tests: Task 3 (pager and frame), Task 8 (no wheel message while typing).
4. **A design-system value that is not a plain colour or font name.** Brand values are free text
   (`src/database/models/design_system.py` stores them uncapped). Expected: a value with `;`, `}`, `<`, `url(` or
   `expression(` is dropped, never written into the style block, and fonts over the budget are left out, so the deck
   neither breaks out of its `<style>` nor balloons. Test: Task 10.
5. **A story the kit no longer builds.** Expected: the slides read still returns the `htmlit` block (with an empty
   topic list, so the ribbon hides), and the deck, its thumbnails and the single-file route serve the existing
   `_FALLBACK_PAGE` rather than failing. Tests: Task 4 (block and thumbnail route), Task 1 (single-file route).

## Order and parallelism

The chain runs one task at a time, in plan order: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, then 12 (outside the chain).

**Shared-browser exemption, for the pre-pass:** Tasks 1, 2, 3, 4, 8 and 9 use only the shared headless browser
(attach-only, port 9555) in their own tests. They are in the chain. Only Task 12 is outside it.

Dependencies (a task uses what the named task produces):

- Task 1: none.
- Task 2: none.
- Task 3: none.
- Task 4: Task 3 (the `goto` host command and the `host_nav.py` patch).
- Task 5: none.
- Task 6: Task 5 (the story routes). It produces `refreshHtmlitBlock` in AppLayout.
- Task 7: Task 5 (`PERSON_EDIT_KEYS`, `keep_person_edits`).
- Task 8: Task 1 (its boot-apply test opens the single file), Task 3 (the wheel forwarder and the `HostCommand`
  type), Task 4 (its boot-apply test opens a topic preview), Task 7 (the `tellr-text` block and
  `PATCH /api/slides/htmlit/text`).
- Task 9: Task 1 and Task 4 (its boot-apply test opens the single file and a topic preview), Task 8 (the element
  ids, the edit-enable handshake, the status chip and `onNotice`).
- Task 10: Task 1 (`single_file_html`), Task 4 (`topic_preview`), Task 5 (`PERSON_EDIT_KEYS`).
- Task 11: Task 6 (`refreshHtmlitBlock`), Task 8 (the deck bar's status chip and the `onNotice` prop), Task 10
  (`PATCH /api/slides/htmlit/look`, `look` in the `htmlit` block).
- Task 12: every other task. **Outside the chain** (needs a push, a devloop deploy, a browser and the open PR).

Shared files, so the serial order matters even where there is no dependency:
`frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx` (Tasks 2, 3, 4, 8, 9, 11),
`frontend/src/components/Layout/AppLayout.tsx` (Tasks 1, 6, 8, 11), `frontend/src/services/api.ts` (Tasks 1, 4, 6, 8, 9,
11), `src/services/htmlit_deck.py` (Tasks 1, 4, 5, 7, 9, 10), `src/api/routes/sessions.py` (Tasks 1, 4, 10),
`src/api/routes/slides.py` (Tasks 5, 7, 9, 10), `examples/demo-package/DEMO_DECK.html` through patches (Tasks 1, 3,
8, 9), `scripts/sync_html_it_kit.sh`, `scripts/html_it_kit_patches/README.md` and
`tests/unit/test_htmlit_kit_patches.py` and `src/vendor/html_it/PROVENANCE.md` (Tasks 1, 3, 8, 9),
`docs/technical/slide-viewer.md` (Tasks 3, 4), `tests/unit/test_htmlit_routes.py` (Tasks 1, 4, 10).

In a single-session run, the only pairs that share no file are Task 2 with Task 1 and Task 2 with Task 5, so Task 2
may run in its own worktree beside either one. Every other task runs serially, in plan order.

## Expected edits to existing tests

Each is its own commit and goes in the PR body's list.

| Task | File | Why |
|---|---|---|
| 1 | `frontend/src/components/Layout/AppLayout.htmlitExport.test.tsx` ("HTML downloads the deck's own file, named for the deck") | the download is now `deck_single_file.html`; the name rule stays |
| 1 | `tests/unit/test_htmlit_deck.py::test_constants_have_their_exact_values` (asserts `FILES` is exactly three names, line 112) | `FILES` gains `deck_single_file.html`; the exact-tuple check stays, with four names |
| 1 | `tests/unit/test_htmlit_routes.py::test_each_file_is_its_own_build_of_the_stored_story` (asserts 3 distinct bodies, line 322) | it counts 4 distinct bodies and also checks the served single file equals `render(POV, SINGLE_FILE_NAME)` |
| 1, 3, 8, 9 | `tests/unit/test_htmlit_kit_patches.py` (`PATCHES`, `ORDER`, and `test_the_two_deck_patches_touch_separate_passages` widened to every deck patch) | extension for each new patch |
| 2 | `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.toolbar.test.tsx` (button order, "Builds turns builds off, then on", "starts with nothing pressed and Builds on", the reported-state test) | the Builds button leaves the bar; replaced by the present-follows-builds tests |
| 2 | every frontend test that pins the frame's src to `?v=N`: `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.test.tsx` (about lines 55, 61, 65, 99), `HtmlitDeckFrame.lines.test.tsx` (`/\?v=3$/`, about lines 120, 138), `frontend/src/components/Layout/AppLayout.htmlit.test.tsx` (about lines 350, 357, 437, 444, 448, 485), `AppLayout.htmlitRevert.test.tsx` (about 231, 236, 252), `AppLayout.htmlitReopen.test.tsx` (about 368, 414); one commit per file | the frame's src gains `&builds=off`; each assertion keeps pinning the exact version and adds `&builds=off`, never a looser match |
| 2 | the source-sync tests `tests/unit/test_htmlit_browser.py::test_the_host_frame_matches_tellr_s_frame` and `tests/unit/test_htmlit_host_toolbar_browser.py::test_the_host_page_does_what_tellr_does`, only if they pin the frame's src | as above |
| 4, 10 | `tests/unit/test_htmlit_routes.py::test_the_htmlit_block_has_exactly_its_five_fields_from_the_stored_story` | the block gains `topics` (Task 4) and `look` (Task 10); the exact-fields check stays, with the new fields named |
| 6 | `frontend/src/components/Layout/AppLayout.htmlitSpec.test.tsx` ("an html-it deck: no Spec view") | the html-it deck gains a Story toggle; "no Spec toggle" stays asserted |

A supervisor that finds another existing test failing because of a Robert point or a Requirement records it in the
ledger with the point or requirement number before editing it, as its own commit, never loosened without a
replacement; any other failing existing test is a defect to fix in the product code.

## Addendum: plan critic round 2 (binding, 2026-12-09)

The plan critic passed round 2 with five improvements. They bind every task they name, and override any passage above
that disagrees. The review is `2026-12-09-htmlit-robert-feedback.plan-review.md` beside this plan.

1. **Task 2's expected edits add three toolbar tests** in `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.toolbar.test.tsx`
   that call `button('Builds on')`: "ignores a host-state from another window", "ignores fields that are not booleans"
   and "starts over on a new version". List them for the PR body and give them to the reviewer as sabotage targets.
2. **Task 1: `render` sends the single-file name to `single_file_html` outside `_build_all`.** `render`
   (`src/.../htmlit_deck.py`, about line 210) accepts only `deck.html` and `runbook.html` today. Building the single
   file inside `_build_all` would recurse, because `single_file_html` calls `render` again before the cache entry
   exists. Add a test that requesting the single file twice builds once and never recurses.
3. **The "0 skipped" rule allows one named skip.** The test in `tests/.../test_htmlit_browser.py` that skips when its
   font and library hosts cannot be reached (about lines 279-280) may skip for that reason only. Any other skip fails
   the step. Run with `-rs` and quote the skip reason in the ledger.
4. **Task 5 checks before it merges.** Run `check_story` on the person's edit first, and return its list of problems.
   Merge person edits into the story only after the check passes.
5. **`refreshHtmlitBlock` keeps the block when a read fails.** On a failed `api.getSlides`, it keeps the current block
   and calls `onNotice` with an error. It never sets the block to null. Add a test: a good save, then a failed
   refresh, still shows the html-it deck.

Nits to honour: keep the three strings in `HtmlitDeckFrame.tsx` that `test_htmlit_browser.py` pins (critic's lines
297-299) verbatim; every frontend command carries `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true`; split Task 10's
`primary-dark` case from its fallback assertion.

## Outside the plan

- **Google Slides `redirect_uri_mismatch` on a new devloop instance.** Not code: the Google OAuth client needs the new
  app URL added as an authorised redirect URI.
- **Robert's Logfood config question.** Not code; Morgan answers it.
- **The PR description's `## What's new`** is written in Task 12 by Morgan's session, not by an agent.
- **Confirm with Robert** that the two Present buttons he named (spec row 2) were what he meant; the export branch
  already gives one Present. Not code, and no task waits on it.
- **The reply to Robert in the thread** (spec "Proposed order" item 3): a prepared message file for Morgan's approval,
  written by Morgan's session, never sent by an agent.
- **Not adopted from the plan review:** passing `story_for_editing(current)` to the story writer's prompt (nit N3).
  The prompt's own rule about `deck.lines` relies on the model seeing them, and code restores every person edit
  anyway.

---

### Task 1: Save as HTML is one file with the presenter inside

**Files:**
- Create: `scripts/html_it_kit_patches/single_file_presenter.py`, `scripts/html_it_kit_patches/single_file_present_open.py`
- Modify: `scripts/sync_html_it_kit.sh` (`PATCHES=(...)`), `scripts/html_it_kit_patches/README.md`, `src/vendor/html_it/**` (only by re-running the sync), `src/services/htmlit_deck.py`, `src/api/routes/sessions.py` (`get_htmlit_file`), `frontend/src/services/api.ts` (`htmlitFileUrl`), `frontend/src/components/Layout/AppLayout.tsx` (`handleExportHtmlitHtml`, about line 949)
- Test: `tests/unit/test_htmlit_single_file.py` (new), `tests/unit/test_htmlit_single_file_browser.py` (new), `tests/unit/test_htmlit_kit_patches.py` (extension), `frontend/src/components/Layout/AppLayout.htmlitExport.test.tsx` (one edit), `tests/unit/test_htmlit_deck.py::test_constants_have_their_exact_values` (one edit), `tests/unit/test_htmlit_routes.py::test_each_file_is_its_own_build_of_the_stored_story` (one edit)

Models: test=opus impl=sonnet

**Interfaces:**
- Consumes: `htmlit_deck.render(story, which)`, `htmlit_deck.lines(story)`, `htmlit_deck.PRESENTER_NAME`, `_SECTION`, `_ATTR`, `_STEP_TAG`, `_STEP_CLASS`, `_NOTES_ASIDE` (all in `src/services/htmlit_deck.py`).
- Produces:
  - `htmlit_deck.SINGLE_FILE_NAME = "deck_single_file.html"`, added to `FILES`.
  - `htmlit_deck.PRESENTER_B64_PLACEHOLDER = "__TELLR_PRESENTER_B64__"`.
  - `htmlit_deck.bake_lines(deck_html: str, found: Dict[str, str]) -> str`.
  - `htmlit_deck.single_file_html(story: dict) -> str`; `render(story, SINGLE_FILE_NAME)` returns it, cached with the
    other files by story. The cached file carries no brand; Task 10 applies the brand after the cache, at serve time.
  - Frontend: `htmlitFileUrl(sessionId, 'deck_single_file.html')`.

**Design.**
- `single_file_presenter.py` (TARGET `examples/demo-package/DEMO_DECK.html`, anchor
  `document.documentElement.classList.add('js');\n` in the head script, which survives the build: checked, one
  occurrence in a built deck). It inserts, before the anchor, `var TELLR_PRESENTER_B64 = '__TELLR_PRESENTER_B64__';`
  and the swap from GMR's `shell.html` lines 19-28: when `location.hash` starts `#presenter&htmlit=`, the query has
  no `embed=1`, and the value matches `^[A-Za-z0-9+/=]+$`, decode it, parse it with `DOMParser`, replace the
  document root, and re-create each inline script so it runs. Copy GMR's comment about why not `document.open()`
  and why not `blob:`. The placeholder has underscores, so a deck Tellr serves never swaps.
- `single_file_present_open.py` (same TARGET, anchor the Present handler's
  `      presenterWin = window.open(linkUrl,'htmlit-presenter','width='+pw+',height='+ph);\n`). It makes Present open
  `location.href.split('#')[0] + '#presenter&htmlit=' + encodeURIComponent(LINK_TOKEN)` when
  `!deck.getAttribute('data-notes-url') && /^[A-Za-z0-9+\/=]+$/.test(TELLR_PRESENTER_B64)` (GMR's
  `embeddedPresenter()`), and `linkUrl` otherwise. The host block's `presenterLink()` is not touched, so Tellr's own
  Present, `present_via_host`, and every existing presenter test are unchanged.
- `single_file_html(story)`: start from `render(story, "deck.html")`; `bake_lines` with `lines(story)`; remove the one
  `data-notes-url="deck_presenter.html"` attribute; replace the one `'__TELLR_PRESENTER_B64__'` with the base64 of
  `render(story, PRESENTER_NAME)` (UTF-8 bytes). Raise `ValueError` when either is not found exactly once.
- `bake_lines` writes each saved line into the built HTML as the kit's `applyLine` would at boot: `<sid>/<n>` sets
  `data-say` on the first `.step[data-b="n"][data-say]` of that section, else the first `.step[data-b="n"]`;
  `/settled` and `/whole` set `data-settled-say` and `data-whole-say` on the section; `/notes` replaces the `<p>`
  children of `aside.notes` with one `<p>` per blank-line-separated paragraph. Every value is HTML-escaped (attribute
  quoting for attributes); no markup survives. An id the deck lacks is skipped. The `tellr-lines` block stays in the
  file (harmless: no host applies it on `file://`).
- Route: `get_htmlit_file` already serves any name in `FILES`; the single file gets marker `"page"` and
  `Cache-Control: no-store`, and a `ValueError` gets `_FALLBACK_PAGE`, as for the other files.
- Frontend: `handleExportHtmlitHtml` fetches `htmlitFileUrl(sessionId, 'deck_single_file.html')`; the download name
  rule is unchanged. Inside Tellr nothing else changes.

- [ ] **Step 1: Write the failing tests** (test author, Opus)
  - `tests/unit/test_htmlit_single_file.py`, on `tests/unit/fixtures/htmlit_stories/demo_example.json` and
    `pov_example.json`:
    - The Tellr deck (`render(story, "deck.html")`) holds the placeholder exactly once and keeps
      `data-notes-url="deck_presenter.html"`, so Tellr's Present path is unchanged.
    - `single_file_html`: no `data-notes-url`, no placeholder; the one base64 run assigned to `TELLR_PRESENTER_B64`
      decodes to exactly `render(story, PRESENTER_NAME)`; the result still has every topic's `data-slide-id`.
    - `bake_lines`: a story with `deck.lines` for `<tid>/0`, `<tid>/settled`, `<tid>/whole` and `<tid>/notes` (pick
      ids from `line_ids(render(...))`) gives those exact attribute values and notes paragraphs in the single file;
      a line holding `<b>x</b> & "q"` comes out escaped, and parsing the result with `html.parser` finds no `<b>`
      inside the notes; an id the deck lacks changes nothing; an empty map returns the input unchanged.
    - `single_file_html` raises `ValueError` when the placeholder or the attribute is missing or doubled (feed a
      doctored deck through a monkeypatched `render`).
    - The route `GET /api/sessions/{id}/htmlit/deck_single_file.html` (reuse `tests/unit/test_htmlit_routes.py`'s
      `app_client` fixture and its permission mocks): 200, the page policy headers, `no-store`; CAN_VIEW required;
      no story 404; a story the kit rejects gets `_FALLBACK_PAGE`.
  - `tests/unit/test_htmlit_kit_patches.py`: add both patches to `PATCHES` and `ORDER`; the existing parametrized
    tests then cover idempotence, missing and doubled anchors; extend
    `test_the_two_deck_patches_touch_separate_passages` so every deck patch's `NEW` is disjoint from the others;
    extend `test_every_inline_script_of_the_patched_build_parses` to the single file.
  - `tests/unit/test_htmlit_single_file_browser.py` (skip rules and fixtures as `test_htmlit_browser.py`): write the
    single file ALONE into a fresh `tmp_path`; open it at its `file://` URL; it shows a topic. Click the deck's own
    `#btnPresent`: the popup's URL is the same file path with `#presenter&htmlit=`; the popup's top document has
    `#nowFrame` and `#nextFrame` and no `section.slide`; both frames load the same file path with a query containing
    `embed=1` (the now-preview adds `live=1`), and in each a visible `section.slide` has a bounding box wider than
    100 px (they paint). No request in the context is for `deck_presenter.html` or fails with `ERR_FILE_NOT_FOUND`.
    The presenter's Next (`#next-btn`, `template-present-notes.html` line 177) moves the deck window's state
    (`window.HTMLIT_DECK.getState()`). A saved line from `deck.lines` shows as the presenter's Read aloud text.
  - Frontend: edit "HTML downloads the deck's own file, named for the deck" to expect the fetch of
    `.../htmlit/deck_single_file.html`, keeping its name assertion.
  - Edit `test_constants_have_their_exact_values` to the four-name `FILES` tuple, and
    `test_each_file_is_its_own_build_of_the_stored_story` to 4 distinct bodies plus the served single file equal to
    `render(POV, SINGLE_FILE_NAME)`. Each edit is its own commit.
- [ ] **Step 2: Run them and confirm red for the intended reason**
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit/test_htmlit_single_file.py tests/unit/test_htmlit_kit_patches.py -q`;
  with the shared browser up (`/Users/morgan.williams/Vibe/bin/vibe-browser.sh status`, `start` if needed),
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_single_file_browser.py -q -rs`
  (red with 0 skipped);
  `cd frontend && DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true npx vitest run src/components/Layout/AppLayout.htmlitExport.test.tsx`.
- [ ] **Step 3: Implement** the two patches, the sync and README rows, `bake_lines`, `single_file_html`, the `FILES`
  entry, and the frontend fetch. Re-vendor with the sync script.
- [ ] **Step 4: Run the task's tests and the html-it suites green**
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit -k htmlit -q`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_single_file_browser.py tests/unit/test_htmlit_browser.py tests/unit/test_htmlit_host_toolbar_browser.py tests/unit/test_htmlit_lines_browser.py -q -rs`
  (green, 0 skipped); `cd frontend && npx vitest run src/components/HtmlitDeck src/components/Layout && npx tsc -b`.
- [ ] **Step 5: Commit**: each existing-test edit as its own commit, then the kit patches with the re-vendor, then the
  service, route and frontend.

---

### Task 2: Builds only in Present

**Files:**
- Modify: `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx`
- Test: `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.toolbar.test.tsx` (edits), every src-pinning test in "Expected edits to existing tests" (edits, one commit per file), `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.builds.test.tsx` (new), `tests/unit/test_htmlit_builds_present_browser.py` (new)

Models: test=opus impl=haiku

**Interfaces:**
- Consumes: the deck's `htmlit:host-state` (`builds: boolean`, `present: boolean`; `present` follows the deck's
  `#btnPresent` `aria-pressed`, which the kit's `followPresenter()` keeps true while a linked presenter window is
  open, and the host block's `MutationObserver` reports), and the existing `{cmd:'builds', value}` command.
- Produces: the frame's src is `${htmlitFileUrl(sessionId,'deck.html')}?v=${frameVersion}&builds=off`. Later tasks
  keep that query.

**Design.** The deck bar loses the Builds button and the `Layers` import. `START.builds` becomes `false`. On every
`htmlit:host-state` from the frame's own window: `const present = data.present === true`; when
`typeof data.builds === 'boolean' && data.builds !== present`, send `{cmd:'builds', value: present}`. So the
editor's deck opens finished (the kit reads `?builds=off`), builds turn on while a presenter is linked (the
presenter drives this framed deck through `htmlit:cmd`, and its previews load `deck.html?embed=1`, which builds),
and turn off again when the presenter closes. A frame reload while presenting heals itself on the next report.
Update the component's doc comment (bar order is now Theme, Notes, Fit). Known consequence, to state in the PR: with
builds off, the Read aloud drawer edits each topic's whole-slide line (`<id>/whole`) and notes; per-build lines stay
editable from the presenter's own editor.

- [ ] **Step 1: Write the failing tests**
  - Toolbar test edits: the bar's buttons are exactly Theme, Notes, Fit, then the Talk track link; no Builds button
    in any state.
  - New `HtmlitDeckFrame.builds.test.tsx`: the iframe src ends `?v=<version>&builds=off` and keeps it after a
    version bump; a host-state `{present:true, builds:false}` from the frame posts exactly
    `{type:'htmlit:host-cmd', cmd:'builds', value:true}` to `'*'`; `{present:false, builds:true}` posts `value:false`;
    `{present:false, builds:false}` and `{present:true, builds:true}` post no builds command; a host-state from any
    other window posts nothing; a report with no `builds` field posts nothing.
  - `tests/unit/test_htmlit_builds_present_browser.py` (attach-only, fixtures as `test_htmlit_host_toolbar_browser.py`,
    host page framing `deck.html?v=1&builds=off` and mirroring the new rule): the framed deck opens on the settled
    view of topic 1; the host's Present opens the presenter; once the host-state reports `present:true` the deck
    reports `builds:true`; the kit's `setBuilds(true)` leaves the current topic settled, so the presenter's Next
    opens the next topic at its first build (`HTMLIT_DECK.getState()` shows build 0, not `'settled'`), and a
    second Next steps a build within that topic when it has more than one; closing the presenter returns the deck
    to `builds:false`. Keep the source-sync tests in step with
    the frame's new src (edit them only if they pin it).
  - The src-pinning edits: each assertion that pinned `?v=N` now pins `?v=N&builds=off` exactly.
- [ ] **Step 2: Confirm red**:
  `cd frontend && DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true npx vitest run src/components/HtmlitDeck src/components/Layout`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_builds_present_browser.py -q -rs`
  (red, 0 skipped).
- [ ] **Step 3: Implement** in `HtmlitDeckFrame.tsx`.
- [ ] **Step 4: Green**: `cd frontend && npx vitest run src/components/HtmlitDeck src/components/Layout && npx tsc -b`, and
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_builds_present_browser.py tests/unit/test_htmlit_browser.py tests/unit/test_htmlit_host_toolbar_browser.py -q -rs`
  (green, 0 skipped).
- [ ] **Step 5: Commit**: the existing-test edits first, then the change.

---

### Task 3: The wheel pages the deck

**Files:**
- Create: `frontend/src/services/wheelPaging.ts`, `scripts/html_it_kit_patches/host_nav.py`
- Modify: `frontend/src/components/SlideViewer/SlideStage.tsx` (import the constants; lines 161-162 today), `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx`, `docs/technical/slide-viewer.md` ("Scroll Semantics": where the constants live, and one rule for html-it decks), sync script, patches README, vendored kit via the sync
- Test: `frontend/src/services/wheelPaging.test.ts` (new), `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.wheel.test.tsx` (new), `tests/unit/test_htmlit_host_nav_browser.py` (new), `tests/unit/test_htmlit_kit_patches.py` (extension)

Models: test=opus impl=sonnet

**Interfaces:**
- Produces:
  - `wheelPaging.ts`: `export const WHEEL_THRESHOLD = 2;` `export const WHEEL_COOLDOWN_MS = 350;`
    `export function createWheelPager(onPage: (direction: 1 | -1) => void, now: () => number = Date.now): (deltaY: number) => void`
    (ignores `|deltaY| < WHEEL_THRESHOLD` and any call within `WHEEL_COOLDOWN_MS` of the last page; non-finite input
    ignored). `SlideStage.tsx` imports the two constants and deletes its own; its `pageByWheel` is otherwise
    unchanged.
  - Kit (`host_nav.py`, TARGET the deck, anchor `  function goBuild(index){\n`, inserting a self-contained block
    before it in the engine's scope): host commands `{cmd:'page', value: 1 | -1}` → `moveTopic(value)` and
    `{cmd:'goto', id: <topic id>}` → `goTopic(index of the section whose data-slide-id is id)`, unknown id ignored.
    It tracks its own `asked` from `{cmd:'state'}`. A `wheel` listener on `window` (capture, passive) posts
    `{type:'htmlit:wheel', version:1, deltaY}` to the parent, under the Global Constraints' posting rules, unless the
    event's target is inside `.notes, .detail-panel, .edit-panel, textarea, input, select, [contenteditable]` or the
    focused element is contenteditable.
  - Frame: on `htmlit:wheel` from its own window with a finite numeric `deltaY`, one `createWheelPager` instance (per
    frame mount) sends `{cmd:'page', value}`.
  - Frame: `send` (today `{ cmd: string; value?: boolean }`, `HtmlitDeckFrame.tsx` line 156) takes one widened type
    that Tasks 4, 8, 9 and 11 reuse:
    `type HostCommand = { cmd: string; value?: boolean | 1 | -1; id?: string; text?: string; styles?: Record<string, string> | null }`.

- [ ] **Step 1: Write the failing tests**
  - `wheelPaging.test.ts` (fake clock): `deltaY` 1.9 → nothing; 3 → one page down; -3 → one page up; ten calls of 40
    inside 300 ms → one page; a call at 351 ms after the last page → a second page; `NaN` and `Infinity` → nothing.
  - `HtmlitDeckFrame.wheel.test.tsx`: an `htmlit:wheel` `{deltaY: 4}` from the frame's window posts
    `{type:'htmlit:host-cmd', cmd:'page', value:1}`; `-4` posts `value:-1`; a burst of five within 100 ms posts once;
    from another window, or with a string `deltaY`, posts nothing.
  - Browser (`test_htmlit_host_nav_browser.py`, attach-only, host page as in `test_htmlit_host_toolbar_browser.py`):
    after `state`, `page 1` moves the framed deck from topic 0 to topic 1 and `page -1` back; `goto` with the third
    topic's id shows that topic; `goto` with an unknown id changes nothing; a mouse wheel over the frame
    (`page.mouse.wheel`) makes the host receive `htmlit:wheel` with the sign of the gesture; before `state`, a wheel
    posts nothing; a `?embed=1` copy of the deck never posts.
  - Kit patch harness entries.
  - The existing `SlideStage` tests stay green unchanged (no edit allowed: the constants only move).
- [ ] **Step 2: Confirm red**:
  `cd frontend && DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true npx vitest run src/services/wheelPaging.test.ts src/components/HtmlitDeck/HtmlitDeckFrame.wheel.test.tsx`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit/test_htmlit_kit_patches.py -q`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_host_nav_browser.py -q -rs`
  (red, 0 skipped).
- [ ] **Step 3: Implement**, re-vendor, update the README row and `slide-viewer.md`: html-it decks follow the same
  rule (one topic per gesture, Tellr's constants), the wheel crosses the sandbox as `htmlit:wheel`.
- [ ] **Step 4: Green**: `cd frontend && npx vitest run src/services/wheelPaging.test.ts src/components/HtmlitDeck src/components/SlideViewer && npx tsc -b`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit -k htmlit -q`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_host_nav_browser.py tests/unit/test_htmlit_host_toolbar_browser.py -q -rs`
  (green, 0 skipped).
- [ ] **Step 5: Commit**: kit patch and re-vendor (with the harness extension as its own commit), then the frontend.

---

### Task 4: A topic ribbon beside the deck

**Files:**
- Create: `frontend/src/components/HtmlitDeck/HtmlitTopicRibbon.tsx`
- Modify: `src/services/htmlit_deck.py`, `src/api/routes/sessions.py` (`_htmlit_block`, a new topic route), `frontend/src/services/api.ts` (`HtmlitDeckInfo.topics`, `htmlitTopicUrl`), `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx`, `docs/technical/slide-viewer.md`
- Test: `tests/unit/test_htmlit_topic_previews.py` (new), `tests/unit/test_htmlit_topic_previews_browser.py` (new), `tests/unit/test_htmlit_routes.py` (one edit), `frontend/src/components/HtmlitDeck/HtmlitTopicRibbon.test.tsx` (new), `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.ribbon.test.tsx` (new)

Models: test=opus impl=sonnet

**Interfaces:**
- Consumes: Task 3's `{cmd:'goto', id}`; `htmlit_deck.topics(story)`, `_topic_document(deck_html, tid)` (opens one
  topic settled at 1280x720, chrome hidden, the export's own capture view); the frame's `where.slideId` from
  `htmlit:host-where`.
- Produces:
  - `htmlit_deck.topic_preview(story: dict, topic_id: str) -> str` (`ValueError` for a topic the deck lacks).
  - `GET /api/sessions/{session_id}/htmlit/topics/{topic_id}.html`: CAN_VIEW, marker `"page"`, `no-store`, 404 for
    no story or an unknown topic or an id that fails `_TOPIC_ID`, `_FALLBACK_PAGE` when the kit rejects the story.
  - `_htmlit_block` gains `"topics": [{"id": str, "label": str}, ...]` in deck order. Any `ValueError` from the build
    gives `[]`; the block itself never fails because of it.
  - Frontend: `HtmlitDeckInfo.topics?: { id: string; label: string }[]`;
    `htmlitTopicUrl(sessionId: string, topicId: string): string`;
    `HtmlitTopicRibbon` props `{ sessionId: string; version: number; topics: {id,label}[]; currentId: string | null; onSelect: (id: string) => void }`.

**Design.** `HtmlitDeckFrame`'s root becomes a row: the ribbon on the left at full height, then a column with the
deck bar, the frame and the lines drawer, as `SlideViewer` places `ThumbnailRibbon` (`SlideViewer.tsx` about line
863). The ribbon copies `ThumbnailRibbon`'s look: `w-40 shrink-0 overflow-y-auto border-r bg-card p-2 gap-2`, the
same thumb button classes and current-state ring, a 16:9 box holding a 1280x720 iframe scaled by `134 / 1280`,
`sandbox="allow-scripts"`, `scrolling="no"`, `tabIndex={-1}`, `pointer-events:none`, `loading="lazy"`, src
`htmlitTopicUrl(...)?v=<frame version>`, the label row "Slide N" with the topic's headline as the button's `title`.
No `onWheel` (scroll semantics rule 2), no drag reorder and no insert gaps (topic order comes from the story; say so
in the component comment). The current thumb scrolls into view with `scrollIntoView({ block: 'nearest' })` when
`currentId` changes. A click calls `onSelect(id)`, which sends `{cmd:'goto', id}`. With no topics, no ribbon.

- [ ] **Step 1: Write the failing tests**
  - Backend: the block's `topics` equals `[(t.id, t.label) for t in topics(story)]` in order; a story the real kit
    rejects (reuse the fixture behind `test_a_stored_story_the_real_kit_rejects_gets_the_fallback_page`) still gets
    a block, with `topics == []`; the topic route returns a document that holds `#<tid>/settled` in its hash script
    and the `htmlit-capture` class, with the page policy headers; an unknown topic and an id with a slash or a quote
    get 404 before any story read where the id is malformed; CAN_VIEW is checked on the requested session; a
    contributor session serves the owner's topics. Edit the exact-fields test to name `topics`.
  - `HtmlitTopicRibbon.test.tsx`: one thumb per topic in order, labelled "Slide 1".."Slide N", each with its title;
    the current one has `aria-current="true"` and the ring class; a click calls `onSelect` with that id; a wheel
    event on the ribbon calls nothing; each iframe's sandbox is exactly `allow-scripts`, its `tabIndex` is -1, its src
    holds the topic id URL-encoded and `v=<version>`; changing `currentId` calls `scrollIntoView` on the new current
    thumb (stub it on `HTMLElement.prototype`); an empty list renders nothing.
  - `HtmlitDeckFrame.ribbon.test.tsx`: with `info.topics`, a click on the second thumb posts
    `{type:'htmlit:host-cmd', cmd:'goto', id:<second id>}`; an `htmlit:host-where` with `slideId` marks that thumb
    current; without `info.topics` no ribbon renders.
  - `test_htmlit_topic_previews_browser.py` (attach-only; serve the real topic route through the real
    `SecurityHeadersMiddleware`, as `test_htmlit_browser.py` serves `deck.html`): a host page frames
    `topics/<id>.html?v=1` for two topics exactly as the ribbon does (1280x720 iframe, `sandbox="allow-scripts"`,
    scaled by `134 / 1280`); the context records zero CSP violations (reuse that file's violation listener); in each
    frame a visible `section.slide` with that topic's `data-slide-id` has a bounding box wider than 100 px, and no
    toolbar, rail or dots are visible. If `frame-ancestors 'self'` blocks the frame, the fix is in the route (serve
    the topic with the marker that works and say why in a comment), not in the test.
- [ ] **Step 2: Confirm red**:
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit/test_htmlit_topic_previews.py tests/unit/test_htmlit_routes.py -q`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_topic_previews_browser.py -q -rs`
  (red, 0 skipped);
  `cd frontend && DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true npx vitest run src/components/HtmlitDeck/HtmlitTopicRibbon.test.tsx src/components/HtmlitDeck/HtmlitDeckFrame.ribbon.test.tsx`.
- [ ] **Step 3: Implement**; add one line to `slide-viewer.md` "Scroll Semantics": the html-it topic ribbon follows
  rules 2 and 3.
- [ ] **Step 4: Green**: `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit -k htmlit -q`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_topic_previews_browser.py tests/unit/test_htmlit_browser.py -q -rs`
  (green, 0 skipped); `cd frontend && npx vitest run src/components/HtmlitDeck src/components/Layout && npx tsc -b`.
- [ ] **Step 5: Commit**: the exact-fields test edit, then backend, then frontend.

---

### Task 5: Read and save the story on the server

**Files:**
- Modify: `src/services/htmlit_deck.py`, `src/services/graph/story_writer.py` (line 159: `keep_lines` becomes `keep_person_edits`), `src/api/routes/slides.py`
- Test: `tests/unit/test_htmlit_story_edit.py` (new)

Models: test=opus impl=sonnet

**Interfaces:**
- Consumes: `htmlit_deck.load`, `_write`, `check_story`, `keep_lines`, `topic_count`, `record_shared_deck_mutation`,
  and the session manager calls `save_line` uses (`_get_session_or_raise`, `_get_deck_owner_session`).
- Produces:
  - `htmlit_deck.PERSON_EDIT_KEYS: tuple = ("lines",)` (Tasks 7, 9, 10 append `"text"`, `"layout"`, `"look"`).
  - `htmlit_deck.keep_person_edits(story: dict, current: Optional[dict], *, pasted: bool) -> dict`: `keep_lines`
    first, then for every other key in `PERSON_EDIT_KEYS` the stored `current["deck"][key]` replaces whatever the new
    story has (a pasted story keeps its own value only where the stored story has none), and a key the stored story
    lacks is removed from a written story.
  - `htmlit_deck.story_for_editing(story: dict) -> dict`: a deep copy with every `PERSON_EDIT_KEYS` key removed
    from `deck`.
  - `htmlit_deck.STORY_EDIT_MAX_BYTES = 262144`.
  - `htmlit_deck.save_story_edit(session_id: str, story: dict, *, expected_version: Optional[int]) -> dict` →
    `{"version": int}`. One transaction, mirroring `save_line`: owner hop; no row → `HtmlitStoryNotBuiltError`;
    stale version → `VersionConflictError`; merge `keep_person_edits(story, stored, pasted=False)`; `check_story`
    errors → `ValueError` carrying the errors; `_write`; set the deck row's `title` and `slide_count` as `save_story`
    does; one `save_deck` mutation event for the acting session. `save_story` itself stays the turn path; this is its
    sibling for an edit outside a turn.
  - `GET /api/slides/htmlit/story?session_id=<id>` → `{"story": story_for_editing(stored), "version": int}`;
    CAN_VIEW; 409 when not an html-it deck; 404 when there is no story.
  - `PUT /api/slides/htmlit/story` body `{session_id, story: object, expected_version?: int}` → `{"version": int}`;
    the Global Constraints' error mapping; a story whose JSON is over `STORY_EDIT_MAX_BYTES` is 413; a `check_story`
    refusal is 400 with `detail` a list of at most 8 strings.

- [ ] **Step 1: Write the failing tests** (`test_htmlit_story_edit.py`, using the DB and permission fixtures of
  `tests/unit/test_htmlit_lines.py`, which exercises `save_line` end to end)
  - `keep_person_edits`: stored lines survive a story that drops them or rewrites them; a written story's own
    `deck.lines` is dropped; with a second key appended to `PERSON_EDIT_KEYS` by monkeypatch, its stored value
    survives and a model-written value is dropped; a pasted story keeps its own value where none is stored.
  - `story_for_editing` returns no `deck.lines` and leaves the input unchanged.
  - `save_story_edit`: bumps the version by one; the stored story equals the edit plus the stored lines (an edit that
    carries different `deck.lines` does not change them); the deck row's title and `slide_count` follow; one
    `save_deck` mutation event is recorded for the acting session; a stale `expected_version` raises and writes
    nothing; a story `check_story` refuses raises with its errors and writes nothing; a contributor session writes
    the owner's row.
  - Routes: GET returns the story without lines and the version; PUT round-trips a changed `title` and the next GET
    shows it; 403 without CAN_EDIT; 423 without the editing lock; 409 busy, stale, or a slides deck; 400 with the
    refusal list; 413 over the size; the story writer node (`story_writer_node`) now calls `keep_person_edits` (its
    existing lines tests stay green unchanged).
- [ ] **Step 2: Confirm red**: `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit/test_htmlit_story_edit.py -q`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Green**: `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit -k htmlit -q`.
- [ ] **Step 5: Commit.**

---

### Task 6: A Story view in the Spec tab's place, and the html-it tip

**Files:**
- Create: `frontend/src/components/HtmlitDeck/HtmlitStoryView.tsx`
- Modify: `frontend/src/services/api.ts`, `frontend/src/components/Layout/AppLayout.tsx` (the view controls about lines 1453-1480 and the spec pane about line 1547), `frontend/src/tips/tips.json`
- Test: `frontend/src/components/HtmlitDeck/HtmlitStoryView.test.tsx` (new), `frontend/src/components/Layout/AppLayout.htmlitStory.test.tsx` (new), `frontend/src/components/Layout/AppLayout.htmlitSpec.test.tsx` (edit), `frontend/src/tips/tips.test.ts` (unchanged; must pass)

Models: test=opus impl=sonnet

**Interfaces:**
- Consumes: Task 5's routes.
- Produces:
  - `api.getHtmlitStory(sessionId: string): Promise<{ story: Record<string, unknown>; version: number }>`.
  - `api.saveHtmlitStory(sessionId: string, story: Record<string, unknown>, expectedVersion?: number): Promise<{ version: number }>`;
    rejects with `ApiError`: 409 "The deck changed. Reload it and try again.", 423 "Someone else is editing this
    deck.", 400 with the server's reasons joined, 413 "The story is too long to save.", else "Could not save the
    story.".
  - `HtmlitStoryView` props `{ sessionId: string; info: HtmlitDeckInfo; readOnly: boolean; onSaved: () => void }`.
  - AppLayout: `refreshHtmlitBlock(): Promise<void>`, a `useCallback` that calls `api.getSlides(sessionId)` and
    `setHtmlit(result?.htmlit ?? null)`, the same read the effect at about line 235 makes after a turn. The Story
    view's `onSaved` is wired to it. Task 11's Look save uses it too. (`handleHtmlitLineVersion` stays for line and
    text saves, which change only the version.)

**Design.** The view toggle shows "Story" (`data-testid="view-toggle-story"`) where Spec would be, only on an html-it
deck; the Spec toggle stays hidden there, the tour's switch to `'spec'` stays a no-op, and a deck that becomes html-it
still goes back to Slides. `showSpec` keeps its meaning (the second pane); on an html-it deck the second pane renders
`HtmlitStoryView` in place of `SpecView`, hidden and never unmounted, like its neighbours. The view loads the story
on mount and whenever `info.version` changes while not dirty. It shows readable sections in this order, each with a
heading: "The deck" (title, audience, decision, next step, mode), "The story" (company, protagonist, challenge,
journey, resolution, impact), "Key numbers", "Acts", "Products", "Discovery", "Resources", "Sources", and "On-screen
copy" (everything under `deck`). Labels come from the keys in plain words (`next_step` → "Next step"); list items are
numbered. Editors get Edit, which turns every string into a textarea; structure (adding or removing items) is not
editable in this version, and a one-line hint says so. Save is enabled only after a change; on success it calls
`onSaved` (AppLayout's `refreshHtmlitBlock`, so the new version, title and topics all arrive and the frame reloads
the rebuilt deck) and shows "Saved"; a refusal shows its reasons under Save and keeps the edits; Cancel puts the
loaded story back. AppLayout passes `readOnly={isReadOnly || isGenerating}`, so viewers never get Edit and nobody
edits the story while a chat turn is running (an open edit stays on screen, with Save disabled, until the turn ends).

Tip, appended to `tips.json`. It answers Robert's point 4 ("html-it needs an explainer"): what an html-it deck is,
and where its story is.
`{"id": "htmlit-deck-story", "title": "html-it decks build as you present, from a story you can edit", "body": "An html-it deck builds each slide step by step when you present, and Story beside Slides lets you read and edit its story.", "screenshot": false}`
(23 words; the README's cap is 25). No capture run (it drives a browser).

- [ ] **Step 1: Write the failing tests**
  - `HtmlitStoryView.test.tsx` (mock `api`): renders the section headings in order with the fixture story's values;
    no `lines` appears; a read-only view has no Edit; Edit then a change to the title then Save calls
    `saveHtmlitStory` with the whole story, only that field changed, and `info.version` as the expected version, then
    calls `onSaved`; Save is disabled before a change; a 400 shows each reason and keeps the typed text; a 409 shows
    its message; Cancel restores the loaded text; a new `info.version` reloads only when not dirty; with `readOnly`
    true there is no Edit, and turning `readOnly` true during an edit disables Save without losing the typed text.
  - `AppLayout.htmlitStory.test.tsx` (AppLayout rendered as the existing `AppLayout.htmlit*.test.tsx` files render
    it, with `api` mocked at the network functions only, never `refreshHtmlitBlock` or `onSaved`): after a Story save
    that changes the title, the next `api.getSlides` returns a block with the new title and version; the deck bar
    then shows the new title and the frame's src carries the new version. While `isGenerating` is true, the Story
    pane has no Edit.
  - `AppLayout.htmlitSpec.test.tsx`: the html-it deck shows a Story toggle and no Spec toggle; clicking Story shows
    the story pane and hides the deck pane; Slides brings the deck back with the same frame element (not remounted);
    the tour's `'spec'` switch stays a no-op; a slides deck shows Spec and no Story.
  - `tips.test.ts` passes with the new tip.
- [ ] **Step 2: Confirm red**: `cd frontend && DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true npx vitest run src/components/HtmlitDeck/HtmlitStoryView.test.tsx src/components/Layout/AppLayout.htmlitStory.test.tsx src/components/Layout/AppLayout.htmlitSpec.test.tsx src/tips`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Green**: `cd frontend && npx vitest run src/components src/tips && npx tsc -b`.
- [ ] **Step 5: Commit**: the existing-test edit, then the view, then the tip.

---

### Task 7: Typed text on the server: storage, block, save route

**Files:**
- Modify: `src/services/htmlit_deck.py`, `src/api/routes/slides.py`
- Test: `tests/unit/test_htmlit_text.py` (new)

Models: test=opus impl=sonnet

**Interfaces:**
- Consumes: Task 5's `PERSON_EDIT_KEYS`, `keep_person_edits`; `topics(story)`; `_build_all`; `_with_lines_block`'s
  escaping.
- Produces:
  - `PERSON_EDIT_KEYS` gains `"text"`.
  - `TEXT_MAX = 2000`; `TEXT_BLOCK_ID = "tellr-text"`;
    `_TEXT_ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/(\d{1,3}(?:\.\d{1,3}){0,15})$")` (topic id, then the
    element's child-index path from its `section`).
  - `texts(story) -> Dict[str, Dict[str, str]]`: `deck.text`, keeping only `{"old": str, "text": str}` entries.
  - `with_text(story: dict, text_id: str, old: str, text: str) -> dict`: a copy with one override set. Blank `text`
    deletes it (the slide shows html-it's own text again); an existing entry keeps its stored `old`; refuses
    (`ValueError`) an id that fails `_TEXT_ID`, a topic id the deck lacks, a non-string, a value over `TEXT_MAX`, or
    a line break or control character in `text` (leaf text is one line).
  - `_with_text_block(deck_html, found) -> str`: `<script type="application/json" id="tellr-text">` before `</head>`,
    escaped as the lines block is. `_build_all` adds it to `deck.html`, so the thumbnails, the presenter previews,
    the exports and the single file carry it.
  - `save_text(session_id, text_id, old, text, *, expected_version) -> {"id", "text", "version"}`, mirroring
    `save_line` (one `update_slide` mutation, object id the topic id, no save point).
  - `PATCH /api/slides/htmlit/text` body `{session_id, id (max 200), old (max TEXT_MAX), text (max TEXT_MAX), expected_version?}`.

- [ ] **Step 1: Write the failing tests**
  - `with_text`: sets, replaces (keeping the first `old`), deletes on blank, and deletes the map when empty; every
    refusal above; the input story is unchanged.
  - `_build_all`: a story with `deck.text` gives a `deck.html` holding the block once, whose JSON parses back to the
    map; `</script>` and `<` inside a value cannot close the block (the raw HTML holds `<`); no map, no block.
  - `export_documents(story)` documents and `single_file_html(story)` carry the block.
  - `keep_person_edits` keeps `deck.text` across a model-written story.
  - `save_text` and the route: the full error mapping (CAN_EDIT, 423, 409 busy, 409 stale, 409 slides deck, 400
    refusal), the version bump, one mutation event, and the returned `text` as stored.
- [ ] **Step 2: Confirm red**: `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit/test_htmlit_text.py -q`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Green**: `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit -k htmlit -q`.
- [ ] **Step 5: Commit.**

---

### Task 8: Typing on html-it slides, the way #402 types on Tellr slides

**Files:**
- Create: `scripts/html_it_kit_patches/text_edit.py`
- Modify: sync script, patches README, vendored kit via the sync, `frontend/src/services/api.ts`, `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx`, `frontend/src/components/Layout/AppLayout.tsx` (pass `textEditable` and `onNotice`)
- Test: `tests/unit/test_htmlit_text_edit_browser.py` (new), `tests/unit/test_htmlit_kit_patches.py` (extension), `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.textEdit.test.tsx` (new)

The existing frame tests render `HtmlitDeckFrame` with no `ToastProvider`; they stay unedited and green, because the
frame takes its notices through a prop, never `useToast`.

Models: test=opus impl=opus

**Interfaces:**
- Consumes: Task 7's block and route; Task 3's wheel forwarder (it already skips contenteditable focus).
- Produces:
  - Kit (`text_edit.py`, TARGET the deck, anchor `  fitScale();\n  readHash();\n  render();\n`, a block inserted
    before it in the engine's scope):
    - **At boot, in every context** (Tellr's frame, a topic thumbnail, a `?embed=1` preview, the single file on
      `file://`, the export's capture browser): read `#tellr-text`; for each id, find the section whose
      `data-slide-id` is the topic id, walk the child-index path, and set `textContent` to `text` only when the
      element has no element children and `collapse(textContent) === old`. Otherwise skip it.
    - **The whitespace rule, one function on both sides:** `collapse(s) = s.replace(/\s+/g, ' ').trim()`. The kit
      posts `old`, `before` and `text` already collapsed, the server stores them as posted, and the boot apply
      compares `collapse(element.textContent)` with the stored `old`. The child-index path is computed on the
      section as built, never after the kit's `render()` has added or moved nodes: the kit records each eligible
      element's path once, at boot, before the first `render()` (the patch's anchor runs before it), and reuses it.
    - Host commands: `{cmd:'text-edit', value: boolean}` turns editing on or off; `{cmd:'text', id, text}` sets one
      element in place (plain text, same resolution rule without the `old` check).
    - Editing on: `<html>` gets class `tellr-text-on`; in the active topic every eligible element gets
      `data-tellr-text="<id>"`. Eligible: inside `section.slide[data-slide-id]`, no element children, non-blank text,
      not inside `.notes, svg, a, button, .toolbar, .rail, .dots, .hint, .captionbar, .detail-panel, .edit-panel`,
      and not a `.pnum` (the kit rewrites page numbers).
      Hover: an `outline` (never a border, so layout never moves) and a text cursor.
    - Click on an eligible element (a `window` capture listener): the click never reaches the deck (no topic
      advance), the element becomes `contenteditable="plaintext-only"` with the caret at the click point, and the
      deck posts `{type:'htmlit:typing', version:1, on:true}`. One element at a time.
    - While typing: a `window` capture keydown listener lets every key reach only the element (stop immediate
      propagation; no `preventDefault` except Enter and Escape). Enter commits; Escape restores the text from when
      typing began and posts nothing; blur commits. Paste inserts plain text.
    - Commit when the text changed: post `{type:'htmlit:text-edit', version:1, id, old, before, text}`, where `old`
      is html-it's own text for that element (captured the first time the id is seen, before any override),
      `before` is the text when typing began, and `text` is the new text; all three are `collapse`d (so line breaks
      become spaces), and `text` is cut at 2000. Then post `{type:'htmlit:typing', on:false}`.
  - Frontend:
    - `api.saveHtmlitText(sessionId: string, id: string, old: string, text: string, expectedVersion?: number): Promise<{ id: string; text: string; version: number }>`
      (messages as `saveHtmlitLine`'s).
    - `HtmlitDeckFrame` prop `textEditable?: boolean`; AppLayout passes `!isReadOnly && !isGenerating`.
    - `HtmlitDeckFrame` prop `onNotice?: (message: string, kind: 'error' | 'success') => void`; AppLayout passes
      `(message, kind) => showToast(message, kind)` (its existing `showToast`, AppLayout.tsx about line 230). With no
      prop, a notice goes only to the status chip. Tasks 9 and 11 reuse this prop.
    - The frame sends `{cmd:'text-edit', value: textEditable}` after the deck's first `htmlit:host-state` and whenever
      the prop changes.
    - On `htmlit:typing` it tracks `typing`; while typing, a new version from elsewhere waits, and the frame reloads
      once typing ends.
    - On a well-formed `htmlit:text-edit` from its own window (strings, `text` at most 2000): status "Saving…", then
      `saveHtmlitText` with `latestVersion`. Success: add the version to `ownVersions` (no reload), `onVersion`,
      status "Saved" for 1.5 s. A 409 or 423: `onNotice(message, 'error')` and `{cmd:'text', id, text: before}` to
      put the slide back. Any other failure: status "Not saved" with a Retry button that sends the same save again.
    - The status chip sits in the deck bar (`data-testid="htmlit-text-status"`).

**What is consistent with #402, and what is not** (state this in the README row and the PR body): the same gate
(editors only, not during a turn), hover outline, click to type, click away or Enter to save, Escape to revert, a
"Saving…", "Saved", "Not saved" with Retry chip, and paging blocked while typing. Not carried over: bold, italic,
underline, size and colour (html-it text is plain, styled by the kit), bullets, and text that holds inline markup
(html-it splits styled runs into their own elements, such as a title's lead and accent, and each run is editable on
its own).

- [ ] **Step 1: Write the failing tests**
  - Browser (`test_htmlit_text_edit_browser.py`, attach-only; a host page framing `deck.html?v=1&builds=off` that
    records every message): with editing on, clicking the title topic's headline lead does not change the topic;
    typing then Enter makes the host receive one `htmlit:text-edit` whose `id` matches `_TEXT_ID`, whose `old` and
    `before` are the original text and whose `text` is the typed text; `htmlit:typing` brackets it; Escape after
    typing restores the text and posts no edit; ArrowRight while typing does not move the deck; a wheel while typing
    posts no `htmlit:wheel`; with editing off a click advances as before; a `.notes` paragraph and a docs link are
    never made editable, nor a `.pnum`. Boot apply: a deck built from a story whose `deck.text` holds that id with
    the right `old` shows the new text; with a wrong `old` it shows html-it's own text; the same holds in the topic
    preview document and in the single file opened from `file://`; `{cmd:'text'}` sets text in place.
  - **Save-then-reload round trip** (`test_a_typed_edit_finds_its_element_after_a_reload`): on two different
    elements (a headline run, and a card's text deep in a build-bearing topic), type an edit whose source text
    holds a line break or double space in the built HTML if the demo deck has one; take the posted `{id, old, text}`
    exactly as the host received it; build a story with `deck.text = {id: {"old": old, "text": text}}` through
    `htmlit_deck.with_text` and `render`; load that deck fresh in a new frame; assert the same element (found by
    the same selector the test clicked) shows `text`, and no other element changed.
  - Kit patch harness entries.
  - `HtmlitDeckFrame.textEdit.test.tsx` (mock `api`; pass a spy `onNotice`): `text-edit true` is posted after the
    first host-state when `textEditable`, `false` when the prop turns false; an `htmlit:text-edit` calls
    `saveHtmlitText` with id, old, text and the current version; success keeps the same iframe element (no reload)
    and shows "Saved"; 409 calls `onNotice` with the message and `'error'` and posts `{cmd:'text', id, text: before}`;
    500 shows "Not saved" and Retry calls the save again with the same arguments; a version from elsewhere while
    typing does not reload until `typing:false`; messages from another window, or with a non-string or over-long
    `text`, are ignored; rendering the frame with no `onNotice` and no provider does not throw.
- [ ] **Step 2: Confirm red**:
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit/test_htmlit_kit_patches.py -q`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_text_edit_browser.py -q -rs`
  (red, 0 skipped);
  `cd frontend && DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true npx vitest run src/components/HtmlitDeck/HtmlitDeckFrame.textEdit.test.tsx`.
- [ ] **Step 3: Implement**, re-vendor, README row.
- [ ] **Step 4: Green**: `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit -k htmlit -q`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_text_edit_browser.py tests/unit/test_htmlit_host_nav_browser.py tests/unit/test_htmlit_single_file_browser.py tests/unit/test_htmlit_topic_previews_browser.py -q -rs`
  (green, 0 skipped); `cd frontend && npx vitest run src/components && npx tsc -b`.
- [ ] **Step 5: Commit**: harness extension, kit patch and re-vendor, frontend.

---

### Task 9: Move and resize boxes on html-it slides (park if it does not map)

**Files:**
- Create: `scripts/html_it_kit_patches/box_layout.py`
- Modify: `src/services/htmlit_deck.py`, `src/api/routes/slides.py`, sync script, patches README, vendored kit via the sync, `frontend/src/services/api.ts`, `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx`
- Test: `tests/unit/test_htmlit_layout.py` (new), `tests/unit/test_htmlit_box_layout_browser.py` (new), `tests/unit/test_htmlit_kit_patches.py` (extension), `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.layout.test.tsx` (new)

Models: test=opus impl=opus

**Gate (first step; park on failure).** #406 stores a move as the CSS `translate` property and a resize as `width` and
`height` (`docs/technical/slide-viewer.md`, "Hand layout"). `translate` composes with the kit's own `transform`
(its spotlight scales a `.step`), so it may map. Before any product code, the test author writes
`test_the_kit_keeps_a_hand_translate_through_every_build` in the browser file: on the demo deck, set
`translate: 40px 0px` and a `width` on one card in a build-bearing topic, step through every build and back to
settled, and assert the inline values are still there and the card's box moved by 40 canvas px at settled. If that
fails because the kit rewrites inline styles or its layout overrides them, the supervisor parks this task:
`PARKED: Task 9 — html-it layouts do not hold a hand translate or size (<what failed>)`. Recolour, add, duplicate,
delete and z-order are not in this task either way: html-it has no story home for a new box, and colour belongs to the
look (Task 10).

**Interfaces (if the gate passes):**
- Consumes: Task 8's id format, enable handshake, and status chip.
- Produces:
  - `PERSON_EDIT_KEYS` gains `"layout"`; `deck.layout` maps a Task 7-format id to
    `{"translate"?: "<x>px <y>px", "width"?: "<n>px", "height"?: "<n>px"}`, whole numbers, `translate` within ±1360
    by ±765 canvas px, sizes 8 to 1360 by 8 to 765.
  - `with_layout(story, layout_id, styles: Optional[dict]) -> dict` (None deletes), `_with_layout_block` (id
    `tellr-layout`), `save_layout(...)` and `PATCH /api/slides/htmlit/layout` body
    `{session_id, id, styles: object | null, expected_version?}`, mirroring Task 7.
  - Kit (`box_layout.py`, `OLD` exactly `  window.HTMLIT_DECK={getState:function(){return clone(publicState());},`,
    html-it's own text, one occurrence, checked 2026-12-09; it holds a `(`, so the harness's missing-anchor test can
    break it; the block is inserted before it): boot apply of `#tellr-layout` with
    `style.setProperty` for the three properties only; `{cmd:'layout-edit', value}` (Tellr sends it with the same
    value as `text-edit`); a box is an element in the active topic with a visible border or background that is not
    the section, not inside `svg, .notes` or the controls; a drag past 4 screen px on a box moves it (canvas px =
    screen px / the deck's `--fit`), clamped inside the 1360x765 canvas; one selected box shows a bottom-right handle
    that resizes it; Escape during a drag puts it back; on release post
    `{type:'htmlit:layout-edit', version:1, id, before, styles}`. A plain click still goes to text editing.
  - Frontend: `api.saveHtmlitLayout(sessionId: string, id: string, styles: Record<string, string> | null, expectedVersion?: number): Promise<{ id: string; styles: Record<string, string> | null; version: number }>`;
    the frame saves like Task 8 and on a 409 or 423 calls `onNotice(message, 'error')` and sends
    `{cmd:'layout', id, styles: before}`.

- [ ] **Step 1: Write the failing tests** (the gate test first, then): `with_layout` validation (non-integer, out of
  range, unknown property, unknown topic all refused; None deletes); block escaping; `keep_person_edits` keeps
  `deck.layout`; route error mapping; browser: a drag moves a card and posts one `htmlit:layout-edit` with a
  `translate` whose numbers match the drag in canvas px; a drag back to the start posts nothing; Escape cancels; the
  boot apply shows a stored translate in the frame, the topic preview and the single file; frontend save, revert and
  retry as in Task 8.
- [ ] **Step 2: Confirm red** (or park on the gate):
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_box_layout_browser.py -q -rs`
  (0 skipped; the gate test must pass here, the rest red);
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit/test_htmlit_layout.py tests/unit/test_htmlit_kit_patches.py -q`;
  `cd frontend && DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true npx vitest run src/components/HtmlitDeck/HtmlitDeckFrame.layout.test.tsx`.
- [ ] **Step 3: Implement**, re-vendor, README row.
- [ ] **Step 4: Green**: `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit -k htmlit -q`;
  `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run pytest tests/unit/test_htmlit_box_layout_browser.py tests/unit/test_htmlit_text_edit_browser.py -q -rs`
  (green, 0 skipped); `cd frontend && npx vitest run src/components && npx tsc -b`.
- [ ] **Step 5: Commit**: harness extension, kit patch and re-vendor, backend, frontend.

---

### Task 10: A Tellr design system gives an html-it deck its look (server)

**Files:**
- Create: `src/services/htmlit_brand.py`
- Modify: `src/services/htmlit_deck.py`, `src/api/routes/sessions.py` (`get_htmlit_file`, the topic route, `_htmlit_block`), `src/api/routes/export.py` (`export_pptx_huashu_htmlit`, about line 1518) and `src/api/routes/google_slides.py` (`/from-htmlit`, about line 778) only if they need the branded documents passed in, `src/api/routes/slides.py`
- Test: `tests/unit/test_htmlit_brand.py` (new), `tests/unit/test_htmlit_routes.py` (one edit)

Models: test=opus impl=sonnet

**Interfaces:**
- Consumes: `src/database/models/design_system.py` (`DesignSystem`: `id`, `name`, `is_active`, `created_by`,
  `version`, `font_mapping_json`; `DesignSystemToken`: `group`, `name`, `value`; `DesignSystemAsset`: `kind`
  (`font`, `logo`, `lockup`, …), `mime`, `data`, `size_bytes`); `htmlit_deck.CREATED_BY` (the built-in html-it row,
  never a look); Task 1's `single_file_html`, Task 4's `topic_preview`, `export_documents`, Task 5's
  `PERSON_EDIT_KEYS`.
- Produces:
  - `htmlit_brand.Brand` (frozen dataclass): `design_system_id: int`, `name: str`, `light: Dict[str, str]` (kit
    variable → value), `accent_dark: Optional[str]`, `font_family: Optional[str]`, `font_faces: Tuple[str, ...]`,
    `logo_data_url: Optional[str]`.
  - `htmlit_brand.brand_from_design_system(db, design_system_id: int) -> Optional[Brand]` (None when missing,
    inactive or the html-it row). Each call reads the row's `(id, version, updated_at)` (one small query); tokens and
    assets are read and the `Brand` is built only when that key is not in a small in-process LRU (32 entries).
  - `htmlit_brand.apply_brand(deck_html: str, brand: Optional[Brand]) -> str`: None returns the input unchanged.
    Otherwise it inserts `<style id="tellr-brand">` just before `</head>` (after the kit's own styles, so it wins),
    and replaces every `<svg class="lockup" role="img" aria-label="Databricks"><use href="#db-lockup"/></svg>` (two
    in the demo deck, checked) with `<img class="lockup" alt="<brand name, escaped>" src="<logo data URL>">` when
    there is a logo.
  - `PERSON_EDIT_KEYS` gains `"look"`; `deck.look = {"design_system_id": int}`; `htmlit_deck.look_id(story) -> Optional[int]`;
    `with_look(story, design_system_id: Optional[int]) -> dict`; `save_look(session_id, design_system_id, *, expected_version) -> {"design_system_id", "version"}`
    (refuses a missing, inactive or html-it design system with `ValueError`); `PATCH /api/slides/htmlit/look` body
    `{session_id, design_system_id: int | null, expected_version?}`.
  - `htmlit_deck.branded(story: dict, html: str, *, db=None) -> str`: `apply_brand` with the story's look. A story
    with no look returns `html` unchanged and touches no database. Otherwise it uses the caller's `db`, or opens
    `src.core.database.get_db_session()` when `db` is None, the pattern `htmlit_design_system_id(db=None)` uses.
  - **The brand is applied after the build cache, never inside it.** `_built` (keyed on the story and the kit version)
    keeps caching unbranded `deck.html` and the unbranded single file; `_build_all` and `single_file_html` never
    brand. The brand is applied at serve time: in `get_htmlit_file` to the rendered `deck.html` and
    `SINGLE_FILE_NAME`; inside `topic_preview` to the deck before `_topic_document`; inside `export_documents` to the
    deck before it is split per topic. Not applied to the presenter shell or the runbook. So a design-system edit
    shows on the next serve, with no stale copy.
  - `_htmlit_block` gains `"look": {"design_system_id": int, "name": str} | None`.

**Colour mapping, exact.** Only tokens whose value is a plain colour are considered (the whole value matches
`^#[0-9A-Fa-f]{3,8}$` or `^(rgb|rgba|hsl|hsla)\(\s*[0-9.,%\s/]+\)$`); any other value is dropped. A token's **words**
are its `name` lowercased and split on every non-alphanumeric character and at each lower-to-upper camel hump
(`textPrimary` → `text`, `primary`). The rows below are tried **top to bottom, per token**:

| Row | A token's words include | Kit variables it sets |
|---|---|---|
| R1 accent ink | one of `accent`, `primary`, `brand` AND one of `ink`, `dark` | `--accent-ink`, `--accent-fill` |
| R2 line | one of `border`, `line`, `divider`, `stroke`, `outline` | `--line`, `--line-strong` |
| R3 muted | one of `muted`, `subtle`, `secondary`, `tertiary` | `--muted`, `--ink-2` |
| R4 background | one of `background`, `bg`, `canvas`, `page` | `--bg` |
| R5 paper | one of `surface`, `paper`, `card`, `panel` | `--paper` |
| R6 ink | one of `ink`, `text`, `foreground`, `fg`, `heading` | `--ink`, `--navy`, `--logo-word` |
| R7 accent | one of `primary`, `brand`, `accent` | `--accent`, `--red`, `--chart-1`, `--logo-mark` |

The algorithm: take tokens in ascending `id` order. For each token, find the FIRST row (R1 to R7) whose condition its
words meet. If that row's variables are already set by an earlier token, drop this token (it is not tried on later
rows). Otherwise that row's variables take the token's value. A token matching no row is dropped. After all tokens,
if R1 is unset and R7 is set, `--accent-ink` and `--accent-fill` take the R7 value. So `text-primary` sets `--ink`
(R6 comes before R7), `border-subtle` sets `--line` (R2 comes before R3), `text-secondary` sets `--muted`,
`background-primary` sets `--bg`, and `primary-dark` sets `--accent-ink`.

The light theme (`:root`) takes every mapped value. The dark theme (`html[data-theme="dark"]`) takes only the R7
value, on `--accent` and `--red`, so dark keeps html-it's own readable palette.

**Font choice, exact.** `font_mapping_json["families"]` is sorted by family name
(`design_system_service.build_font_mapping`), so list order means nothing; each entry has `family`, `variants` (each
with `weight`, `style`, `files`) and `tokens`. Only families whose `family` matches `^[A-Za-z0-9 _-]{1,64}$` count.
The body family is the first that meets, in this order of rules (ties within a rule broken by list order):
(1) a token whose words include `body`, `sans`, `base`, `text` or `primary`; (2) a token whose words include
`heading`, `display` or `title`; (3) a family name that contains neither `mono` nor `code` (case-insensitive). No
match means no font change. The chosen family becomes `font-family: "<family>", "DM Sans", system-ui, sans-serif` on
`html, body` (code keeps DM Mono). Its files: for each variant, in list order, each path in `files` is matched to the
design system's `DesignSystemAsset` of kind `font` whose `filename` equals the path's basename; mime (or extension)
`woff2`, `woff`, `ttf`, `otf` gives format `woff2`, `woff`, `truetype`, `opentype`. Each matched variant gives one
`@font-face` with `font-family`, a `data:` URL `src` with its `format()`, `font-weight` (the variant's `weight` when it
matches `^[1-9]00$`, else `400`) and `font-style` (`normal`, `italic` or `oblique`, else `normal`). Variants are added
while the running total of their asset bytes stays at or under `FONT_BUDGET_BYTES = 2_000_000`; the first variant that
would pass it, and every later one, is left out (the family name still applies).

**Logo.** The first asset of kind `logo`, then of kind `lockup` (ascending `id`), with mime `image/svg+xml`,
`image/png`, `image/jpeg` or `image/webp` and at most 512 KB. The deck's CSP already allows `data:` fonts and images
(`HTMLIT_DECK_CSP` in `src/api/middleware/security_headers.py`).

**What does not map** (state it in the PR body and in `htmlit_brand.py`'s docstring): the design system's slide
templates and layouts (`design_system_template`); type-scale, spacing and shadow tokens; the brand's written rules
(README, SKILL and compiled prompt text), which the story writer does not see; a second, dark palette (dark keeps
html-it's own, with the brand accent); token names that match no row above; chart colours past `--chart-1`; tint
fills; icons, illustrations and backgrounds; fonts without files, or over the budget; and the runbook, which keeps
html-it's look. A logo on the navy title topics may lack contrast; html-it's own lockup has a white-word variant there,
a customer logo does not.

- [ ] **Step 1: Write the failing tests** (`test_htmlit_brand.py`, design-system rows made with the ORM in the test DB
  session the html-it route tests use)
  - Mapping: tokens `brand-primary #0055AA`, `text-primary #222222`, `surface #FAFAFA`, `page-background #F0F0F0`,
    `border-subtle #DDDDDD`, `text-secondary #666666` give `--accent:#0055AA` (and `--red`, `--chart-1`,
    `--logo-mark`), `--ink:#222222` (not on `--accent`), `--paper:#FAFAFA`, `--bg:#F0F0F0`, `--line:#DDDDDD` (not on
    `--muted`), `--muted:#666666`, and `--accent-ink:#0055AA` by fallback; a later second `primary #FF0000` token is
    dropped (R7 already set); `textPrimary` (camel case) maps like `text-primary`; `primary-dark #003366` sets
    `--accent-ink`; the dark block sets only `--accent` and `--red`; tokens named `spacing-4` or `fs-24` map to
    nothing.
  - Font choice: families "Acme Mono" (tokens `font-mono`) and "Acme Sans" (tokens `font-sans`) pick "Acme Sans"
    although "Acme Mono" sorts first; a family with only a `heading` token is picked when no rule-1 family exists;
    two variants (400 normal, 700 italic) whose file basenames match two font assets give two `@font-face` rules with
    those weights and styles; a variant whose file has no matching asset gives no rule.
  - Freshness: serve `deck.html` for a story with a look, change the design system's accent token (and bump its
    `version`), serve again: the second body carries the new colour; the single file likewise.
  - Safety: values `red;} body{display:none`, `#fff</style><script>`, `url(x)`, `expression(1)` are absent from the
    output; a family name with a quote or `;` is not used; the style block appears once and the document still parses
    with every original `<script>`.
  - Fonts: one woff2 asset under budget gives one `@font-face` with a `data:font/woff2;base64,` URL; assets over
    budget give the family name with no `@font-face`.
  - Logo: a PNG logo replaces both lockups with `<img class="lockup"`, and no `<use href="#db-lockup"/>` remains; no
    logo leaves both lockups; an oversized logo is skipped.
  - `apply_brand(html, None)` returns the input byte for byte.
  - Look storage: `with_look` set and clear; `save_look` refuses the html-it row, an inactive and a missing design
    system; `keep_person_edits` keeps `deck.look`; the route's error mapping.
  - Every render path carries `id="tellr-brand"` for a story with a look and none without: the `deck.html` route,
    the single-file route, the topic route, and `export_documents`' HTML. The presenter route and the runbook route
    never do.
  - The block's `look` is `{design_system_id, name}` or None; edit the exact-fields test to name `look`.
- [ ] **Step 2: Confirm red**: `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit/test_htmlit_brand.py -q`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Green**: `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true uv run pytest tests/unit -k "htmlit or design_system" -q`.
- [ ] **Step 5: Commit**: the exact-fields edit, then the change.

---

### Task 11: The Look picker in the deck bar

**Files:**
- Modify: `frontend/src/services/api.ts`, `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx`, `frontend/src/components/Layout/AppLayout.tsx` (pass `onBlockChanged`)
- Test: `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.look.test.tsx` (new), `frontend/src/components/Layout/AppLayout.htmlitLook.test.tsx` (new)

Models: test=opus impl=sonnet

**Interfaces:**
- Consumes: Task 10's route and the block's `look`; Task 6's `refreshHtmlitBlock`; Task 8's status chip and
  `onNotice` prop; `configApi.listDesignSystems()` (`frontend/src/api/config.ts`, entries with `id`, `name`,
  `is_active`, `deck_kind`).
- Produces: `HtmlitDeckInfo.look?: { design_system_id: number; name: string } | null`;
  `api.saveHtmlitLook(sessionId: string, designSystemId: number | null, expectedVersion?: number): Promise<{ design_system_id: number | null; version: number }>`;
  `HtmlitDeckFrame` prop `onBlockChanged?: () => Promise<void> | void`, which AppLayout wires to `refreshHtmlitBlock`.

**Design.** The deck bar gets a "Look" select (`aria-label="Look"`, `data-testid="htmlit-look"`) after Fit: first
option "html-it (Databricks)" (value `""`), then every active design system whose `deck_kind` is not `'htmlit'`, by
name. It shows `info.look`. A change saves with `latestVersion`; on success the frame calls `onBlockChanged()` (not
`onVersion`), so AppLayout re-reads the whole block: `info.look` and `info.version` arrive together, the new version is
not in `ownVersions`, and the frame and the thumbnails reload with the new look. A failure shows its message in the
deck bar's status chip, calls `onNotice(message, 'error')`, and puts the select back. Read-only users see the look's name as plain text, no select. The picker sits on the deck rather
than in Agent Config because Agent Config's design-system choice is what makes a deck html-it, and it locks the other
entries on an html-it deck (`AgentConfigBar.tsx`, `tellrLockTitle`).

- [ ] **Step 1: Write the failing tests**
  - `HtmlitDeckFrame.look.test.tsx`: the options are "html-it (Databricks)" then the non-html-it active design
    systems only; the current look is selected; choosing one calls `saveHtmlitLook` with its id and the current
    version, then `onBlockChanged`; choosing "html-it (Databricks)" sends `null`; a 409 shows the message in the chip,
    calls `onNotice`, and restores the previous selection; read-only shows the name and no select; a failed list load
    leaves only the default option and no notice.
  - `AppLayout.htmlitLook.test.tsx` (AppLayout rendered as the `AppLayout.htmlit*.test.tsx` files render it; mock
    only the network functions `api.getSlides`, `api.saveHtmlitLook` and `configApi.listDesignSystems`, never
    `refreshHtmlitBlock`, `onBlockChanged` or `onVersion`): after choosing "Acme", `api.getSlides` is called again and
    returns a block with `look: {design_system_id: <Acme id>, name: "Acme"}` and a new version; the select then shows
    "Acme" (not "html-it (Databricks)"), and the frame's src carries the new version.
- [ ] **Step 2: Confirm red**: `cd frontend && DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true npx vitest run src/components/HtmlitDeck/HtmlitDeckFrame.look.test.tsx src/components/Layout/AppLayout.htmlitLook.test.tsx`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Green**: `cd frontend && npx vitest run src/components && npx tsc -b`.
- [ ] **Step 5: Commit.**

---

### Task 12: Devloop check, the PR, and the handover (outside the chain)

Models: test=n/a impl=sonnet

This task needs a push, a deploy, a browser and the open PR, so it is outside the chain. Morgan's own session runs
it after the final agent's handover.

- [ ] Morgan reads the ledger handover, including every `PARKED:` line (Task 9 may be parked by design).
- [ ] Push as the personal account and publish a dev build, per `CLAUDE.md` "Deploying dev builds", then deploy to
  `devloop` (never `devtest`).
- [ ] Browser check on devloop: Save as HTML, open the file from Finder, Present, both previews paint; the editor
  shows finished slides, Present builds; wheel and ribbon page; Story edit rebuilds the deck; typing on a slide
  saves and survives a reload and a chat turn; a customer design system's look on the deck, the thumbnails, the
  PowerPoint and the single file.
- [ ] Update the export PR's body: `## What's new` bullets for users, the list of existing-test edits, what does not
  map (Task 10), what #402 behaviour is not carried over (Task 8), the whole-slide line note (Task 2), that the
  exported PowerPoint and Google Slides files have no hyperlinks (spec row 3), and parked items.
