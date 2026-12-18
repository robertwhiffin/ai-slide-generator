# Vendored html-it kit

These files build an html-it deck, its presenter view, and its talk-track runbook inside Tellr
(`src/services/htmlit_deck.py`). They are copied from html-it unchanged, except for Tellr's local
patches in `scripts/html_it_kit_patches/` (host_toolbar.py present_via_host.py presenter_link.py presenter_line_edit.py single_file_presenter.py single_file_present_open.py host_nav.py builds_toggle.py presenter_builds.py text_edit.py box_layout.py edit_state.py reading_doc_print.py platform_docs.py builds_level.py general_docstring.py topic_kinds.py scrub_internal.py), which
change `examples/demo-package/DEMO_DECK.html`, `template-present-notes.html`, `template-reading-doc.html` and `build_demo_deck.py`. The last, `scrub_internal.py`, also makes
`positioning_data.json` an illustrative example pack and removes internal references from the other files.
html-it's `template-present-deck.html` is copied, scrubbed by the same patches, and moved to
`tests/unit/fixtures/htmlit_general/` as the structure tests' reference. It is not shipped and has no checksum here.
The checksums below are taken after the patches. Do not edit these files here: change html-it or a patch, then run
`scripts/sync_html_it_kit.sh <html-it root>`.

| | |
|---|---|
| Source | fe-html-it plugin, skills/html-it/resources |
| Version | 0.5.3 |
| Commit | 32c31cfc36f96158d5190cb2afa91ee81c557dfa |
| Synced | 2026-12-18 |

## Files

| File | SHA-256 |
|---|---|
| `build_demo_deck.py` | `e65ec6e17fe75b3a9edb967ccc4a74cddfbcfc0db0d41d8e7ed35d03fe43a96c` |
| `build_demo_runbook.py` | `6697a91ef665c26faf5de7061444df349e23f668b53db25164707e7a4d8b8e24` |
| `prose_lint.py` | `0e25fad1b5c32a65706d62ebf3140d3d59863e3f983a3025521abd7ebe64898d` |
| `banned-words.txt` | `a4d73bdd76e92ece6db4b7b264c8a33d0098daa87da82dd4591f43f40a746b2b` |
| `positioning_data.json` | `d5dd316515a5d31ba5d03d728e3a5c945d8ddb22c0db2e5fcf4b8c5cda16b66a` |
| `demo_story.schema.json` | `47ed30284575c2901182047ee193705bf0bef6b06a7ca2291626cc609d24e569` |
| `DEMO_PACKAGE.md` | `a2a6f225a4b7c9e3c43ee2a8c2f5761273c5b153ca4fbc1596b304f72ddc9418` |
| `WRITING_RULES.md` | `14588033e3293c3a7fcbb200f7b1716729042292821bf57387461c219bd9b92a` |
| `template-present-notes.html` | `0ff5afd7693fb17c675c68d6ef2e9889c7eeeec4264ef4a60a860268746a1e78` |
| `template-reading-doc.html` | `3d8e6f061b726299a67bbd5862a51823553e73848c033c265627445060f94e32` |
| `examples/demo-package/DEMO_DECK.html` | `e4dc1f930c807ed2314ee70101ca0af9114ce3120fab6ad9156d2d04d686ac39` |
| `examples/demo-package/demo_story.json` | `b57b381d7a81d974dd10f4e4b4a4b05474ac7cfa9b228d0dd89d74c6fb4f3d51` |
| `examples/pov-package/pov_story.json` | `3dda361aa0c498be806dba645520c443679028a2a1b6404b9fa04d9cdfd1ce2c` |
