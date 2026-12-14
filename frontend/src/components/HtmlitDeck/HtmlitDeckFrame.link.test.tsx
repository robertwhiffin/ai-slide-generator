/**
 * Task 16e: the Link button and its one address field in the html-it deck bar (Morgan's answer 1, 2026-12-14), the
 * frame's half.
 *
 * Contract (task-16e-constraints.md rules 9 to 11 and rule 18's frame tests):
 *   - The deck posts `{type:'htmlit:link', version:1, href: string | null}` when its pointed link changes. While the
 *     last such post of this frame version has a string `href`, Edit is on (`tellrEdit`) and the person may edit, the
 *     deck bar shows a **Link** button: `data-testid="htmlit-link"`, lucide `Link` icon, `aria-label` "Link address",
 *     `title` "Change this link's address", beside the Add buttons, outside the `role="toolbar"` group. Never for a
 *     viewer; hidden with Edit off, with `href: null`, and after the frame reloads to a new version.
 *   - A click opens one address field (`htmlit-link-input`, prefilled with that href, focused) with Save
 *     (`htmlit-link-save`, also Enter) and Cancel (`htmlit-link-cancel`, also Escape).
 *   - Save trims the value. `""` sends `{type:'htmlit:host-cmd', cmd:'link', href:''}` (html-it's own address). Else
 *     the value must be an `https:`, `http:` (with a host) or `mailto:` address with no whitespace or control
 *     character, at most 2000 characters, and is sent as `{cmd:'link', href}`; otherwise the field shows "Use an
 *     address that starts with https://, http:// or mailto:." (`htmlit-link-error`) and nothing is sent.
 *   - The deck's `htmlit:text-edit` for `<link id>@href` is saved as any typed text (`api.saveHtmlitText`), and a
 *     refusal puts it back with `{cmd:'text', id:'<link id>@href', text: before}`.
 *
 * GAP RULINGS (test author):
 *   - "Beside the Add buttons" is pinned as: in the deck bar row, after the Add box button, outside the toolbar group.
 *   - After a valid Save the field closes; after Cancel or Escape it closes and nothing is sent.
 *   - The field's input is a text input (`<input>`); its type is not pinned.
 *   - An address with an upper-case scheme is not pinned.
 *
 * SABOTAGE (for the reviewer):
 *   - show the button without a string href, with Edit off or for a viewer  -> the visibility tests RED.
 *   - send without checking the scheme                                       -> the refusal tests RED.
 *   - no trim                                                                -> the trim test RED.
 *   - keep the last href across a reload                                     -> the new-version test RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitText = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return { ...actual, api: { ...actual.api, saveHtmlitText: (...args: unknown[]) => saveHtmlitText(...args) } };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { ApiError } from '../../services/api';

const INFO = {
  version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3',
  topics: [{ id: 'platform', label: 'The platform' }],
};
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };
const edit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'edit', value });
const link = (href: string | null) => ({ type: 'htmlit:link', version: 1, href });
const linkCmd = (href: string) => ({ type: 'htmlit:host-cmd', cmd: 'link', href });
const OWN = 'https://docs.databricks.com/aws/en/genie/genie-ontology';
const ERROR_TEXT = 'Use an address that starts with https://, http:// or mailto:.';

type Props = Partial<React.ComponentProps<typeof HtmlitDeckFrame>> & Record<string, unknown>;

function element(props: Props = {}, info: Record<string, unknown> = INFO) {
  const Frame = HtmlitDeckFrame as unknown as React.ComponentType<Record<string, unknown>>;
  return <Frame sessionId="s1" info={info} onPresent={vi.fn()} {...props} />;
}

function frameOf(container: HTMLElement): HTMLIFrameElement {
  return container.querySelector('iframe[data-testid="htmlit-deck-frame"]') as HTMLIFrameElement;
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
const linkButton = () => screen.queryByTestId('htmlit-link') as HTMLButtonElement | null;
const input = () => screen.queryByTestId('htmlit-link-input') as HTMLInputElement | null;

function mountEditing(props: Props = {}) {
  const view = render(element({ textEditable: true, ...props }));
  const frame = frameOf(view.container);
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  hostState(frame.contentWindow);
  fireEvent.click(within(toolbar()).getByRole('button', { name: 'Edit' }));
  expect(post.mock.calls).toEqual([[HIDE, '*'], [edit(true), '*']]);
  hostState(frame.contentWindow, { tellrEdit: true });
  post.mockClear();
  return { ...view, frame, post };
}

function openField(frame: HTMLIFrameElement, href = OWN) {
  fromDeck(frame.contentWindow, link(href));
  fireEvent.click(linkButton()!);
  expect(input()).not.toBeNull();
}

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
  });
}

beforeEach(() => {
  saveHtmlitText.mockReset();
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the Link button', () => {
  it('shows while the deck points at a link, with its test id, label, title and icon, beside the Add buttons', () => {
    const { frame } = mountEditing();
    expect(linkButton()).toBeNull();
    fromDeck(frame.contentWindow, link(OWN));
    const button = linkButton()!;
    expect(button).not.toBeNull();
    expect(button.tagName).toBe('BUTTON');
    expect(button.getAttribute('type')).toBe('button');
    expect(button.getAttribute('aria-label')).toBe('Link address');
    expect(button.getAttribute('title')).toBe("Change this link's address");
    expect(button.querySelector('svg')?.getAttribute('class') ?? '').toMatch(/\blucide-link\b/);
    expect(screen.getByRole('button', { name: 'Link address' })).toBe(button);
    expect(toolbar().contains(button)).toBe(false);
    expect(toolbar().parentElement!.contains(button)).toBe(true);
    const addBox = screen.getByTestId('htmlit-add-box');
    expect(addBox.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('hides when the deck reports no pointed link, and with Edit off', () => {
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, link(OWN));
    expect(linkButton()).not.toBeNull();
    fromDeck(frame.contentWindow, link(null));
    expect(linkButton()).toBeNull();
    fromDeck(frame.contentWindow, link(OWN));
    hostState(frame.contentWindow, { tellrEdit: false });
    expect(linkButton()).toBeNull();
  });

  it('never shows for a viewer', () => {
    const view = render(element({ textEditable: true, readOnly: true }));
    const frame = frameOf(view.container);
    hostState(frame.contentWindow, { tellrEdit: true });
    fromDeck(frame.contentWindow, link(OWN));
    expect(linkButton()).toBeNull();
  });

  it('ignores a link report from another window or with the wrong shape', () => {
    const { frame } = mountEditing();
    fromDeck(window, link(OWN));
    expect(linkButton()).toBeNull();
    fromDeck(frame.contentWindow, { type: 'htmlit:link', version: 2, href: OWN });
    fromDeck(frame.contentWindow, { type: 'htmlit:link', version: 1, href: 7 });
    expect(linkButton()).toBeNull();
  });

  it('hides after the frame reloads to a new version that is not its own save', () => {
    const view = mountEditing();
    fromDeck(view.frame.contentWindow, link(OWN));
    expect(linkButton()).not.toBeNull();
    view.rerender(element({ textEditable: true }, { ...INFO, version: 9 }));
    expect(linkButton()).toBeNull();
  });
});

describe('the address field', () => {
  it('opens prefilled with the pointed href and focused, and Cancel or Escape closes it sending nothing', () => {
    const { frame, post } = mountEditing();
    openField(frame);
    expect(input()!.value).toBe(OWN);
    expect(document.activeElement).toBe(input());
    fireEvent.click(screen.getByTestId('htmlit-link-cancel'));
    expect(input()).toBeNull();
    fireEvent.click(linkButton()!);
    fireEvent.keyDown(input()!, { key: 'Escape' });
    expect(input()).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it.each([
    ['https://example.com/x', 'https://example.com/x'],
    ['http://example.com', 'http://example.com'],
    ['mailto:team@example.com', 'mailto:team@example.com'],
    ['  https://example.com/trimmed  ', 'https://example.com/trimmed'],
    ['', ''],
    ['   ', ''],
  ])('Save sends %j as the link command %j and closes the field', (typed, sent) => {
    const { frame, post } = mountEditing();
    openField(frame);
    fireEvent.change(input()!, { target: { value: typed } });
    fireEvent.click(screen.getByTestId('htmlit-link-save'));
    expect(post.mock.calls).toEqual([[linkCmd(sent), '*']]);
    expect(input()).toBeNull();
  });

  it('Enter saves like the Save button', () => {
    const { frame, post } = mountEditing();
    openField(frame);
    fireEvent.change(input()!, { target: { value: 'https://example.com/enter' } });
    fireEvent.keyDown(input()!, { key: 'Enter' });
    expect(post.mock.calls).toEqual([[linkCmd('https://example.com/enter'), '*']]);
  });

  it.each([
    'javascript:alert(1)',
    'JavaScript:alert(1)',
    'data:text/html,<b>hi</b>',
    'ftp://example.com/file',
    'example.com',
    '/relative/path',
    'http:foo',
    'http://',
    'https://exa mple.com',
    'https://example.com/\tx',
    `https://${'a'.repeat(1993)}`,
  ])('refuses %j with the message and sends nothing', (typed) => {
    const { frame, post } = mountEditing();
    openField(frame);
    fireEvent.change(input()!, { target: { value: typed } });
    fireEvent.click(screen.getByTestId('htmlit-link-save'));
    expect(post).not.toHaveBeenCalled();
    expect(screen.getByTestId('htmlit-link-error').textContent).toBe(ERROR_TEXT);
    expect(input()).not.toBeNull();
  });

  it('accepts an address of exactly 2000 characters', () => {
    const { frame, post } = mountEditing();
    openField(frame);
    const longest = `https://${'a'.repeat(1992)}`;
    expect(longest).toHaveLength(2000);
    fireEvent.change(input()!, { target: { value: longest } });
    fireEvent.click(screen.getByTestId('htmlit-link-save'));
    expect(post.mock.calls).toEqual([[linkCmd(longest), '*']]);
  });
});

describe("the deck's address edit is saved as typed text", () => {
  const EDIT = {
    type: 'htmlit:text-edit', version: 1, id: 'platform/1.0.2.0.1.0@href', old: OWN, before: OWN,
    text: 'https://example.com/new',
  };

  it('saves through saveHtmlitText with the id, html-it own address and the new one', async () => {
    saveHtmlitText.mockResolvedValue({ id: EDIT.id, text: EDIT.text, version: 4 });
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onVersion });
    fromDeck(frame.contentWindow, EDIT);
    await flush();
    expect(saveHtmlitText.mock.calls).toEqual([['s1', EDIT.id, OWN, 'https://example.com/new', 3]]);
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(post).not.toHaveBeenCalled();
  });

  it.each([[409], [423]])('a %i puts the address before back', async (status) => {
    saveHtmlitText.mockRejectedValue(new ApiError(status, 'Refused.'));
    const { frame, post } = mountEditing({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, EDIT);
    await flush();
    expect(post.mock.calls).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'text', id: EDIT.id, text: OWN }, '*']]);
  });
});
