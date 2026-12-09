/**
 * True when focus is somewhere that consumes arrow keys, so paging must not fire.
 * Checked on the active element rather than relying on stopPropagation, so any
 * typing target in the parent document is covered automatically.
 *
 * Shadow roots: if a shadow host is focused, document.activeElement is the host
 * element, not the inner shadow element. For this app there are no shadow-DOM inputs
 * in the viewer, so this is a non-issue — a shadow host is not a typing target.
 *
 * Iframes: keydown inside the slide iframe fires in the iframe's own browsing
 * context and never reaches this parent window listener, and in the parent
 * document.activeElement is then the <iframe> element itself, so this check never
 * sees typing in the slide. The stage handles the frame itself (SlideStage.tsx, and
 * docs/technical/slide-viewer.md "In-place text editing"):
 *   - The read-only stage's iframe has pointer-events: none, and every stage iframe
 *     has tabIndex={-1}, so neither a click nor a Tab can put focus in a frame with
 *     no bridge. The ribbon's preview iframes do the same.
 *   - The editable stage's iframe takes pointer input, so a click can open a text
 *     box and focus moves into the frame. Its edit bridge forwards keys
 *     (tellr:edit-key) and wheel (tellr:edit-wheel) while no box is open, and the
 *     stage pages from them with this handler's key map; while a box is open nothing
 *     is forwarded, so typing never pages.
 *   - The stage root (tabIndex={-1}) takes focus after Escape closes a box and when
 *     editing is switched off while the frame holds focus, so this handler pages
 *     again at once.
 *
 * Shared by SlideViewer's window key listener and SlideStage's root key handler (C19): a plain
 * function exported from a component module would trip react-refresh/only-export-components.
 */
export function isTypingTarget(el: Element | null): boolean {
  if (!el) return false;
  const node = el as HTMLElement;
  if (node.isContentEditable) return true;
  const tag = node.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
}
