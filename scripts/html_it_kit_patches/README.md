# Local patches to the vendored html-it kit

Tellr vendors html-it 0.5.3 in `src/vendor/html_it/`. These patches change three of its files, the deck
(`examples/demo-package/DEMO_DECK.html`), the presenter (`template-present-notes.html`) and the reading doc the talk track
is built on (`template-reading-doc.html`), so that:

- Tellr's deck header runs the deck's toolbar, and the deck's own Present asks Tellr to open the presenter;
- the presenter's "deck: linked" pill takes you back to Tellr;
- a person's own Read aloud lines and notes show in the deck and can be edited from Tellr and from the presenter;
- Save as HTML gives one file with its presenter inside;
- Tellr pages the deck one topic per wheel gesture, and its topic ribbon jumps to a topic;
- builds can be turned on and off from Tellr's bar and from the presenter;
- an editor can type on a slide, and move and resize its boxes;
- the talk track prints on the light theme, whatever theme is on screen.

Morgan approved the first four patches in the table (the toolbar, Present, the linked pill and line editing) for
the html-it default-deck pull request (2026-12-07). They are ported from Enrich's patches of the same names (Enrich
commit `3ba7bc9` and `scripts/html_it_kit_patches/` on its `deck-direct-edit` worktree), cut down to what 0.5.3 does
not already carry. The other eight were written for Robert's review of html-it decks in Tellr (2026-12-09).

`scripts/sync_html_it_kit.sh` runs them after it copies the kit and before it writes `PROVENANCE.md`, so the
checksums there are the patched files'. Each one is idempotent and fails with no change when html-it's passage
has moved:

```bash
python3 -I scripts/html_it_kit_patches/<patch>.py src/vendor/html_it
```

