# Local patches to the vendored html-it kit

Tellr vendors html-it 0.5.3 in `src/vendor/html_it/`. These patches change two of its files so that Tellr's deck
header runs the deck's toolbar, the presenter's "deck: linked" pill takes you back to Tellr, and a person's own Read
aloud lines and notes show in the deck and can be edited from Tellr and from the presenter. Morgan
approved them for the html-it default-deck pull request (2026-12-07). They are ported from Enrich's patches of the
same names (Enrich commit `3ba7bc9` and `scripts/html_it_kit_patches/` on its `deck-direct-edit` worktree), cut down
to what 0.5.3 does not already carry.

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

Why the toolbar patch: html-it's own toolbar fades out 4 seconds after load and comes back only on hover, so people
miss it.

Security: every deck command is heard only from `window.parent`, only from the deck's own web origin, and only for a
known command name. The presenter's `builds` command is heard under html-it's own presenter rules (`originOk`, the link token, never a preview, a true or false value, and only for a deck with builds). The deck reads nothing from the message but that name, except `builds`, which keeps its true or
false value, `line` (a string id and text), `page` (exactly 1 or -1) and `goto` (a string id, only compared). The deck
posts its state, `htmlit:present`, `htmlit:wheel` and `htmlit:host-builds` only to the deck's own web origin, as 0.5.3 does. Tellr
checks the source of every message: the deck's frame for the state and `htmlit:present`, and the presenter window it
opened for `htmlit:host-back`.

Order: `host_toolbar.py`, then `present_via_host.py` (both patch the deck's host block, on separate lines), then
`presenter_link.py`, then `presenter_line_edit.py` (both patch the presenter, on separate passages). Then `single_file_presenter.py` and `single_file_present_open.py` (both patch the deck's head and Present handler, on separate passages). Then `host_nav.py` (before `goBuild`, on its own passage). Then `builds_toggle.py` (before `followPresenter`, on its own passage) and `presenter_builds.py` (after the presenter's Topic notes listener, on its own passage).

Delete a patch and its line in `scripts/sync_html_it_kit.sh` once a synced html-it release carries the change.
`host_toolbar.py` is html-it next-release tally item 53. `present_via_host.py` and `presenter_link.py` are item 52. The line editing in `host_toolbar.py` and `presenter_line_edit.py` comes out once html-it ships per-line ids and an override map (the notes-editing review's H1, H2 and H5).
When all three are gone, delete this folder. Tests: `tests/unit/test_htmlit_kit_patches.py`,
`tests/unit/test_htmlit_host_toolbar_browser.py`, `tests/unit/test_htmlit_host_nav_browser.py`, `tests/unit/test_htmlit_builds_toggle_browser.py`,
`tests/unit/test_htmlit_lines_kit.py` and `tests/unit/test_htmlit_lines_browser.py`.
