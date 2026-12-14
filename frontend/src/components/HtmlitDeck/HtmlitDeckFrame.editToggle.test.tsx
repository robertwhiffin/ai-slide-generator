/**
 * Task 12b: an Edit on/off toggle in the html-it deck bar, off by default (Morgan, 2026-12-11), so the deck's own
 * interactions (inspect cards, simulate and compare controls, the click that advances) work in the editor.
 *
 * Contract (TASK-12b-edit-toggle.md rules 1-8; task-12b-constraints.md "Frame side", items 4-12):
 *   - State. `editWant` (the person's Edit choice) is false at mount and on every new frame version. `DeckState.edit`
 *     comes from host-state `tellrEdit` when it is a boolean, else it is kept; html-it's own `edit` field is not it.
 *   - What is asked of the deck: `editOn = textEditable && editWant && !deck.builds`. After that frame version's first
 *     host-state, and on every later change, the frame posts `{type:'htmlit:host-cmd', cmd:'edit', value: editOn}` to
 *     the frame's window with target '*'. It never posts `text-edit` or `layout-edit`. A frame whose Edit is never
 *     pressed posts no edit command at all.
 *   - The button: label and accessible name `Edit`, a lucide Pencil icon, `aria-pressed` from the deck's report (not
 *     the click), title `Type on the slides and move their boxes`. Toolbar order: Theme, Notes, Fit, Builds (when
 *     shown), Edit, then the Look select. Only when `!readOnly`; disabled when `!textEditable` (a chat turn); never
 *     disabled because of Builds.
 *   - Pressing Edit when wanted: off. When not wanted: if the deck has builds on, post `{cmd:'builds', value:false}` at
 *     once (and, outside Present, the person's Builds choice becomes off); then Edit is wanted, and `edit:true` follows
 *     once the deck reports builds off.
 *   - Pressing Builds to on while Edit is wanted: Edit is no longer wanted; if `edit` was sent true, post
 *     `{cmd:'edit', value:false}` BEFORE `{cmd:'builds', value:true}`. Task 2b's Builds click is otherwise unchanged.
 *   - A host-state whose `builds` turns from false to true (the presenter's Builds, Present opening) turns Edit off.
 *   - Present opening: Edit off, and if `edit` was sent true, `edit:false` before Task 2b's `builds:true`. Closing
 *     restores builds per Task 2b and leaves Edit off.
 *   - A chat turn (`textEditable` false) turns Edit off; it stays off after the turn.
 *   - `mayEdit` stays `textEditable && !readOnly`: the commit the deck posts as Edit turns off is still saved. The
 *     drawer and the Look select do not depend on Edit.
 *
 * Harness: the frame rendered bare (no providers); `api.saveHtmlitText` is mocked (the rest of the api module is real).
 * Deck messages are dispatched on `window` with the frame's `contentWindow` as their source, as the other frame tests do.
 * Every posting check compares the exact list of posted messages, in order.
 *
 * SABOTAGE (for the reviewer):
 *   - keep `editOn = textEditable && !deck.builds`                    -> "never pressed posts no edit" RED.
 *   - keep posting text-edit / layout-edit                            -> every exact-list test RED.
 *   - aria-pressed from the click, or from html-it's own `edit`       -> "the pressed state follows tellrEdit" RED.
 *   - keep editWant across a new version                               -> "a new frame starts with Edit off" RED.
 *   - post builds:true before edit:false (Builds or Present)          -> the order checks RED.
 *   - always post edit:false on Builds, even when none was sent       -> "not yet sent" RED.
 *   - no `wantBuilds = false` on an Edit press outside Present        -> "closing Present puts back builds off" RED.
 *   - set wantBuilds on an Edit press during Present                   -> "during Present" RED.
 *   - act on every builds:true report, not only false-to-true          -> "a stale report" RED.
 *   - Edit back on after a turn, or after builds go off again          -> the turn and builds tests RED.
 *   - disable Edit while Builds is on, or Builds while Edit is on      -> "neither button is disabled" RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitText = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return { ...actual, api: { ...actual.api, saveHtmlitText: (...args: unknown[]) => saveHtmlitText(...args) } };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };
const edit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'edit', value });
const builds = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'builds', value });
const TITLE = 'Type on the slides and move their boxes';
const TEXT = {
  type: 'htmlit:text-edit', version: 1, id: 'title/0.1.0', old: 'to a plan', before: 'to a plan', text: 'to a plan, today',
};

type Props = Partial<React.ComponentProps<typeof HtmlitDeckFrame>> & Record<string, unknown>;
type Post = ReturnType<typeof vi.spyOn>;

function element(props: Props = {}, info: Record<string, unknown> = INFO) {
  const Frame = HtmlitDeckFrame as unknown as React.ComponentType<Record<string, unknown>>;
  return <Frame sessionId="s1" info={info} onPresent={vi.fn()} {...props} />;
}

function frameOf(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe[data-testid="htmlit-deck-frame"]');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

function mount(props: Props = {}) {
  const view = render(element(props));
  const frame = frameOf(view.container);
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  return { ...view, frame, post };
}

function fromDeck(source: MessageEventSource | null, data: unknown) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}

function hostState(source: MessageEventSource | null, data: Record<string, unknown> = {}) {
  fromDeck(source, {
    type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, edit: false, present: false, builds: false,
    ...data,
  });
}

function hostBuilds(source: MessageEventSource | null, has = true) {
  fromDeck(source, { type: 'htmlit:host-builds', version: 1, has });
}

function bar() {
  return screen.getByRole('toolbar', { name: 'Deck toolbar' });
}

function editButton(): HTMLButtonElement {
  return within(bar()).getByRole('button', { name: 'Edit' }) as HTMLButtonElement;
}

function queryEdit() {
  return within(bar()).queryByRole('button', { name: /edit/i });
}

function buildsButton(): HTMLButtonElement {
  return within(bar()).getByRole('button', { name: /^Builds (on|off)$/ }) as HTMLButtonElement;
}

function pressed(button: HTMLElement) {
  return button.getAttribute('aria-pressed');
}

/** The toolbar group's controls in order: each button's text, and each select's aria-label (Task 17b: two selects). */
function controls() {
  return [...bar().children].map((el) =>
    el.tagName === 'SELECT' ? el.getAttribute('aria-label') : (el.textContent ?? '').trim(),
  );
}

