/**
 * The deck frame carries the topic ribbon (Robert point 1b, Requirement 4, Task 4).
 *
 * Contract (task-4 brief, Design; Addendum Task 3 for `send` and `goto`):
 *   - With `info.topics`, the frame renders `HtmlitTopicRibbon` (`data-testid="htmlit-topic-ribbon"`) beside the deck,
 *     one thumb per topic, each framing `htmlitTopicUrl(sessionId, id)?v=<frame version>`.
 *   - A click on a thumb posts exactly `{type:'htmlit:host-cmd', cmd:'goto', id}` to the deck frame's window, target
 *     '*', through the frame's existing `send`.
 *   - An `htmlit:host-where` from the deck frame's window with `slideId` marks that topic's thumb current
 *     (`aria-current="true"`). One from any other window changes nothing. Before any host-where, no thumb is current.
 *   - Without `info.topics`, or with an empty list, no ribbon renders and the deck frame is the only iframe.
 *
 * The deck's own frame is found by `data-testid="htmlit-deck-frame"`, never as the first iframe, because the ribbon's
 * thumbnails are iframes too. The goto is found among the posted messages, so the counts other frame tests pin
 * (state, toolbar, builds) do not matter here.
 *
 * SABOTAGE (for the reviewer):
 *   - onSelect wired to nothing, or posting `page`        -> "a click on the second thumb" RED.
 *   - goto posted to the thumbnail, or with the index    -> "a click on the second thumb" RED.
 *   - currentId not taken from host-where's slideId       -> "host-where marks that thumb current" RED.
 *   - host-where accepted from any window                 -> "another window" RED.
 *   - ribbon rendered for a deck with no topics           -> "without info.topics" RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { htmlitTopicUrl } from '../../services/api';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';

const TOPICS = [
  { id: 'title', label: 'From a readmission spike to a plan' },
  { id: 'big-picture', label: 'One system, one rising rate' },
  { id: 'story', label: 'One hospital, one morning' },
];
const BASE = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const INFO = { ...BASE, topics: TOPICS };

const where = (slideId: string) => ({
  type: 'htmlit:host-where', version: 1, slideId, title: slideId, build: 'settled',
  sayId: `${slideId}/settled`, say: 'A line.', notesId: `${slideId}/notes`, notes: '',
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

function mount(info: Record<string, unknown> = INFO) {
  const view = render(<HtmlitDeckFrame sessionId="s1" info={info as typeof INFO} onPresent={vi.fn()} />);
  const frame = screen.getByTestId('htmlit-deck-frame') as HTMLIFrameElement;
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  return { ...view, frame, post };
}

function thumbs(): HTMLButtonElement[] {
  return within(screen.getByTestId('htmlit-topic-ribbon')).getAllByRole('button') as HTMLButtonElement[];
}

function current(): (string | null)[] {
  return thumbs().map((b) => b.getAttribute('aria-current'));
}

/** Every goto the frame posted to the deck, as [message, target] pairs. */
function gotos(post: { mock: { calls: unknown[][] } }) {
  return post.mock.calls.filter((call) => (call[0] as Record<string, unknown> | null)?.cmd === 'goto');
}

function dispatch(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}

describe('the deck frame with topics', () => {
  it('shows one thumb per topic at the frame version', () => {
    mount();
    const buttons = thumbs();
    expect(buttons).toHaveLength(TOPICS.length);
    expect(buttons.map((b) => b.getAttribute('title'))).toEqual(TOPICS.map((t) => t.label));
    expect(buttons.map((b) => b.querySelector('iframe')?.getAttribute('src'))).toEqual(
      TOPICS.map((t) => `${htmlitTopicUrl('s1', t.id)}?v=3`),
    );
    // the deck frame is its own iframe, outside the ribbon
    expect(screen.getByTestId('htmlit-topic-ribbon').contains(screen.getByTestId('htmlit-deck-frame'))).toBe(false);
  });

  it('a click on the second thumb posts {type:"htmlit:host-cmd", cmd:"goto", id} to the deck, target "*"', () => {
    const { post } = mount();
    const thumbPosts = thumbs().map((b) => vi.spyOn(b.querySelector('iframe')!.contentWindow!, 'postMessage'));
    fireEvent.click(thumbs()[1]);
    expect(gotos(post)).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'goto', id: 'big-picture' }, '*']]);
    for (const spy of thumbPosts) expect(spy).not.toHaveBeenCalled();
    // a click pages nothing
    expect(post.mock.calls.filter((c) => (c[0] as Record<string, unknown> | null)?.cmd === 'page')).toEqual([]);
  });

  it('no thumb is current before the deck says where it is', () => {
    mount();
    expect(current()).toEqual([null, null, null]);
  });

  it("an htmlit:host-where with slideId marks that topic's thumb current", () => {
    const { frame } = mount();
    dispatch(frame.contentWindow, where('story'));
    expect(current()).toEqual([null, null, 'true']);
    expect(thumbs()[2]).toHaveClass('ring-1', 'ring-[#3b82f6]');
    dispatch(frame.contentWindow, where('title'));
    expect(current()).toEqual(['true', null, null]);
  });

  it('an htmlit:host-where from another window changes nothing', () => {
    const { frame } = mount();
    dispatch(frame.contentWindow, where('big-picture'));
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    for (const source of [other.contentWindow, window, null]) dispatch(source, where('story'));
    expect(current()).toEqual([null, 'true', null]);
  });
});

describe('the deck frame without topics', () => {
  it('renders no ribbon without info.topics, and the deck frame is the only iframe', () => {
    const { container } = mount(BASE);
    expect(screen.queryByTestId('htmlit-topic-ribbon')).toBeNull();
    expect(container.querySelectorAll('iframe')).toHaveLength(1);
  });

  it('renders no ribbon for an empty topic list', () => {
    const { container } = mount({ ...BASE, topics: [] });
    expect(screen.queryByTestId('htmlit-topic-ribbon')).toBeNull();
    expect(container.querySelectorAll('iframe')).toHaveLength(1);
  });
});
