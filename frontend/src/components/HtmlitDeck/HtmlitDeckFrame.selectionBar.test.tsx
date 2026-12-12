/**
 * Task 16b: the selection bar in the html-it deck bar (Fill, Border, Duplicate, Bring to front, Send to back, Delete):
 * the frame's half.
 *
 * Contract (task-16b-constraints.md rules 14 and 19; Morgan's decision 2: the bar sits in the html-it deck bar, shown
 * only while something is selected):
 *   - The deck posts `{type:'htmlit:selection', version:1, count, fill, border, canDuplicate, swatches}`. The frame
 *     shows #406's `SelectionBar` (`data-testid="selection-bar"`) only while Edit is on (the deck's `tellrEdit`), the last
 *     selection message of this frame version had `count > 0`, and no typing is in progress (`htmlit:typing`). It is
 *     hidden for a viewer and reset on every new frame version.
 *   - It sits inline in the deck bar row, between the select hint and the `role="toolbar"` group: not absolutely placed
 *     (no `absolute` class, no top or left), unlike #406's stage use (SelectionBar.test.tsx, unchanged).
 *   - Swatches, fill and border come from the message; swatches are kept only when canonical lower-case hex
 *     (`#rrggbb` or `#rrggbbaa`), at most 10. Duplicate is disabled, titled "Charts can't be duplicated.", when
 *     `canDuplicate` is false.
 *   - Each action posts `{type:'htmlit:host-cmd', cmd:'hand', op, value?}` to the deck: Fill a colour or `transparent`
 *     (No fill), Border a colour or `none` (No border), and `duplicate`, `front`, `back`, `delete` with no value. After
 *     Duplicate, Bring to front, Send to back or Delete the frame focuses the deck iframe.
 *
 * GAP RULING (test author): the inline-placement prop's name is not fixed by the constraints, so it is pinned through
 * the frame (where the bar sits and that it carries no absolute position), not by name.
 *
 * SABOTAGE (for the reviewer):
 *   - show the bar with Edit off, while typing, or for a viewer  -> the visibility tests RED.
 *   - keep the bar across a reload                               -> the frame version test RED.
 *   - keep the absolute placement, or put the bar after the toolbar -> the placement test RED.
 *   - pass every swatch through                                   -> the swatch test RED.
 *   - post another shape, or no focus after an action            -> the action tests RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';

const TOPICS = [
  { id: 'big-picture', label: 'One system, one rising rate' },
  { id: 'intro', label: 'From signal to plan' },
];
const INFO = {
  version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3',
  topics: TOPICS,
};
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };
const edit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'edit', value });
const SWATCHES = ['#ff3621', '#1b3139', '#00a972', '#000000', '#ffffff'];
const selection = (over: Record<string, unknown> = {}) => ({
  type: 'htmlit:selection', version: 1, count: 1, fill: null, border: null, canDuplicate: true, swatches: SWATCHES,
  ...over,
});
const hand = (op: string, value?: string) =>
  value === undefined ? { type: 'htmlit:host-cmd', cmd: 'hand', op } : { type: 'htmlit:host-cmd', cmd: 'hand', op, value };

type Props = Partial<React.ComponentProps<typeof HtmlitDeckFrame>> & Record<string, unknown>;

function element(props: Props = {}, info: Record<string, unknown> = INFO) {
  const Frame = HtmlitDeckFrame as unknown as React.ComponentType<Record<string, unknown>>;
  return <Frame sessionId="s1" info={info} onPresent={vi.fn()} {...props} />;
}

function frameOf(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe[data-testid="htmlit-deck-frame"]');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

function fromDeck(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}

function hostState(source: MessageEventSource | null, data: Record<string, unknown> = {}) {
  fromDeck(source, { type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, present: false, builds: false, ...data });
}

const toolbar = () => screen.getByRole('toolbar', { name: 'Deck toolbar' });

function pressEdit() {
  fireEvent.click(within(toolbar()).getByRole('button', { name: 'Edit' }));
}

function mountEditing(props: Props = {}) {
  const view = render(element({ textEditable: true, ...props }));
  const frame = frameOf(view.container);
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  hostState(frame.contentWindow);
  pressEdit();
  expect(post.mock.calls).toEqual([[HIDE, '*'], [edit(true), '*']]);
  hostState(frame.contentWindow, { tellrEdit: true });
  post.mockClear();
  return { ...view, frame, post };
}

const bar = () => screen.queryByTestId('selection-bar');
const button = (testId: string) => screen.getByTestId(testId) as HTMLButtonElement;

/** A full pointer click, as SelectionBar.test.tsx makes it. */
function tap(el: Element) {
  fireEvent.pointerDown(el, { button: 0 });
  fireEvent.mouseDown(el);
  fireEvent.pointerUp(el, { button: 0 });
  fireEvent.mouseUp(el);
  fireEvent.click(el);
}

