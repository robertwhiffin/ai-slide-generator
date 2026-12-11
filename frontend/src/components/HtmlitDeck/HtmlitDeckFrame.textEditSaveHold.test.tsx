/**
 * Typing on html-it slides (Task 8): the reload hold while a typed text saves.
 *
 * Supervisor ruling (Task 8 ledger, accepted): the frame holds a version from elsewhere not only while someone types
 * but also while a typed-text save is in flight, and reloads once, to the latest version, when both have ended. The
 * deck posts `htmlit:text-edit` and `htmlit:typing on:false` in the same tick, so without the save hold a version from
 * elsewhere would reload the frame to a deck without the typed text before the save answers.
 *
 * SABOTAGE (reviewer): drop `|| saving.current > 0` from the info.version effect -> the second test RED; drop
 * `releaseHeld()` from saveText's `finally` -> both RED.
 */
import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitText = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return { ...actual, api: { ...actual.api, saveHtmlitText: (...args: unknown[]) => saveHtmlitText(...args) } };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { htmlitFileUrl } from '../../services/api';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const EDIT = {
  type: 'htmlit:text-edit', version: 1, id: 'title/0.1.0', old: 'to a plan', before: 'to a plan',
  text: 'to a plan, today',
};
type Saved = { id: string; text: string; version: number };

function frameOf(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe[data-testid="htmlit-deck-frame"]');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

function element(info = INFO) {
  return <HtmlitDeckFrame sessionId="s1" info={info} onPresent={vi.fn()} textEditable />;
}

function fromDeck(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}

function typing(source: MessageEventSource | null, on: boolean) {
  fromDeck(source, { type: 'htmlit:typing', version: 1, on });
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

function mountEditing() {
  const view = render(element());
  const frame = frameOf(view.container);
  vi.spyOn(frame.contentWindow!, 'postMessage');
  fromDeck(frame.contentWindow, {
    type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, present: false, builds: false,
  });
  return { ...view, frame };
}

async function answer(pending: ReturnType<typeof deferred<Saved>>, saved: Saved) {
  await act(async () => {
    pending.resolve(saved);
    await pending.promise;
    await Promise.resolve();
    await Promise.resolve();
  });
}

const src = (v: number) => `${htmlitFileUrl('s1', 'deck.html')}?v=${v}&builds=off`;

beforeEach(() => {
  saveHtmlitText.mockReset();
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('a typed-text save holds a reload until it answers', () => {
  it('a version from elsewhere during typing stays held while the save runs, then the frame reloads once to the saved version', async () => {
    const pending = deferred<Saved>();
    saveHtmlitText.mockReturnValue(pending.promise);
    const { frame, container, rerender } = mountEditing();
    typing(frame.contentWindow, true);
    rerender(element({ ...INFO, version: 9 }));
    fromDeck(frame.contentWindow, EDIT);
    typing(frame.contentWindow, false); // the deck reports typing off before the save answers
    expect(saveHtmlitText).toHaveBeenCalledWith('s1', EDIT.id, EDIT.old, EDIT.text, 9);
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(src(3));
    await answer(pending, { id: EDIT.id, text: EDIT.text, version: 10 });
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toBe(src(10));
  });

  it('a version from elsewhere that comes after typing ends, while the save runs, waits for the save', async () => {
    const pending = deferred<Saved>();
    saveHtmlitText.mockReturnValue(pending.promise);
    const { frame, container, rerender } = mountEditing();
    typing(frame.contentWindow, true);
    fromDeck(frame.contentWindow, EDIT);
    typing(frame.contentWindow, false);
    rerender(element({ ...INFO, version: 9 }));
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(src(3));
    await answer(pending, { id: EDIT.id, text: EDIT.text, version: 10 });
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toBe(src(10));
  });
});