function calls(post: Post) {
  return post.mock.calls;
}

/** Every editing command posted: the new `edit`, and the two Tasks 8 and 9 sent (which the frame no longer sends). */
function editingPosts(post: Post) {
  return post.mock.calls.filter((c) => ['edit', 'text-edit', 'layout-edit'].includes((c[0] as { cmd?: string })?.cmd ?? ''));
}

/** An editor's frame after the deck's first report (builds off), with the posts so far cleared. */
function mountPrimed(props: Props = {}, { hasBuilds = false } = {}) {
  const mounted = mount({ textEditable: true, ...props });
  if (hasBuilds) hostBuilds(mounted.frame.contentWindow);
  hostState(mounted.frame.contentWindow);
  expect(calls(mounted.post)).toEqual([[HIDE, '*']]);
  mounted.post.mockClear();
  return mounted;
}

/** An editor's frame with Edit on: pressed, sent, and reported by the deck. */
function mountEditing(props: Props = {}, options = {}) {
  const mounted = mountPrimed(props, options);
  fireEvent.click(editButton());
  expect(calls(mounted.post)).toEqual([[edit(true), '*']]);
  hostState(mounted.frame.contentWindow, { tellrEdit: true });
  expect(pressed(editButton())).toBe('true');
  mounted.post.mockClear();
  return mounted;
}