function openPicker(which: 'fill' | 'border'): HTMLElement {
  tap(button(`selection-${which}`));
  const panel = screen.queryByTestId(`selection-${which}-menu`);
  if (!panel) throw new Error(`the ${which} button opened no picker`);
  return panel;
}

const swatchIds = (panel: HTMLElement) =>
  Array.from(panel.querySelectorAll('[data-testid^="color-swatch-"]')).map((el) => el.getAttribute('data-testid'));

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('when the selection bar shows', () => {
  it('only after a selection message with a count above 0 while Edit is on; a count of 0 hides it', () => {
    const { frame } = mountEditing();
    expect(bar()).toBeNull();
    fromDeck(frame.contentWindow, selection({ count: 0 }));
    expect(bar()).toBeNull();
    fromDeck(frame.contentWindow, selection({ count: 1 }));
    expect(bar()).not.toBeNull();
    fromDeck(frame.contentWindow, selection({ count: 3 }));
    expect(bar()).not.toBeNull();
    fromDeck(frame.contentWindow, selection({ count: 0 }));
    expect(bar()).toBeNull();
  });

  it('Edit off (the deck reports it) hides the bar, and Edit on again shows nothing until a new selection', () => {
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, selection());
    expect(bar()).not.toBeNull();
    hostState(frame.contentWindow, { tellrEdit: false });
    expect(bar()).toBeNull();
    fromDeck(frame.contentWindow, selection({ count: 0 }));
    hostState(frame.contentWindow, { tellrEdit: true });
    expect(bar()).toBeNull();
    fromDeck(frame.contentWindow, selection({ count: 2 }));
    expect(bar()).not.toBeNull();
  });

  it('typing hides the bar, and it shows again when typing ends while something is still selected', () => {
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, selection());
    fromDeck(frame.contentWindow, { type: 'htmlit:typing', version: 1, on: true });
    expect(bar()).toBeNull();
    fromDeck(frame.contentWindow, { type: 'htmlit:typing', version: 1, on: false });
    expect(bar()).not.toBeNull();
  });

  it('a selection posted before Edit is on shows no bar', () => {
    const view = render(element({ textEditable: true }));
    const frame = frameOf(view.container);
    hostState(frame.contentWindow);
    fromDeck(frame.contentWindow, selection());
    expect(bar()).toBeNull();
  });

  it('a viewer (readOnly) never sees the bar, even when the deck reports Edit on and a selection', () => {
    const view = render(element({ textEditable: true, readOnly: true }));
    const frame = frameOf(view.container);
    hostState(frame.contentWindow, { tellrEdit: true });
    fromDeck(frame.contentWindow, selection());
    expect(bar()).toBeNull();
  });

  it('a new frame version (a reload) resets it: the new deck must post its own selection', () => {
    const { frame, container, rerender } = mountEditing();
    fromDeck(frame.contentWindow, selection());
    expect(bar()).not.toBeNull();
    rerender(element({ textEditable: true }, { ...INFO, version: 9 }));
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(bar()).toBeNull();
    hostState(next.contentWindow, { tellrEdit: true });
    expect(bar()).toBeNull();
    fromDeck(frame.contentWindow, selection());
    expect(bar()).toBeNull();
  });

  it.each([
    ['version 2', selection({ version: 2 })],
    ['a count that is not a number', selection({ count: '1' })],
  ])('ignores a selection message with %s', (_label, data) => {
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, data);
    expect(bar()).toBeNull();
  });

  it('ignores a selection from another window or from the page itself', () => {
    mountEditing();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    fromDeck(other.contentWindow, selection());
    fromDeck(window, selection());
    expect(bar()).toBeNull();
  });
});

