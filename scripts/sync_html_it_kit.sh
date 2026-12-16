#!/usr/bin/env bash
# Refresh the vendored html-it kit that builds html-it decks in Tellr (src/services/htmlit_deck.py).
#
# Usage: scripts/sync_html_it_kit.sh <html-it plugin or repo root>
#   The root holds skills/html-it/, for example the installed fe-html-it plugin release in
#   ~/.claude/plugins/cache/fe-vibe/fe-html-it/<version>, or a clone of the html-it repository.
#
# Copies html-it's builders, templates and story guide into src/vendor/html_it/, applies Tellr's
# local patches (scripts/html_it_kit_patches/, README there), and rewrites PROVENANCE.md with the
# source version and a SHA-256 per file, taken after the patches (tests/unit/test_htmlit_deck.py
# checks them). Never edit the vendored files by hand: change html-it or a patch, then run this
# again. Other host apps use the same pattern.
set -euo pipefail

SRC="${1:?usage: scripts/sync_html_it_kit.sh <html-it plugin or repo root>}"
RES="$SRC/skills/html-it/resources"
[ -f "$RES/build_demo_deck.py" ] || { echo "no skills/html-it/resources/build_demo_deck.py under $SRC" >&2; exit 1; }

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$REPO_ROOT/src/vendor/html_it"

# Exactly what the builders read, plus the story guide and schema the story writer is given.
FILES=(
  build_demo_deck.py
  build_demo_runbook.py
  prose_lint.py
  banned-words.txt
  positioning_data.json
  demo_story.schema.json
  DEMO_PACKAGE.md
  WRITING_RULES.md
  template-present-notes.html
  template-reading-doc.html
  examples/demo-package/DEMO_DECK.html
  examples/demo-package/demo_story.json
  examples/pov-package/pov_story.json
)

rm -rf "$DEST"
mkdir -p "$DEST/examples/demo-package" "$DEST/examples/pov-package"
for f in "${FILES[@]}"; do
  cp "$RES/$f" "$DEST/$f"
done
# The general-purpose structure tests' reference. Not a kit file (no checksum, never shipped): scrubbed below by the
# same patches, then moved out of the kit.
cp "$RES/template-present-deck.html" "$DEST/template-present-deck.html"

# Tellr's local patches, in order, before PROVENANCE.md so it records the patched checksums.
# Each fails loudly when html-it's passage changed; delete a patch once html-it ships it.
PATCHES=(host_toolbar.py present_via_host.py presenter_link.py presenter_line_edit.py single_file_presenter.py single_file_present_open.py host_nav.py builds_toggle.py presenter_builds.py text_edit.py box_layout.py edit_state.py reading_doc_print.py platform_docs.py builds_level.py general_docstring.py topic_kinds.py scrub_internal.py)
for p in "${PATCHES[@]}"; do
  python3 -I "$REPO_ROOT/scripts/html_it_kit_patches/$p" "$DEST"
done
mkdir -p "$REPO_ROOT/tests/unit/fixtures/htmlit_general"
mv -f "$DEST/template-present-deck.html" "$REPO_ROOT/tests/unit/fixtures/htmlit_general/template-present-deck.html"

VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$SRC/.claude-plugin/plugin.json" 2>/dev/null || echo unknown)"
COMMIT="$(git -C "$SRC" rev-parse HEAD 2>/dev/null || echo "none (plugin release)")"

{
  echo "# Vendored html-it kit"
  echo
  echo "These files build an html-it deck, its presenter view, and its talk-track runbook inside Tellr"
  echo "(\`src/services/htmlit_deck.py\`). They are copied from html-it unchanged, except for Tellr's local"
  echo "patches in \`scripts/html_it_kit_patches/\` (${PATCHES[*]}), which"
  echo "change \`examples/demo-package/DEMO_DECK.html\`, \`template-present-notes.html\`, \`template-reading-doc.html\` and \`build_demo_deck.py\`. The last, \`scrub_internal.py\`, also makes"
  echo "\`positioning_data.json\` an illustrative example pack and removes internal references from the other files."
  echo "html-it's \`template-present-deck.html\` is copied, scrubbed by the same patches, and moved to"
  echo "\`tests/unit/fixtures/htmlit_general/\` as the structure tests' reference. It is not shipped and has no checksum here."
  echo "The checksums below are taken after the patches. Do not edit these files here: change html-it or a patch, then run"
  echo "\`scripts/sync_html_it_kit.sh <html-it root>\`."
  echo
  echo "| | |"
  echo "|---|---|"
  echo "| Source | fe-html-it plugin, skills/html-it/resources |"
  echo "| Version | $VERSION |"
  echo "| Commit | $COMMIT |"
  echo "| Synced | $(date -u +%Y-%m-%d) |"
  echo
  echo "## Files"
  echo
  echo "| File | SHA-256 |"
  echo "|---|---|"
  for f in "${FILES[@]}"; do
    echo "| \`$f\` | \`$(shasum -a 256 "$DEST/$f" | awk '{print $1}')\` |"
  done
} > "$DEST/PROVENANCE.md"

echo "Synced html-it $VERSION into $DEST"