beforeEach(() => {
  saveHtmlitText.mockReset();
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the Edit button', () => {
  it("an editor's bar has Edit after Fit and after Builds, before the Look, unpressed, with its title and a pencil", () => {
    const { frame } = mount({ textEditable: true });
    expect(controls()).toEqual(['Theme', 'Notes', 'Fit', 'Edit', 'Builds', 'Look']);
    hostBuilds(frame.contentWindow);
    expect(controls()).toEqual(['Theme', 'Notes', 'Fit', 'Builds off', 'Edit', 'Builds', 'Look']);
    const button = editButton();
    expect(button.tagName).toBe('BUTTON');
    expect(button.getAttribute('type')).toBe('button');
    expect(button.textContent?.trim()).toBe('Edit');
    expect(button.getAttribute('title')).toBe(TITLE);
    expect(pressed(button)).toBe('false');
    expect(button.disabled).toBe(false);
    const icon = button.querySelector('svg');
    expect(icon).not.toBeNull();
    expect(icon!.getAttribute('class') ?? '').toMatch(/\blucide-pencil\b/);
    expect(icon!.getAttribute('aria-hidden')).toBe('true');
    // the Talk track link stays after the group
    const header = screen.getByTestId('htmlit-deck').firstElementChild as HTMLElement;
    expect([...header.querySelectorAll('button, a')].map((el) => el.textContent?.trim())).toEqual([
      'Theme', 'Notes', 'Fit', 'Builds off', 'Edit', 'Talk track',
    ]);
  });

  it.each([
    ['a viewer', { readOnly: true }],
    ['a viewer even with textEditable', { readOnly: true, textEditable: true }],
  ])('%s has no Edit button, and nothing about editing is posted', (_label, props) => {
    const { frame, post } = mount(props as Props);
    hostBuilds(frame.contentWindow);
    hostState(frame.contentWindow, { tellrEdit: true });
    expect(queryEdit()).toBeNull();
    expect(controls()).toEqual(['Theme', 'Notes', 'Fit', 'Builds off', 'Look: html-it (Databricks)']);
    hostState(frame.contentWindow, { builds: true });
    hostState(frame.contentWindow, { builds: false });
    expect(editingPosts(post)).toEqual([]);
  });

  it('during a chat turn (textEditable false, or not given) Edit shows but is disabled, and a click posts nothing', () => {
    for (const props of [{ textEditable: false }, {}] as Props[]) {
      const { frame, post, rerender, unmount } = mount(props);
      hostState(frame.contentWindow);
      expect(editButton().disabled).toBe(true);
      fireEvent.click(editButton());
      hostState(frame.contentWindow, { theme: 'dark' });
      expect(editingPosts(post)).toEqual([]);
      // the turn ends: Edit is available again, and still off
      rerender(element({ ...props, textEditable: true }));
      expect(editButton().disabled).toBe(false);
      expect(pressed(editButton())).toBe('false');
      expect(editingPosts(post)).toEqual([]);
      unmount();
      document.body.innerHTML = '';
    }
  });

  it("the pressed state follows the deck's tellrEdit report, not the click; html-it's own edit field is not it", () => {
    const { frame, post } = mountPrimed();
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([[edit(true), '*']]);
    expect(pressed(editButton())).toBe('false');
    hostState(frame.contentWindow, { edit: true });
    expect(pressed(editButton())).toBe('false');
    hostState(frame.contentWindow, { tellrEdit: true });
    expect(pressed(editButton())).toBe('true');
    // a report with no tellrEdit, or one that is not a boolean, keeps it
    hostState(frame.contentWindow, { theme: 'dark' });
    hostState(frame.contentWindow, { tellrEdit: 'false' });
    hostState(frame.contentWindow, { tellrEdit: 0 });
    hostState(frame.contentWindow, { tellrEdit: null });
    expect(pressed(editButton())).toBe('true');
    // a report from another window changes nothing
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    hostState(other.contentWindow, { tellrEdit: false });
    hostState(window, { tellrEdit: false });
    expect(pressed(editButton())).toBe('true');
    hostState(frame.contentWindow, { tellrEdit: false, edit: true });
    expect(pressed(editButton())).toBe('false');
    expect(calls(post)).toEqual([[edit(true), '*']]);
  });
});