describe('where the bar sits and what it shows', () => {
  it('inline in the deck bar row, before the toolbar group and after the select hint, with no absolute placement', () => {
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, { type: 'htmlit:select-limit', version: 1 });
    fromDeck(frame.contentWindow, selection());
    const shown = bar()!;
    const row = toolbar().parentElement!;
    expect(row.contains(shown)).toBe(true);
    expect(toolbar().contains(shown)).toBe(false);
    expect(shown.compareDocumentPosition(toolbar()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const hint = screen.getByTestId('htmlit-select-hint');
    expect(hint.compareDocumentPosition(shown) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(shown.classList.contains('absolute')).toBe(false);
    expect(shown.style.position).not.toBe('absolute');
    expect(shown.style.top).toBe('');
    expect(shown.style.left).toBe('');
    expect(screen.getByTestId('htmlit-deck').contains(shown)).toBe(true);
  });

  it("#406's six buttons with their names, and Duplicate disabled and titled when the selection holds a chart", () => {
    const { frame, post } = mountEditing();
    fromDeck(frame.contentWindow, selection({ canDuplicate: false }));
    const ids = Array.from(bar()!.querySelectorAll('button')).map((b) => b.getAttribute('data-testid'));
    expect(ids).toEqual(['selection-fill', 'selection-border', 'selection-duplicate', 'selection-front',
      'selection-back', 'selection-delete']);
    expect(button('selection-duplicate')).toBeDisabled();
    expect(button('selection-duplicate')).toHaveAttribute('title', "Charts can't be duplicated.");
    tap(button('selection-duplicate'));
    expect(post).not.toHaveBeenCalled();
    fromDeck(frame.contentWindow, selection({ canDuplicate: true }));
    expect(button('selection-duplicate')).toBeEnabled();
    expect(button('selection-duplicate')).toHaveAttribute('title', 'Duplicate');
  });

  it('keeps only canonical lower-case hex swatches, at most 10, in order', () => {
    const { frame } = mountEditing();
    const given = ['#ff3621', 'red', '#FFF000', '#1b313980', 'rgb(0, 0, 0)', '#abc', '#00a972', 'var(--x)',
      '#123456', '#234567', '#345678', '#456789', '#56789a', '#6789ab', '#789abc', '#89abcd'];
    fromDeck(frame.contentWindow, selection({ swatches: given }));
    const panel = openPicker('fill');
    expect(swatchIds(panel)).toEqual(['#ff3621', '#1b313980', '#00a972', '#123456', '#234567', '#345678', '#456789',
      '#56789a', '#6789ab', '#789abc'].map((h) => `color-swatch-${h.slice(1)}`));
  });

  it("the pickers show the selection's fill and border from the message", () => {
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, selection({ fill: '#ff3621', border: '#1b3139' }));
    const fill = openPicker('fill');
    expect((fill.querySelector('[data-testid="color-hex-input"]') as HTMLInputElement).value).toBe('FF3621');
    const border = openPicker('border');
    expect((border.querySelector('[data-testid="color-hex-input"]') as HTMLInputElement).value).toBe('1B3139');
  });
});

describe('each action posts one hand command to the deck', () => {
  it('Fill: a swatch posts its colour, No fill posts transparent', () => {
    const { frame, post } = mountEditing();
    fromDeck(frame.contentWindow, selection());
    const panel = openPicker('fill');
    tap(panel.querySelector('[data-testid="color-swatch-ff3621"]')!);
    tap(screen.getByTestId('selection-no-fill'));
    expect(post.mock.calls).toEqual([[hand('fill', '#ff3621'), '*'], [hand('fill', 'transparent'), '*']]);
  });

  it('Border: a swatch posts its colour, No border posts none', () => {
    const { frame, post } = mountEditing();
    fromDeck(frame.contentWindow, selection());
    const panel = openPicker('border');
    tap(panel.querySelector('[data-testid="color-swatch-1b3139"]')!);
    tap(screen.getByTestId('selection-no-border'));
    expect(post.mock.calls).toEqual([[hand('border', '#1b3139'), '*'], [hand('border', 'none'), '*']]);
  });

  it.each([
    ['selection-duplicate', 'duplicate'],
    ['selection-front', 'front'],
    ['selection-back', 'back'],
    ['selection-delete', 'delete'],
  ])('%s posts {cmd: hand, op: %s} with no value, and the deck frame takes the focus', (testId, op) => {
    const { frame, post } = mountEditing();
    fromDeck(frame.contentWindow, selection());
    const focus = vi.spyOn(frame, 'focus');
    const windowFocus = vi.spyOn(frame.contentWindow!, 'focus');
    tap(button(testId));
    expect(post.mock.calls).toEqual([[hand(op), '*']]);
    // the iframe element focused, or its window: either way the deck keeps the keys
    expect(focus.mock.calls.length + windowFocus.mock.calls.length > 0 || document.activeElement === frame).toBe(true);
  });
});
