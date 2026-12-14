# Vendored html-it kit

These files build an html-it deck, its presenter view, and its talk-track runbook inside Tellr
(`src/services/htmlit_deck.py`). They are copied from html-it unchanged, except for Tellr's local
patches in `scripts/html_it_kit_patches/` (host_toolbar.py present_via_host.py presenter_link.py presenter_line_edit.py single_file_presenter.py single_file_present_open.py host_nav.py builds_toggle.py presenter_builds.py text_edit.py box_layout.py edit_state.py reading_doc_print.py platform_docs.py builds_level.py), which
change `examples/demo-package/DEMO_DECK.html`, `template-present-notes.html`, `template-reading-doc.html` and `build_demo_deck.py`. The checksums below are
taken after the patches. Do not edit these files here: change html-it or a patch, then run
`scripts/sync_html_it_kit.sh <html-it root>`.

| | |
|---|---|
| Source | fe-html-it plugin, skills/html-it/resources |
| Version | 0.5.3 |
| Commit | 32c31cfc36f96158d5190cb2afa91ee81c557dfa |
| Synced | 2026-12-14 |

## Files

| File | SHA-256 |
|---|---|
| `build_demo_deck.py` | `478915fe5a612480aa051d4dbcd64c0e57a4805b22e94e14e2aeef799a78891a` |
| `build_demo_runbook.py` | `7b8adea8fe0a26d5eaa49e8f486dbff2e14919725887c756ca2abb8301894fd9` |
| `prose_lint.py` | `2b892fdbd3e6504e0143d5b60d5ba7432b8c453dc9311d54bd798a898f18eab3` |
| `banned-words.txt` | `a4d73bdd76e92ece6db4b7b264c8a33d0098daa87da82dd4591f43f40a746b2b` |
| `positioning_data.json` | `ced616696d8d592620f02e2f83a6a61d99547a4a723eafad7259804c10c538a7` |
| `demo_story.schema.json` | `47ed30284575c2901182047ee193705bf0bef6b06a7ca2291626cc609d24e569` |
| `DEMO_PACKAGE.md` | `18b11199a05e451ea2e9d4e67e4d7f34e47199c902b7216ea036e06974371861` |
| `template-present-notes.html` | `87dc804cfffc5a2b47f9bea3619702be41e2ab6e7236d769aa9a1990bd0ac14d` |
| `template-reading-doc.html` | `88403eb70082bbb274d464eb286662eeca4554dd9fd5f079187945c210af8b47` |
| `examples/demo-package/DEMO_DECK.html` | `38f0ece16acbc82ec979996bc5a3f074061880679d377c9efd6076ca53875f06` |
| `examples/demo-package/demo_story.json` | `236f248460cddc06d70b236f1b97feb5853ef849eb96256ffc90baf41227fdba` |
| `examples/pov-package/pov_story.json` | `7d334f616b2741a3e9ba1a136956feb5d5368ce7265b3de04a6828fa06bb1c48` |