describe('Edit starts off and the frame sends one edit command', () => {
  it('a frame whose Edit is never pressed posts no editing command, whatever happens', () => {
    const { frame, post, rerender } = mount({ textEditable: true });
    hostBuilds(frame.contentWindow);
    hostState(frame.contentWindow);
    hostState(frame.contentWindow, { builds: true });
    hostState(frame.contentWindow, { builds: false });
    hostState(frame.contentWindow, { present: true, builds: false });
    hostState(frame.contentWindow, { present: true, builds: true });
    hostState(frame.contentWindow, { present: false, builds: true });
    hostState(frame.contentWindow, { present: false, builds: false });
    rerender(element({ textEditable: false }));
    rerender(element({ textEditable: true }));
    hostState(frame.contentWindow, { theme: 'dark', notes: true });
    expect(calls(post)).toEqual([[HIDE, '*'], [builds(true), '*'], [builds(false), '*']]);
    expect(pressed(editButton())).toBe('false');
  });

  it('pressing Edit with builds off posts exactly edit true, once; pressing it again posts edit false', () => {
    const { frame, post } = mountPrimed();
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([[edit(true), '*']]);
    hostState(frame.contentWindow, { tellrEdit: true });
    hostState(frame.contentWindow, { tellrEdit: true, theme: 'dark', notes: true });
    expect(calls(post)).toEqual([[edit(true), '*']]);
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([[edit(true), '*'], [edit(false), '*']]);
    hostState(frame.contentWindow, { tellrEdit: false });
    expect(pressed(editButton())).toBe('false');
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([[edit(true), '*'], [edit(false), '*'], [edit(true), '*']]);
  });

  it('a second press before the deck reports still turns Edit off', () => {
    const { post } = mountPrimed();
    fireEvent.click(editButton());
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([[edit(true), '*'], [edit(false), '*']]);
  });

  it("Edit pressed before the deck's first report posts edit true only once the deck reports", () => {
    const { frame, post } = mount({ textEditable: true });
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([]);
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    hostState(other.contentWindow);
    hostState(window);
    expect(calls(post)).toEqual([]);
    hostState(frame.contentWindow);
    expect(calls(post)).toEqual([[HIDE, '*'], [edit(true), '*']]);
  });

  it('a new frame starts with Edit off and unpressed, and gets no edit command after its first report', () => {
    const { frame, container, rerender } = mountEditing();
    rerender(element({ textEditable: true }, { ...INFO, version: 4 }));
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(pressed(editButton())).toBe('false');
    const nextPost = vi.spyOn(next.contentWindow!, 'postMessage');
    hostState(next.contentWindow);
    expect(calls(nextPost)).toEqual([[HIDE, '*']]);
    // the old frame's report changes nothing for the new one
    hostState(frame.contentWindow, { tellrEdit: true });
    expect(pressed(editButton())).toBe('false');
    fireEvent.click(editButton());
    expect(calls(nextPost)).toEqual([[HIDE, '*'], [edit(true), '*']]);
  });
});