| Patch | File it changes | What it does |
|---|---|---|
| `host_toolbar.py` | `examples/demo-package/DEMO_DECK.html` | The host page may send `{type:'htmlit:host-cmd', cmd}` for `theme`, `notes`, `present`, `fit`, `pdf` and `slides` (the .pptx). The deck presses its own matching button or Print menu item. `{cmd:'toolbar', value:false}` hides the deck's own toolbar, so Tellr's page shows one bar. The same block applies a person's own lines: it reads the built deck's `tellr-lines` JSON block (the story's `deck.lines`, keyed `<slide id>/<n>`, `/settled`, `/whole` or `/notes`) when the deck starts, sets each as plain text, takes `{cmd:'line', id, text}` to set one in place, reports the line on screen with `htmlit:host-where`, and adds `sayId`, `notesId` and `notesText` to the presenter payload. 0.5.3 took only `state` and `builds`. Edit is not a host command, because Tellr handles no `htmlit:edit-request`. |
| `present_via_host.py` | `examples/demo-package/DEMO_DECK.html` | Once the host has asked for the deck's state, a real click on the deck's own Present posts `{type:'htmlit:present'}` to the host, which opens the presenter itself. Both Present buttons then give the presenter Tellr's window as its opener. |
| `presenter_link.py` | `template-present-notes.html` | For a framed deck, "deck: linked" posts `{type:'htmlit:host-back'}` to the host page, then opens `''` in the window named `htmlit-deck-<token>`. Tellr names its window that way before it opens the presenter, so Tellr's tab comes forward and shows the presented deck. 0.5.3 called only `focus()`, which Chrome ignores from a pop-up. |
| `presenter_line_edit.py` | `template-present-notes.html` | Opened by Tellr with `home=`, the presenter asks its opener `htmlit:line-edit-ask` on the `home=` page's origin; on Tellr's `htmlit:line-edit-ok` (only for someone who can edit) it shows an Edit control on Read aloud and on the background notes. Save posts `{type:'htmlit:line-edit', id, text}` to its opener on the `home=` page's origin, and takes Tellr's `htmlit:line-saved` answer only from that window and origin. |
| `single_file_presenter.py` | `examples/demo-package/DEMO_DECK.html` | Adds `var TELLR_PRESENTER_B64` (a placeholder in the deck Tellr serves) and a head swap: opened at `#presenter&htmlit=<token>` (not as an `?embed=1` preview), the file replaces itself with the base64 presenter page, so a saved deck is one file with its presenter inside. Tellr's own deck never swaps. |
| `single_file_present_open.py` | `examples/demo-package/DEMO_DECK.html` | With no `data-notes-url` and a base64 presenter, the deck's Present opens this same file at `#presenter&htmlit=<token>`; otherwise it opens the same address as before. |
| `host_nav.py` | `examples/demo-package/DEMO_DECK.html` | Before html-it's `goBuild`, a self-contained block: the host's `{cmd:'page', value:1|-1}` moves one topic and `{cmd:'goto', id}` shows the topic with that `data-slide-id` (an unknown id changes nothing). A wheel over the deck is posted to the host as `{type:'htmlit:wheel', version:1, deltaY}` (not over the notes, the detail or edit panels, or text being typed or edited); Tellr pages one topic per gesture. Posts only after the host's `state`, only when framed on http(s), never from `?embed=1`. |
| `builds_toggle.py` | `examples/demo-package/DEMO_DECK.html` | Before html-it's `followPresenter`, a self-contained block: the linked presenter's `{type:'htmlit:cmd', cmd:'builds', value:true|false, token}` calls html-it's `setBuilds` (only for a deck that has builds, checked with `originOk` and the presenter's link token, never in a `?embed=1` preview). Every presenter sync also carries `builds` and `hasBuilds`. On the host's `state` ask the deck posts `{type:'htmlit:host-builds', version:1, has}` once, so Tellr can hide its Builds button on a deck with no builds. |
| `presenter_builds.py` | `template-present-notes.html` | After html-it's Topic notes listener, adds a `#buildsBtn` (`Builds on` or `Builds off`, `aria-pressed`), hidden until a sync says `hasBuilds === true`. It wraps `render`, so it follows only accepted syncs. A click posts html-it's own `htmlit:cmd` `builds` command, with the link token, to the deck. No key binding. |
| `text_edit.py` | `examples/demo-package/DEMO_DECK.html` | Before html-it's boot lines (`fitScale(); readHash(); render();`), a self-contained block. Each text element gets an id, `<topic id>/<child-index path>`, taken once on the sections as built. At boot, in every context (Tellr's frame, the deck on its own, a preview, a topic preview, the single file on `file://`), it reads the `tellr-text` JSON block (the story's `deck.text`) and shows each typed text only where the element still holds, once collapsed (`s.replace(/\s+/g, ' ').trim()`), the text it was typed over; otherwise html-it's own text stays. Framed in Tellr, the host's `{cmd:'text-edit', value}` (true or false) turns typing on or off (refused while builds are on, and builds turning on turns it off), and `{cmd:'text', id, text}` sets one element in place (`''` puts back html-it's own). With typing on: a hover outline, a click types in place (the click never reaches the deck), Enter or a click away saves, Escape puts the text back, and no key or wheel pages the deck while typing. A save posts `{type:'htmlit:text-edit', version:1, id, old, before, text}`, bracketed by `{type:'htmlit:typing', version:1, on}`. **Consistent with Tellr's own slide typing:** the same gate (editors only, not during a turn), the hover outline, click to type, click away or Enter to save, Escape to revert, Tellr's Saving…, Saved and Not saved with Retry, and no paging while typing. **Not carried over:** bold, italic, underline, size and colour (html-it text is plain, styled by the kit), bullets, and text that holds inline markup. An element with element children is never typed in, so a heading that mixes plain text and a styled run (`<h1>lead <span class="g">accent</span></h1>`) is typed in its styled run only. Never typed in: the notes, svg, links, buttons, the toolbar, rail, dots, hint, caption bar, the detail and edit panels, and page numbers. |
| `box_layout.py` | `examples/demo-package/DEMO_DECK.html` | Before html-it's `window.HTMLIT_DECK=` line, a self-contained block that runs before `text_edit.py`'s. Every element gets an id in `text_edit.py`'s format, `<topic id>/<child-index path>`, taken once on the sections as built. A box is an element with a visible background or border, not inside an svg, the notes or the deck's controls, and not a link or a button. At boot, in every context (Tellr's frame, the deck on its own, a preview, a topic preview, the single file on `file://`), it reads the `tellr-layout` JSON block (the story's `deck.layout`) and sets each stored `translate`, `width` and `height` with `style.setProperty`, only on an element that is still a box and only for a valid value (whole canvas px: a translate within 1360 by 765, a width of 8 to 1360, a height of 8 to 765). A size on a card that grows with its flex row also gets `flex: none`, which is never stored. Framed in Tellr, the host's `{cmd:'layout-edit', value}` (true or false) turns layout editing on or off (refused while builds are on, and builds turning on turns it off), and `{cmd:'layout', id, styles}` sets one box in place (`null` puts back html-it's layout). With layout editing on: a move cursor and an outline on a box, a press selects it and shows a resize handle at its bottom-right (on `<body>`, never inside a section), a drag past 4 px moves the box by the pointer's offset over `--fit`, clamped inside the canvas, a drag on the handle sets its width and height, and Escape during a drag puts it back. A release posts `{type:'htmlit:layout-edit', version:1, id, before, styles}`; a drag back to the start posts nothing, and the click after a drag never reaches the deck. A plain click in a box only selects it, but a click on typed text still types (`text_edit.py`). **Consistent with Tellr's own slide layout:** the same gate (editors only, not during a turn, and here only with builds off), drag to move, a corner handle to resize, Tellr's Saving…, Saved and Not saved with Retry. **Not carried over:** recolour, add, duplicate, delete and z-order (html-it has no story home for a new box, and colour belongs to the look). |
| `edit_state.py` | `examples/demo-package/DEMO_DECK.html` | Replaces the last line of html-it's `htmlit:host-state` literal in `tellHost` with one that also carries `tellrEdit`, true when `<body>` has the `tellr-edit-on` class. `text_edit.py` and `box_layout.py` keep that class true while either is on, and both hear the host's one `{cmd:'edit', value}` (true or false) beside their own `text-edit` and `layout-edit`. html-it's body-class observer already calls `tellHost`, so each change arrives in a report, including builds turning on (which turns editing off). The field is `tellrEdit`, never `edit` (html-it's own Edit button). Adds no listener and no post. Tellr's Edit button follows this field. |
| `reading_doc_print.py` | `template-reading-doc.html` | Inside html-it's reader module, adds `html, body { background: #fff !important; }` to its print rule, and a `beforeprint` listener that puts the light theme (`warm`) on while printing, with an `afterprint` listener that puts the reader's own theme back (a second `beforeprint` keeps the first theme). It sits before `if (!secs.length) return;`, so a doc with no sections or no Theme button gets it. One OLD/NEW pair, from the reader print rule to that line. Refuses (exit 1, no change, "delete this patch") when the reader module already has a `beforeprint` listener that sets `data-theme`. |

