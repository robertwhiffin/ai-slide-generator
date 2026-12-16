/**
 * Task 16e: the editor's Notes show the slide's "Do" cue, as the presenter does (brief item 8, Morgan 2026-12-14).
 *
 * Contract (task-16e-constraints.md rules 15 and 16):
 *   - host_toolbar.py's `htmlit:host-where` carries `cue`: html-it's own `cueFor` for the build or settled state on
 *     screen, `""` when none. `readWhere` keeps it (`""` when missing or not a string).
 *   - The drawer's Notes tab shows, above the notes, when `cue` is not `""`, a read-only line
 *     `data-testid="htmlit-lines-cue"`: a "Do" label (small uppercase, the presenter's `.cue b`) then the cue text. No
 *     edit control for it; none when `cue` is `""`. The Read aloud tab does not show it. Editing the notes still works
 *     below it.
 *
 * GAP RULINGS (test author):
 *   - The label is pinned as its own element whose text is "Do" and whose class names `uppercase`; its colour token is
 *     not pinned (jsdom has no computed theme).
 *   - "Above the notes" is pinned as document order: the cue line precedes the notes text and the Edit button.
 *
 * SABOTAGE (for the reviewer):
 *   - drop `cue` in readWhere                -> the frame test RED.
 *   - show it on Read aloud                  -> "not on Read aloud" RED.
 *   - an Edit for it, or a line for ""       -> the read-only and empty tests RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { HtmlitLinesDrawer, readWhere, type HtmlitWhere } from './HtmlitLinesDrawer';

const CUE = 'Select any of the four cards to open its claims and where this use case meets it.';
const REPORT = {
  type: 'htmlit:host-where', version: 1, slideId: 'one-decision', title: 'One decision', build: 'settled',
  sayId: 'one-decision/settled', say: 'Four reasons to trust it.', notesId: 'one-decision/notes',
  notes: 'Let the room pick a card.', cue: CUE,
};
const WHERE = readWhere(REPORT) as HtmlitWhere;

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

function drawer(where: HtmlitWhere | null, readOnly = false, onSave = vi.fn().mockResolvedValue(undefined)) {
  render(<HtmlitLinesDrawer where={where} readOnly={readOnly} onSave={onSave} />);
  return onSave;
}

const notesTab = () => screen.getByRole('tab', { name: 'Notes' });
const sayTab = () => screen.getByRole('tab', { name: 'Read aloud' });
const cueLine = () => screen.queryByTestId('htmlit-lines-cue');

describe('readWhere keeps the cue', () => {
  it('as sent, and "" when missing or not a string', () => {
    expect(readWhere(REPORT)).toMatchObject({ cue: CUE });
    const { cue: _drop, ...without } = REPORT;
    expect(readWhere(without)).toMatchObject({ cue: '' });
    expect(readWhere({ ...REPORT, cue: 7 })).toMatchObject({ cue: '' });
  });
});

describe('the Do line in the Notes tab', () => {
  it('shows "Do" then the cue above the notes, read-only', () => {
    drawer(WHERE);
    fireEvent.click(notesTab());
    const line = cueLine()!;
    expect(line).not.toBeNull();
    const label = within(line).getByText('Do');
    expect(label.className).toMatch(/\buppercase\b/);
    expect(line.textContent).toBe(`Do${CUE}`);
    expect(within(line).queryByRole('button')).toBeNull();
    expect(within(line).queryByRole('textbox')).toBeNull();
    const notes = screen.getByText('Let the room pick a card.');
    expect(line.compareDocumentPosition(notes) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const editNotes = screen.getByRole('button', { name: 'Edit notes' });
    expect(line.compareDocumentPosition(editNotes) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('is not on the Read aloud tab', () => {
    drawer(WHERE);
    sayTab();
    expect(cueLine()).toBeNull();
    expect(screen.queryByText(CUE)).toBeNull();
  });

  it('is absent when the cue is empty', () => {
    drawer({ ...WHERE, cue: '' } as HtmlitWhere);
    fireEvent.click(notesTab());
    expect(cueLine()).toBeNull();
    expect(screen.queryByText('Do')).toBeNull();
  });

  it('stays for a viewer, who still gets no Edit', () => {
    drawer(WHERE, true);
    fireEvent.click(notesTab());
    expect(cueLine()).not.toBeNull();
    expect(screen.queryByRole('button', { name: /edit/i })).toBeNull();
  });

  it('leaves editing the notes working below it, and the cue is never saved', async () => {
    const onSave = drawer(WHERE);
    fireEvent.click(notesTab());
    fireEvent.click(screen.getByRole('button', { name: 'Edit notes' }));
    const box = screen.getByRole('textbox');
    expect((box as HTMLTextAreaElement).value).toBe('Let the room pick a card.');
    fireEvent.change(box, { target: { value: 'Ask which card first.' } });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    });
    expect(onSave.mock.calls).toEqual([['one-decision/notes', 'Ask which card first.']]);
  });
});

describe('through the frame', () => {
  it("the deck's host-where cue reaches the Notes tab, and a later report with no cue removes it", () => {
    const view = render(<HtmlitDeckFrame sessionId="s1" info={{ version: 3, title: 'T', mode: 'pov',
      updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' }} onPresent={vi.fn()} />);
    const frame = view.container.querySelector('iframe') as HTMLIFrameElement;
    const send = (data: Record<string, unknown>) => act(() => {
      window.dispatchEvent(new MessageEvent('message', { source: frame.contentWindow, data }));
    });
    send(REPORT);
    fireEvent.click(within(screen.getByTestId('htmlit-lines-drawer')).getByRole('tab', { name: 'Notes' }));
    expect(screen.getByTestId('htmlit-lines-cue').textContent).toBe(`Do${CUE}`);
    send({ ...REPORT, cue: '' });
    expect(screen.queryByTestId('htmlit-lines-cue')).toBeNull();
  });
});