describe('Edit and Builds turn each other off', () => {
  it('pressing Edit while Builds is on posts builds off at once, and edit true once the deck reports builds off', () => {
    const { frame, post } = mountPrimed({}, { hasBuilds: true });
    fireEvent.click(buildsButton());
    hostState(frame.contentWindow, { builds: true });
    expect(calls(post)).toEqual([[builds(true), '*']]);
    post.mockClear();
    expect(editButton().disabled).toBe(false);
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([[builds(false), '*']]);
    // a stale report, still builds on, is not builds turning on: Edit stays wanted
    hostState(frame.contentWindow, { builds: true, theme: 'dark' });
    expect(calls(post)).toEqual([[builds(false), '*']]);
    hostState(frame.contentWindow, { builds: false });
    expect(calls(post)).toEqual([[builds(false), '*'], [edit(true), '*']]);
    hostState(frame.contentWindow, { builds: false, tellrEdit: true });
    expect(pressed(editButton())).toBe('true');
    expect(buildsButton().textContent?.trim()).toBe('Builds off');
    expect(buildsButton().disabled).toBe(false);
    expect(editButton().disabled).toBe(false);
  });

  it("an Edit press that turned builds off is the person's choice: closing Present puts back builds off", () => {
    const { frame, post } = mountPrimed({}, { hasBuilds: true });
    fireEvent.click(buildsButton()); // the person turns Builds on
    hostState(frame.contentWindow, { builds: true });
    fireEvent.click(editButton()); // Edit turns them off again
    hostState(frame.contentWindow, { builds: false });
    hostState(frame.contentWindow, { builds: false, tellrEdit: true });
    post.mockClear();
    hostState(frame.contentWindow, { present: true, builds: false, tellrEdit: true }); // Present opens
    hostState(frame.contentWindow, { present: true, builds: true, tellrEdit: false });
    hostState(frame.contentWindow, { present: false, builds: true }); // Present closes
    expect(calls(post)).toEqual([[edit(false), '*'], [builds(true), '*'], [builds(false), '*']]);
  });

  it('pressing Builds while Edit is on posts edit false, then builds true; Edit stays off when builds go off again', () => {
    const { frame, post } = mountEditing({}, { hasBuilds: true });
    expect(buildsButton().disabled).toBe(false);
    fireEvent.click(buildsButton());
    expect(calls(post)).toEqual([[edit(false), '*'], [builds(true), '*']]);
    hostState(frame.contentWindow, { builds: true, tellrEdit: false });
    expect(calls(post)).toEqual([[edit(false), '*'], [builds(true), '*']]);
    expect(pressed(editButton())).toBe('false');
    expect(pressed(buildsButton())).toBe('true');
    expect(editButton().disabled).toBe(false);
    fireEvent.click(buildsButton());
    hostState(frame.contentWindow, { builds: false });
    expect(calls(post)).toEqual([[edit(false), '*'], [builds(true), '*'], [builds(false), '*']]);
  });

  it("a Builds click while Edit is on is still the person's Builds choice that closing Present puts back", () => {
    const { frame, post } = mountEditing({}, { hasBuilds: true });
    fireEvent.click(buildsButton());
    hostState(frame.contentWindow, { builds: true, tellrEdit: false });
    post.mockClear();
    hostState(frame.contentWindow, { present: true, builds: true }); // Present opens, builds already on
    hostState(frame.contentWindow, { present: true, builds: false }); // the presenter's own toggle
    hostState(frame.contentWindow, { present: false, builds: false }); // Present closes
    expect(calls(post)).toEqual([[builds(true), '*']]);
  });

  it('pressing Builds while Edit is wanted but not yet sent posts only builds', () => {
    const { frame, post } = mount({ textEditable: true });
    hostBuilds(frame.contentWindow);
    fireEvent.click(editButton()); // before the deck's first report: nothing is sent yet
    fireEvent.click(buildsButton());
    expect(calls(post)).toEqual([[builds(true), '*']]);
    hostState(frame.contentWindow, { builds: true });
    hostState(frame.contentWindow, { builds: true, theme: 'dark' });
    expect(calls(post)).toEqual([[builds(true), '*'], [HIDE, '*']]);
  });

  it('builds turning on from the presenter or the deck turns Edit off, and it stays off when builds go off', () => {
    const { frame, post } = mountEditing({}, { hasBuilds: true });
    hostState(frame.contentWindow, { builds: true, tellrEdit: false });
    expect(calls(post)).toEqual([[edit(false), '*']]);
    hostState(frame.contentWindow, { builds: true });
    hostState(frame.contentWindow, { builds: false });
    hostState(frame.contentWindow, { builds: false, theme: 'dark' });
    expect(calls(post)).toEqual([[edit(false), '*']]);
    expect(pressed(editButton())).toBe('false');
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([[edit(false), '*'], [edit(true), '*']]);
  });
});

describe('Present ignores the editor\'s Edit', () => {
  it('opening Present turns Edit off before builds go on; closing restores builds and leaves Edit off', () => {
    const { frame, post } = mountEditing({}, { hasBuilds: true });
    hostState(frame.contentWindow, { present: true, builds: false, tellrEdit: true });
    expect(calls(post)).toEqual([[edit(false), '*'], [builds(true), '*']]);
    hostState(frame.contentWindow, { present: true, builds: true, tellrEdit: false });
    expect(pressed(editButton())).toBe('false');
    hostState(frame.contentWindow, { present: false, builds: true });
    expect(calls(post)).toEqual([[edit(false), '*'], [builds(true), '*'], [builds(false), '*']]);
    hostState(frame.contentWindow, { present: false, builds: false });
    hostState(frame.contentWindow, { present: false, builds: false, theme: 'dark' });
    expect(calls(post)).toEqual([[edit(false), '*'], [builds(true), '*'], [builds(false), '*']]);
    expect(pressed(editButton())).toBe('false');
  });

  it('Present opening while Edit waits for builds off turns Edit off, so closing does not turn it on', () => {
    const { frame, post } = mountPrimed({}, { hasBuilds: true });
    fireEvent.click(buildsButton());
    hostState(frame.contentWindow, { builds: true });
    fireEvent.click(editButton()); // builds off is asked; edit waits for the deck
    post.mockClear();
    hostState(frame.contentWindow, { present: true, builds: true }); // Present opens before the deck applied it
    expect(calls(post)).toEqual([]);
    hostState(frame.contentWindow, { present: false, builds: true }); // closing: the person's choice is now off
    hostState(frame.contentWindow, { present: false, builds: false });
    expect(calls(post)).toEqual([[builds(false), '*']]);
  });

  it("pressing Edit during Present acts on the presented deck but does not change what closing puts back", () => {
    const { frame, post } = mountPrimed({}, { hasBuilds: true });
    fireEvent.click(buildsButton()); // the person's choice: builds on
    hostState(frame.contentWindow, { builds: true });
    hostState(frame.contentWindow, { present: true, builds: true }); // Present opens, builds already on
    fireEvent.click(editButton()); // during Present
    hostState(frame.contentWindow, { present: true, builds: false });
    hostState(frame.contentWindow, { present: true, builds: false, tellrEdit: true });
    hostState(frame.contentWindow, { present: false, builds: false }); // closing puts back builds on
    hostState(frame.contentWindow, { present: false, builds: true }); // builds on turns Edit off
    expect(calls(post)).toEqual([
      [builds(true), '*'],
      [builds(false), '*'],
      [edit(true), '*'],
      [builds(true), '*'],
      [edit(false), '*'],
    ]);
  });
});