Why the toolbar patch: html-it's own toolbar fades out 4 seconds after load and comes back only on hover, so people
miss it.

Security: every deck command is heard only from `window.parent`, only from the deck's own web origin, and only for a
known command name. The presenter's `builds` command is heard under html-it's own presenter rules (`originOk`, the
link token, never a preview, a true or false value, and only for a deck with builds). The deck reads nothing from a
host command but its name, except these fields:

- `builds`: its true or false value;
- `line`: a string id and text;
- `page`: exactly 1 or -1;
- `goto`: a string id, only compared;
- `edit`, `text-edit` and `layout-edit`: true or false;
- `text`: a string id, only looked up, and a string set as plain text;
- `layout`: a string id, only looked up, and `null` or an object of which only `translate`, `width` and `height`
  with valid values are set.

The deck posts its state, `htmlit:host-where`, `htmlit:present`, `htmlit:wheel`, `htmlit:host-builds`,
`htmlit:typing`, `htmlit:text-edit` and `htmlit:layout-edit` only to the deck's own web origin, as 0.5.3 does for its
state. Tellr checks the source of every message: the deck's frame for everything the deck posts, and the presenter
window it opened for `htmlit:host-back`, `htmlit:line-edit-ask` and `htmlit:line-edit`.

Order: `host_toolbar.py`, then `present_via_host.py` (both patch the deck's host block, on separate lines), then
`presenter_link.py`, then `presenter_line_edit.py` (both patch the presenter, on separate passages). Then `single_file_presenter.py` and `single_file_present_open.py` (both patch the deck's head and Present handler, on separate passages). Then `host_nav.py` (before `goBuild`, on its own passage). Then `builds_toggle.py` (before `followPresenter`, on its own passage) and `presenter_builds.py` (after the presenter's Topic notes listener, on its own passage). Then `text_edit.py` (before html-it's boot lines, on its own passage; it runs after html-it's host block has applied `tellr-lines`). Then `box_layout.py` (before html-it's `window.HTMLIT_DECK=` line, four lines above `text_edit.py`'s passage and disjoint from it; its block runs before `text_edit.py`'s). Then `edit_state.py` (html-it's host-state line in `tellHost`, on its own passage). Then `reading_doc_print.py` (the reading doc, a different file from the others).

Delete a patch and its line in `scripts/sync_html_it_kit.sh` once a synced html-it release carries the change.
`host_toolbar.py` is html-it next-release tally item 53. `present_via_host.py` and `presenter_link.py` are item 52. The line editing in `host_toolbar.py` and `presenter_line_edit.py` comes out once html-it ships per-line ids and an override map (the notes-editing review's H1, H2 and H5).
Once no patch is left, delete this folder. Tests: `tests/unit/test_htmlit_kit_patches.py`,
`tests/unit/test_htmlit_host_toolbar_browser.py`, `tests/unit/test_htmlit_host_nav_browser.py`,
`tests/unit/test_htmlit_builds_toggle_browser.py`, `tests/unit/test_htmlit_builds_present_browser.py`,
`tests/unit/test_htmlit_text_edit_browser.py`, `tests/unit/test_htmlit_box_layout_browser.py`,
`tests/unit/test_htmlit_single_file.py`, `tests/unit/test_htmlit_single_file_browser.py`,
`tests/unit/test_htmlit_lines_kit.py` and `tests/unit/test_htmlit_lines_browser.py`.
