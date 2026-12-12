/**
 * Task 16c: the Add text box and Add box buttons in the html-it deck bar, and a typed commit inside an added element:
 * the frame's half.
 *
 * Contract (task-16c-constraints.md rules 13 and 14; the brief's Task 16c rule 1, approved by Morgan):
 *   - Two buttons in the html-it deck bar, as #406's stage toolbar has them (SlideViewer.tsx `stage-add-text` and
 *     `stage-add-box`): `data-testid` `htmlit-add-text` and `htmlit-add-box`, `aria-label` "Add text box" and "Add
 *     box" as the accessible name with no visible text (rule 13a, after review I-2), title tooltips "Add a text box to this slide" and "Add a box to this slide", lucide icons
 *     `Type` and `Square`. Text box first, then box.
 *   - They sit in the deck bar row after the select hint and before the selection bar slot, outside the
 *     `role="toolbar"` group.
 *   - Shown only while Edit is on (the deck's `tellrEdit`) and never for a viewer; disabled while typing
 *     (`htmlit:typing`).
 *   - A click posts `{type:'htmlit:host-cmd', cmd:'hand', op:'add-text'|'add-box'}` to the deck, then focuses the deck
 *     iframe (so an arrow nudges the new element, #406 U11).
 *   - The deck's `htmlit:hand-edit` for an Add, or for a typed commit inside an added element (`layout: []`, one added
 *     item with its `before`), is saved through `api.saveHtmlitHand` and put back on a refusal exactly as 16b's.
 *
 * GAP RULINGS (test author):
 *   - "Title tooltips" is pinned as the `title` attribute (the deck bar's own buttons carry theirs that way); #406's
 *     stage wraps its buttons in a Tooltip component instead.
 *   - The 36 px deck bar row height is not pinned here (jsdom has no layout); 16b's reviewer checked it in a real
 *     render and should do the same for these buttons.
 *   - The rule 14 tests (saving the hand edits) pass on 16b's frame as it stands, as rule 14 expects.
 *
 * SABOTAGE (for the reviewer):
 *   - show the buttons with Edit off, or for a viewer             -> the visibility tests RED.
 *   - put them in the toolbar group, or after the selection bar  -> the placement test RED.
 *   - leave them enabled while typing                            -> the typing test RED.
 *   - post another op, or no focus                               -> the click tests RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitHand = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      saveHtmlitHand: (...args: unknown[]) => saveHtmlitHand(...args),
    },
  };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { ApiError } from '../../services/api';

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
const hand = (op: string) => ({ type: 'htmlit:host-cmd', cmd: 'hand', op });
const selection = (count = 1) => ({
  type: 'htmlit:selection', version: 1, count, fill: null, border: null, canDuplicate: true,
  swatches: ['#ff3621', '#000000', '#ffffff'],
});
const typing = (on: boolean) => ({ type: 'htmlit:typing', version: 1, on });

const TEXT_LAYOUT = { position: 'absolute', left: '479px', top: '350px', width: '400px', height: '64px' };
/** An Add text box: its place and its entry, both new. */
const ADD_TEXT = {
  type: 'htmlit:hand-edit', version: 1,
  layout: [{ id: 'intro/h1', before: null, styles: TEXT_LAYOUT }],
  added: [{ id: 'intro/h1', before: null, entry: { kind: 'text', text: 'Text' } }],
  deleted: [],
};
/** A typed commit inside that text box: its entry alone, with the entry before typing. */
const TYPED = {
  type: 'htmlit:hand-edit', version: 1, layout: [],
  added: [{ id: 'intro/h1', before: { kind: 'text', text: 'Text' }, entry: { kind: 'text', text: 'Text for Q3' } }],
  deleted: [],
};
/** A typed commit inside a copy part: the copy's entry, its texts changed. */
const COPY = { kind: 'copy', of: 'intro/1.0.0.0.0.1', tag: 'div', texts: { '0': 'Cause in minutes' }, hidden: [] };
const TYPED_COPY = {
  type: 'htmlit:hand-edit', version: 1, layout: [],
  added: [{ id: 'intro/h2', before: COPY, entry: { ...COPY, texts: { '0': 'Cause in seconds' } } }],
  deleted: [],
};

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

