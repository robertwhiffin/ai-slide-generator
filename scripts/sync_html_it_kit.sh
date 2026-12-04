#!/usr/bin/env bash
# Refresh the vendored html-it kit that builds html-it decks in Tellr (src/services/htmlit_deck.py).
#
# Usage: scripts/sync_html_it_kit.sh <html-it plugin or repo root>
#   The root holds skills/html-it/, for example the installed fe-html-it plugin release in
#   ~/.claude/plugins/cache/fe-vibe/fe-html-it/<version>, or a clone of the html-it repository.
#
# Copies html-it's builders, templates and story guide unchanged into src/vendor/html_it/, and
# rewrites PROVENANCE.md with the source version and a SHA-256 per file
# (tests/unit/test_htmlit_deck.py checks them). Never edit the vendored files by hand:
# change html-it, then run this again. Same pattern as Enrich's scripts/sync_html_it_kit.sh.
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

VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$SRC/.claude-plugin/plugin.json" 2>/dev/null || echo unknown)"
COMMIT="$(git -C "$SRC" rev-parse HEAD 2>/dev/null || echo "none (plugin release)")"

{
  echo "# Vendored html-it kit"
  echo
  echo "These files build an html-it deck, its presenter view, and its talk-track runbook inside Tellr"
  echo "(\`src/services/htmlit_deck.py\`). They are copied from html-it unchanged. Do not edit them here:"
  echo "change html-it, then run \`scripts/sync_html_it_kit.sh <html-it root>\`."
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