describe('a chat turn turns Edit off', () => {
  it('a turn turns Edit off and disables it; after the turn Edit stays off until pressed', () => {
    const { frame, post, rerender } = mountEditing();
    rerender(element({ textEditable: false }));
    expect(calls(post)).toEqual([[edit(false), '*']]);
    expect(editButton().disabled).toBe(true);
    hostState(frame.contentWindow, { tellrEdit: false });
    rerender(element({ textEditable: true }));
    hostState(frame.contentWindow);
    expect(calls(post)).toEqual([[edit(false), '*']]);
    expect(editButton().disabled).toBe(false);
    expect(pressed(editButton())).toBe('false');
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([[edit(false), '*'], [edit(true), '*']]);
  });

  it('a turn that starts while Edit waits for builds off leaves Edit off after the turn', () => {
    const { frame, post, rerender } = mountPrimed({}, { hasBuilds: true });
    fireEvent.click(buildsButton());
    hostState(frame.contentWindow, { builds: true });
    fireEvent.click(editButton());
    rerender(element({ textEditable: false }));
    hostState(frame.contentWindow, { builds: false });
    rerender(element({ textEditable: true }));
    expect(editingPosts(post)).toEqual([]);
  });
});

describe('what does not depend on Edit', () => {
  it('the commit the deck posts as Edit turns off is still saved', async () => {
    saveHtmlitText.mockResolvedValue({ id: TEXT.id, text: TEXT.text, version: 4 });
    const { frame, post } = mountEditing({ onVersion: vi.fn() });
    fireEvent.click(editButton());
    expect(calls(post)).toEqual([[edit(false), '*']]);
    fromDeck(frame.contentWindow, TEXT);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(saveHtmlitText.mock.calls).toEqual([['s1', TEXT.id, TEXT.old, TEXT.text, 3]]);
  });

  it('the Look select and the Read aloud drawer are the same with Edit off and on', () => {
    const { frame } = mountPrimed();
    fromDeck(frame.contentWindow, {
      type: 'htmlit:host-where', version: 1, slideId: 'title', title: 'Title', build: 'settled',
      sayId: 'title/settled', say: 'Good morning.', notesId: 'title/notes', notes: '',
    });
    const look = () => within(bar()).getByRole('combobox', { name: 'Look' }) as HTMLSelectElement;
    const drawer = () => screen.getByTestId('htmlit-lines-drawer');
    const drawerButtons = () => within(drawer()).getAllByRole('button').map((b) => [
      b.getAttribute('aria-label') || b.textContent?.trim(), (b as HTMLButtonElement).disabled,
    ]);
    const off = { look: look().disabled, buttons: drawerButtons(), text: drawer().textContent };
    expect(off.look).toBe(false);
    expect(off.buttons.map(([name]) => name)).toContain('Edit read aloud');
    fireEvent.click(editButton());
    hostState(frame.contentWindow, { tellrEdit: true });
    expect({ look: look().disabled, buttons: drawerButtons(), text: drawer().textContent }).toEqual(off);
  });
});