const addText = () => screen.queryByTestId('htmlit-add-text') as HTMLButtonElement | null;
const addBox = () => screen.queryByTestId('htmlit-add-box') as HTMLButtonElement | null;

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
  });
}

beforeEach(() => {
  saveHtmlitHand.mockReset();
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the Add text box and Add box buttons', () => {
  it("carry #406's test ids, labels, titles and icons, text box first", () => {
    mountEditing();
    const text = addText()!;
    const box = addBox()!;
    expect(text).not.toBeNull();
    expect(box).not.toBeNull();
    for (const [button, label, title, icon] of [
      [text, 'Add text box', 'Add a text box to this slide', 'lucide-type'],
      [box, 'Add box', 'Add a box to this slide', 'lucide-square'],
    ] as const) {
      expect(button.tagName).toBe('BUTTON');
      expect(button.getAttribute('type')).toBe('button');
      // Rule 13a (review I-2): icon-only, so the label is the accessible name and nothing shows as text.
      expect(button.getAttribute('aria-label')).toBe(label);
      expect(button.textContent?.trim()).toBe('');
      expect(button.querySelectorAll('svg')).toHaveLength(1);
      expect(button.getAttribute('title')).toBe(title);
      const svg = button.querySelector('svg');
      expect(svg).not.toBeNull();
      expect(svg!.getAttribute('class') ?? '').toMatch(new RegExp(`\\b${icon}\\b`));
      expect(button.disabled).toBe(false);
    }
    expect(text.compareDocumentPosition(box) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add text box' })).toBe(text);
    expect(screen.getByRole('button', { name: 'Add box' })).toBe(box);
  });

  it('sit in the deck bar row after the select hint, before the selection bar, outside the toolbar group', () => {
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, { type: 'htmlit:select-limit', version: 1 });
    fromDeck(frame.contentWindow, selection());
    const row = toolbar().parentElement!;
    const hint = screen.getByTestId('htmlit-select-hint');
    const bar = screen.getByTestId('selection-bar');
    for (const button of [addText()!, addBox()!]) {
      expect(row.contains(button)).toBe(true);
      expect(toolbar().contains(button)).toBe(false);
      expect(bar.contains(button)).toBe(false);
      expect(hint.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(button.compareDocumentPosition(bar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(button.compareDocumentPosition(toolbar()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    // the toolbar group's own buttons are unchanged
    expect(within(toolbar()).getAllByRole('button').map((b) => b.textContent?.trim())).toEqual([
      'Theme', 'Notes', 'Fit', 'Edit',
    ]);
  });

  it('show with or without a selection while Edit is on', () => {
    const { frame } = mountEditing();
    expect(addText()).not.toBeNull();
    fromDeck(frame.contentWindow, selection(2));
    expect(addText()).not.toBeNull();
    fromDeck(frame.contentWindow, selection(0));
    expect(addText()).not.toBeNull();
    expect(addBox()).not.toBeNull();
  });
});

describe('when the buttons show', () => {
  it('not before Edit is on, and not once the deck reports Edit off', () => {
    const view = render(element({ textEditable: true }));
    const frame = frameOf(view.container);
    hostState(frame.contentWindow);
    expect(addText()).toBeNull();
    expect(addBox()).toBeNull();
    hostState(frame.contentWindow, { tellrEdit: true });
    expect(addText()).not.toBeNull();
    hostState(frame.contentWindow, { tellrEdit: false });
    expect(addText()).toBeNull();
    expect(addBox()).toBeNull();
  });

  it('never for a viewer, even when the deck reports Edit on', () => {
    const view = render(element({ textEditable: true, readOnly: true }));
    const frame = frameOf(view.container);
    hostState(frame.contentWindow, { tellrEdit: true });
    fromDeck(frame.contentWindow, selection());
    expect(addText()).toBeNull();
    expect(addBox()).toBeNull();
  });

  it('disabled while someone types, and enabled again when the typing ends', () => {
    const { frame, post } = mountEditing();
    expect(addText()).not.toBeNull();
    fromDeck(frame.contentWindow, typing(true));
    expect(addText()!.disabled).toBe(true);
    expect(addBox()!.disabled).toBe(true);
    fireEvent.click(addText()!);
    fireEvent.click(addBox()!);
    expect(post).not.toHaveBeenCalled();
    fromDeck(frame.contentWindow, typing(false));
    expect(addText()!.disabled).toBe(false);
    expect(addBox()!.disabled).toBe(false);
  });
});

describe('a click posts one hand command and hands the keys to the deck', () => {
  it.each([
    ['htmlit-add-text', 'add-text'],
    ['htmlit-add-box', 'add-box'],
  ])('%s posts {cmd: hand, op: %s} and the deck frame takes the focus', (testId, op) => {
    const { frame, post } = mountEditing();
    const focus = vi.spyOn(frame, 'focus');
    const windowFocus = vi.spyOn(frame.contentWindow!, 'focus');
    fireEvent.click(screen.getByTestId(testId));
    expect(post.mock.calls).toEqual([[hand(op), '*']]);
    // the iframe element focused, or its window: either way an arrow nudges the new element
    expect(focus.mock.calls.length + windowFocus.mock.calls.length > 0 || document.activeElement === frame).toBe(true);
  });

  it('posts the same command with a selection showing', () => {
    const { frame, post } = mountEditing();
    fromDeck(frame.contentWindow, selection(3));
    fireEvent.click(addBox()!);
    expect(post.mock.calls).toEqual([[hand('add-box'), '*']]);
  });
});

describe("the deck's hand edits for an Add and a typed commit are saved as 16b's", () => {
  it('an Add text box is one save of its place and its entry', async () => {
    saveHtmlitHand.mockResolvedValue({
      layout: [{ id: 'intro/h1', styles: TEXT_LAYOUT }], added: [{ id: 'intro/h1', entry: { kind: 'text', text: 'Text' } }],
      deleted: [], version: 4,
    });
    const onVersion = vi.fn();
    const { frame } = mountEditing({ onVersion });
    fromDeck(frame.contentWindow, ADD_TEXT);
    await flush();
    expect(saveHtmlitHand.mock.calls).toEqual([['s1', {
      layout: [{ id: 'intro/h1', styles: TEXT_LAYOUT }],
      added: [{ id: 'intro/h1', entry: { kind: 'text', text: 'Text' } }],
      deleted: [],
    }, 3]]);
    expect(onVersion).toHaveBeenCalledWith(4);
  });

  it.each([
    ['a text box', TYPED],
    ['a copy part', TYPED_COPY],
  ])('a typed commit inside %s, posted while the typing is still on, saves its entry alone', async (_label, data) => {
    saveHtmlitHand.mockResolvedValue({ layout: [], added: [], deleted: [], version: 4 });
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onVersion });
    fromDeck(frame.contentWindow, typing(true));
    fromDeck(frame.contentWindow, data);
    fromDeck(frame.contentWindow, typing(false));
    await flush();
    const item = (data.added as Array<{ id: string; entry: unknown }>)[0];
    expect(saveHtmlitHand.mock.calls).toEqual([['s1', { layout: [], added: [{ id: item.id, entry: item.entry }], deleted: [] }, 3]]);
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(post).not.toHaveBeenCalled();
  });

  it.each([[409], [423], [400]])('a %i on a typed commit puts the entry from before the typing back', async (status) => {
    saveHtmlitHand.mockRejectedValue(new ApiError(status, 'Refused.'));
    const { frame, post } = mountEditing({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, TYPED);
    await flush();
    expect(post.mock.calls).toEqual([
      [{ type: 'htmlit:host-cmd', cmd: 'added', id: 'intro/h1', entry: { kind: 'text', text: 'Text' } }, '*'],
    ]);
  });
});
